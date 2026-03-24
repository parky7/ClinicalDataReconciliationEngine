// Configuration
const API_BASE_URL = 'http://localhost:8000/api';

// DOM Elements (assigned after DOM is ready)
let apiStatus, reconcileResult, validateResult, alertContainer;

// Decision log: tracks approve/reject actions
const decisionLog = [];

// Initialize app
document.addEventListener('DOMContentLoaded', () => {
    apiStatus = document.getElementById('api-status');
    reconcileResult = document.getElementById('reconcile-result');
    validateResult = document.getElementById('validate-result');
    alertContainer = document.getElementById('alert-container');

    document.getElementById('reconcile-form').addEventListener('submit', handleReconcile);
    document.getElementById('validate-form').addEventListener('submit', handleValidate);
    checkApiHealth();
});

/**
 * Switch between tabs
 */
function switchTab(tab) {
    document.querySelectorAll('.tab-btn').forEach(btn => {
        btn.classList.remove('border-blue-500', 'text-blue-600');
        btn.classList.add('border-transparent', 'text-gray-500');
    });
    document.getElementById(`tab-${tab}`).classList.remove('border-transparent', 'text-gray-500');
    document.getElementById(`tab-${tab}`).classList.add('border-blue-500', 'text-blue-600');

    document.getElementById('panel-reconcile').classList.toggle('hidden', tab !== 'reconcile');
    document.getElementById('panel-validate').classList.toggle('hidden', tab !== 'validate');
}

/**
 * Check API health status
 */
async function checkApiHealth() {
    try {
        const response = await fetch(`${API_BASE_URL}/health`);
        if (response.ok) {
            apiStatus.textContent = '✓ API Connected';
            apiStatus.classList.add('text-green-600');
        } else {
            throw new Error('API returned error status');
        }
    } catch (error) {
        apiStatus.textContent = '✗ API Disconnected';
        apiStatus.classList.add('text-red-600');
        showAlert('API connection failed', 'error');
    }
}

// ==================== SHARED HELPERS ====================

function formatApiError(status, body) {
    if (status === 429) return 'Rate limited — please wait a moment and try again.';
    if (status === 503) return 'LLM service unavailable. Is Ollama running?';
    if (status === 502) return `LLM response error: ${body.error || 'bad response'}`;
    if (status === 400) return `Invalid input: ${body.error || 'check your fields'}`;
    return body.error || `Server error (${status})`;
}

async function apiPost(url, payload) {
    const response = await fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
    });

    const body = await response.json();

    if (!response.ok) {
        const msg = formatApiError(response.status, body);
        const retryable = response.status === 429 || response.status === 503;
        return { ok: false, status: response.status, msg, retryable, body };
    }

    let result;
    try {
        result = typeof body === 'string' ? JSON.parse(body) : body;
    } catch {
        return { ok: true, result: body, raw: true };
    }
    return { ok: true, result };
}

function renderError(panel, msg, retryable, retryFn) {
    panel.innerHTML = `
        <div class="text-center py-8">
            <p class="text-red-600">${escapeHtml(msg)}</p>
            ${retryable && retryFn ? `<button onclick="${retryFn}" class="mt-3 px-4 py-1.5 text-sm bg-blue-600 text-white rounded-md hover:bg-blue-700">Retry</button>` : ''}
        </div>
    `;
}

/**
 * Color for a 0-100 score: red < 50, yellow 50-79, green >= 80
 */
function scoreColor(val) {
    if (val >= 80) return '#10b981';
    if (val >= 50) return '#f59e0b';
    return '#ef4444';
}

function scoreTailwind(val) {
    if (val >= 80) return 'text-green-600';
    if (val >= 50) return 'text-yellow-600';
    return 'text-red-600';
}

/**
 * SVG ring gauge. `pct` is 0-100.
 */
function renderRingGauge(pct, label, size = 96) {
    const r = (size - 8) / 2;
    const circ = 2 * Math.PI * r;
    const offset = circ - (pct / 100) * circ;
    const color = scoreColor(pct);
    return `
        <div class="score-ring-wrap" style="width:${size}px;height:${size}px">
            <svg width="${size}" height="${size}" viewBox="0 0 ${size} ${size}">
                <circle class="score-ring-bg" cx="${size / 2}" cy="${size / 2}" r="${r}"/>
                <circle class="score-ring-fg" cx="${size / 2}" cy="${size / 2}" r="${r}"
                    style="stroke:${color};stroke-dasharray:${circ};stroke-dashoffset:${offset}"/>
            </svg>
            <div class="score-ring-label">
                <span class="score-value" style="color:${color}">${pct}</span>
                <span class="score-unit">${escapeHtml(label)}</span>
            </div>
        </div>
    `;
}

/**
 * Horizontal bar with label.
 */
function renderScoreBar(label, val) {
    const color = scoreColor(val);
    return `
        <div class="space-y-1">
            <div class="flex justify-between text-xs">
                <span class="text-gray-600">${escapeHtml(label)}</span>
                <span class="font-semibold" style="color:${color}">${val}/100</span>
            </div>
            <div class="score-bar-track">
                <div class="score-bar-fill" style="width:${val}%;background:${color}"></div>
            </div>
        </div>
    `;
}

// ==================== MEDICATION RECONCILIATION ====================

let lastReconcileResult = null;

async function handleReconcile(e) {
    e.preventDefault();
    submitReconcile();
}

async function submitReconcile() {
    const age = document.getElementById('patient-age').value;
    const egfr = document.getElementById('egfr').value;
    const conditionsRaw = document.getElementById('conditions').value.trim();
    const conditions = conditionsRaw ? conditionsRaw.split(',').map(s => s.trim()).filter(Boolean) : [];

    const sources = [];
    for (let i = 1; i <= 3; i++) {
        const system = document.getElementById(`source${i}-system`).value.trim();
        const medication = document.getElementById(`source${i}-medication`).value.trim();
        const date = document.getElementById(`source${i}-date`).value;
        const reliability = document.getElementById(`source${i}-reliability`).value;
        if (system && medication) {
            sources.push({ system, medication, last_updated: date, source_reliability: reliability });
        }
    }

    if (sources.length < 2) {
        showAlert('Please fill in at least 2 medication sources to reconcile', 'error');
        return;
    }

    const payload = {
        patient_context: {
            age: age ? parseInt(age) : undefined,
            conditions,
            recent_labs: egfr ? { eGFR: parseFloat(egfr) } : undefined
        },
        sources
    };

    reconcileResult.innerHTML = '<div class="text-center text-gray-500 py-8"><span class="spinner"></span> Reconciling...</div>';

    const res = await apiPost(`${API_BASE_URL}/reconcile/medication`, payload);

    if (!res.ok) {
        renderError(reconcileResult, res.msg, res.retryable, 'submitReconcile()');
        showAlert(res.msg, 'error');
        return;
    }

    if (res.raw) {
        reconcileResult.innerHTML = `<div class="text-sm text-gray-700 whitespace-pre-wrap">${escapeHtml(res.result)}</div>`;
        return;
    }

    lastReconcileResult = res.result;
    renderReconcileResult(res.result);
}

function renderReconcileResult(result) {
    const confidencePct = result.confidence_score != null ? Math.round(result.confidence_score * 100) : null;
    const safetyPassed = result.clinical_safety_check === 'PASSED';

    const actionsHtml = Array.isArray(result.recommended_actions)
        ? result.recommended_actions.map(a => `<li class="text-sm text-gray-700">${escapeHtml(a)}</li>`).join('')
        : `<li class="text-sm text-gray-700">${escapeHtml(result.recommended_actions)}</li>`;

    reconcileResult.innerHTML = `
        <div class="space-y-5">

            <!-- Confidence gauge + medication -->
            <div class="flex items-center gap-5">
                ${confidencePct != null ? renderRingGauge(confidencePct, 'confidence') : ''}
                <div class="min-w-0">
                    <h4 class="text-lg font-bold text-gray-900 leading-tight">${escapeHtml(result.reconciled_medication)}</h4>
                    <div class="mt-1 flex items-center gap-2">
                        <span class="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-semibold
                            ${safetyPassed ? 'bg-green-100 text-green-800' : 'bg-red-100 text-red-800'}">
                            ${safetyPassed ? '&#10003;' : '&#10007;'} Safety ${escapeHtml(result.clinical_safety_check)}
                        </span>
                    </div>
                </div>
            </div>

            <!-- Reasoning -->
            <div class="bg-gray-50 rounded-lg p-4">
                <p class="text-xs font-semibold text-gray-500 uppercase tracking-wide mb-2">AI Reasoning</p>
                <p class="text-sm text-gray-700 leading-relaxed">${escapeHtml(result.reasoning)}</p>
            </div>

            <!-- Recommended Actions -->
            <div>
                <p class="text-xs font-semibold text-gray-500 uppercase tracking-wide mb-2">Recommended Actions</p>
                <ul class="list-disc list-inside space-y-1">${actionsHtml}</ul>
            </div>

            <!-- Approve / Reject -->
            <div class="pt-3 border-t border-gray-100">
                <p class="text-xs font-semibold text-gray-500 uppercase tracking-wide mb-3">Clinical Decision</p>
                <div id="decision-area" class="flex gap-3">
                    <button class="decision-btn btn-approve" onclick="handleDecision('approved')">&#10003; Approve</button>
                    <button class="decision-btn btn-reject"  onclick="handleDecision('rejected')">&#10007; Reject</button>
                </div>
            </div>
        </div>
    `;
}

function handleDecision(action) {
    const area = document.getElementById('decision-area');
    if (!area || !lastReconcileResult) return;

    const entry = {
        action,
        medication: lastReconcileResult.reconciled_medication,
        confidence: lastReconcileResult.confidence_score,
        timestamp: new Date().toISOString()
    };
    decisionLog.push(entry);

    const isApproved = action === 'approved';
    area.innerHTML = `
        <div class="decision-banner ${action} w-full">
            ${isApproved ? '&#10003; Suggestion approved' : '&#10007; Suggestion rejected'} — ${escapeHtml(lastReconcileResult.reconciled_medication)}
        </div>
    `;

    showAlert(
        isApproved
            ? 'Reconciliation approved and logged.'
            : 'Reconciliation rejected. Consider re-submitting with updated sources.',
        isApproved ? 'success' : 'info'
    );
}

// ==================== DATA QUALITY VALIDATION ====================

async function handleValidate(e) {
    e.preventDefault();
    submitValidate();
}

async function submitValidate() {
    const name = document.getElementById('v-name').value.trim();
    const dob = document.getElementById('v-dob').value;
    const gender = document.getElementById('v-gender').value;
    const conditionsRaw = document.getElementById('v-conditions').value.trim();
    const medicationsRaw = document.getElementById('v-medications').value.trim();
    const allergiesRaw = document.getElementById('v-allergies').value.trim();
    const bp = document.getElementById('v-bp').value.trim();
    const hr = document.getElementById('v-hr').value;
    const lastUpdated = document.getElementById('v-last-updated').value;

    const payload = {
        demographics: { name: name || undefined, dob: dob || undefined, gender: gender || undefined },
        conditions: conditionsRaw ? conditionsRaw.split(',').map(s => s.trim()).filter(Boolean) : [],
        medications: medicationsRaw ? medicationsRaw.split(',').map(s => s.trim()).filter(Boolean) : [],
        allergies: allergiesRaw ? allergiesRaw.split(',').map(s => s.trim()).filter(Boolean) : [],
        vital_signs: {
            blood_pressure: bp || undefined,
            heart_rate: hr ? parseInt(hr) : undefined
        },
        last_updated: lastUpdated || undefined
    };

    validateResult.innerHTML = '<div class="text-center text-gray-500 py-8"><span class="spinner"></span> Validating...</div>';

    const res = await apiPost(`${API_BASE_URL}/validate/data-quality`, payload);

    if (!res.ok) {
        renderError(validateResult, res.msg, res.retryable, 'submitValidate()');
        showAlert(res.msg, 'error');
        return;
    }

    if (res.raw) {
        validateResult.innerHTML = `<div class="text-sm text-gray-700 whitespace-pre-wrap">${escapeHtml(res.result)}</div>`;
        return;
    }

    renderValidateResult(res.result);
}

function renderValidateResult(result) {
    const score = result.overall_score;

    // Build breakdown bars
    let breakdownHtml = '';
    if (result.breakdown) {
        breakdownHtml = Object.entries(result.breakdown)
            .map(([key, val]) => renderScoreBar(key.replace(/_/g, ' '), val))
            .join('');
    }

    // Issues list
    const issuesHtml = Array.isArray(result.issues_detected) && result.issues_detected.length > 0
        ? result.issues_detected.map(issue => {
            const sevColor = issue.severity === 'high' ? 'bg-red-100 text-red-800'
                : issue.severity === 'medium' ? 'bg-yellow-100 text-yellow-800'
                : 'bg-blue-100 text-blue-800';
            return `
                <div class="flex items-start gap-2 text-sm">
                    <span class="px-1.5 py-0.5 rounded text-xs font-medium ${sevColor} whitespace-nowrap">${escapeHtml(issue.severity)}</span>
                    <div>
                        <span class="font-medium text-gray-900">${escapeHtml(issue.field)}</span>
                        <span class="text-gray-600"> — ${escapeHtml(issue.issue)}</span>
                    </div>
                </div>
            `;
        }).join('')
        : '<p class="text-sm text-green-600">No issues detected.</p>';

    validateResult.innerHTML = `
        <div class="space-y-5">

            <!-- Overall score ring -->
            <div class="flex items-center gap-5">
                ${renderRingGauge(score, 'quality')}
                <div>
                    <h4 class="text-lg font-bold text-gray-900">Overall Quality</h4>
                    <p class="text-sm ${scoreTailwind(score)}">${score >= 80 ? 'Good' : score >= 50 ? 'Needs attention' : 'Poor'} data quality</p>
                </div>
            </div>

            <!-- Breakdown bars -->
            <div>
                <p class="text-xs font-semibold text-gray-500 uppercase tracking-wide mb-3">Category Breakdown</p>
                <div class="space-y-3">${breakdownHtml}</div>
            </div>

            <!-- Issues -->
            <div>
                <p class="text-xs font-semibold text-gray-500 uppercase tracking-wide mb-2">Issues Detected</p>
                <div class="space-y-2">${issuesHtml}</div>
            </div>
        </div>
    `;
}

// ==================== UTILITIES ====================

function showAlert(message, type = 'info') {
    const alert = document.createElement('div');
    alert.className = `alert alert-${type}`;
    alert.textContent = message;
    alertContainer.appendChild(alert);
    setTimeout(() => {
        alert.style.animation = 'fadeOut 0.3s ease-in-out';
        setTimeout(() => alert.remove(), 300);
    }, 5000);
}

function escapeHtml(text) {
    if (text == null) return '';
    const map = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;' };
    return String(text).replace(/[&<>"']/g, m => map[m]);
}
