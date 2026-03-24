from flask import Flask, jsonify, request
from flask_cors import CORS
import os
import json
import hashlib
import time
from dotenv import load_dotenv
import ollama

load_dotenv()

app = Flask(__name__)

# Configure CORS for all routes
CORS(app, resources={
    r"/api/*": {
        "origins": ["http://localhost:8080", "http://localhost:8000", "http://127.0.0.1:8080", "http://127.0.0.1:8000"],
        "methods": ["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        "allow_headers": ["Content-Type"],
        "supports_credentials": True
    }
})

# --------------- Cache ---------------
# Simple in-memory cache: { hash -> { "data": ..., "expires": timestamp } }
_cache = {}
CACHE_TTL = int(os.getenv('CACHE_TTL', 300))  # 5 minutes default


def _cache_key(prefix, payload):
    raw = prefix + json.dumps(payload, sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()


def cache_get(key):
    entry = _cache.get(key)
    if entry and entry['expires'] > time.time():
        return entry['data']
    _cache.pop(key, None)
    return None


def cache_set(key, data):
    _cache[key] = {'data': data, 'expires': time.time() + CACHE_TTL}


# --------------- Ollama helper ---------------

def call_ollama(messages):
    """Call ollama.chat with error handling. Returns (content_str, error_tuple).
    On success: (content_string, None)
    On failure: (None, (status_code, error_dict))
    """
    try:
        response = ollama.chat(model='llama3', messages=messages, format="json")
    except ConnectionError:
        return None, (503, {'error': 'LLM service unavailable', 'detail': 'Cannot connect to Ollama. Is it running?'})
    except ollama.ResponseError as e:
        status = 429 if 'rate' in str(e).lower() or 'too many' in str(e).lower() else 502
        return None, (status, {'error': 'LLM request failed', 'detail': str(e)})
    except Exception as e:
        return None, (500, {'error': 'Unexpected LLM error', 'detail': str(e)})

    try:
        content = response['message']['content']
    except (KeyError, TypeError):
        return None, (502, {'error': 'Malformed LLM response', 'detail': 'Response missing message content'})

    return content, None


def validate_llm_json(content, required_fields):
    """Parse LLM content as JSON and check required fields.
    Returns (parsed_dict, error_tuple).
    """
    try:
        parsed = json.loads(content) if isinstance(content, str) else content
    except (json.JSONDecodeError, TypeError):
        return None, (502, {'error': 'LLM returned invalid JSON', 'raw': content})

    missing = [f for f in required_fields if f not in parsed]
    if missing:
        return None, (502, {'error': 'LLM response missing fields', 'missing': missing, 'raw': parsed})

    return parsed, None


# --------------- Routes ---------------

# POST /api/reconcile/medication
@app.route('/api/reconcile/medication', methods=['POST'])
def reconcile_medication():
    data = request.get_json(silent=True)
    if not data:
        return jsonify({'error': 'Request body must be valid JSON'}), 400

    sources = data.get('sources')
    if not sources or not isinstance(sources, list) or len(sources) < 2:
        return jsonify({'error': 'At least 2 medication sources are required'}), 400

    # Check cache
    key = _cache_key('reconcile', data)
    cached = cache_get(key)
    if cached:
        return jsonify(cached)

    system_prompt = (
        "You are a clinical data reconciliation assistant. "
        "Given conflicting medication records from different healthcare systems, "
        "reconcile them and determine the most likely accurate information.\n\n"
        "Respond with ONLY a JSON object containing exactly these 5 fields:\n"
        "- reconciled_medication: the most likely correct medication and dosage\n"
        "- confidence_score: a number between 0 and 1\n"
        "- reasoning: a single string explaining your reasoning\n"
        "- recommended_actions: an array of recommended action strings\n"
        "- clinical_safety_check: \"PASSED\" or \"FAILED\""
    )

    example_patient = json.dumps({
        "patient_context": {
            "age": 67,
            "conditions": ["Type 2 Diabetes", "Hypertension"],
            "recent_labs": {"eGFR": 45}
        },
        "sources": [
            {"system": "Hospital EHR", "medication": "Metformin 1000mg twice daily", "last_updated": "2024-10-15", "source_reliability": "high"},
            {"system": "Primary Care", "medication": "Metformin 500mg twice daily", "last_updated": "2025-01-20", "source_reliability": "high"},
            {"system": "Pharmacy", "medication": "Metformin 1000mg daily", "last_filled": "2025-01-25", "source_reliability": "medium"}
        ]
    })

    example_response = json.dumps({
        "reconciled_medication": "Metformin 500mg twice daily",
        "confidence_score": 0.88,
        "reasoning": "Primary care record is most recent clinical encounter. Dose reduction appropriate given declining kidney function (eGFR 45). Pharmacy fill may reflect old prescription.",
        "recommended_actions": [
            "Update Hospital EHR to 500mg twice daily",
            "Verify with pharmacist that correct dose is being filled"
        ],
        "clinical_safety_check": "PASSED"
    })

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": example_patient},
        {"role": "assistant", "content": example_response},
        {"role": "user", "content": json.dumps(data)}
    ]

    content, err = call_ollama(messages)
    if err:
        return jsonify(err[1]), err[0]

    required = ['reconciled_medication', 'confidence_score', 'reasoning',
                'recommended_actions', 'clinical_safety_check']
    parsed, err = validate_llm_json(content, required)
    if err:
        return jsonify(err[1]), err[0]

    cache_set(key, parsed)
    return jsonify(parsed)


# POST /api/validate/data-quality
@app.route('/api/validate/data-quality', methods=['POST'])
def validate_data():
    data = request.get_json(silent=True)
    if not data:
        return jsonify({'error': 'Request body must be valid JSON'}), 400

    # Check cache
    key = _cache_key('validate', data)
    cached = cache_get(key)
    if cached:
        return jsonify(cached)

    system_prompt = (
        "You are a clinical data-quality analyist. "
        "Given a medical record with potential missing/outdated fields and or typos, "
        "Grade the record and provide a breakdown of the issues detected. Do not make any assumptions about the patient outside of what you are given\n\n"
        "Respond with ONLY a JSON object containing exactly these 3 fields:\n"
        "- overall_score: the quality of the data, a number between 0 and 100\n"
        "- breakdown: {\n"
        "\t - completeness: number between 0 and 100\n"
        "\t - accuracy: number between 0 and 100\n"
        "\t - timeliness: number between 0 and 100\n"
        "\t - clinical_plausibility: number between 0 and 100\n"
        "}\n"
        "- issues_detected: an array of issues of the form {\n"
        "\t - field: the field there is an issue with\n"
        "\t - issue: the issue\n"
        "\t - severity: \"low\", \"medium\" or \"high\"\n"
        "}"
    )

    example_patient = json.dumps({
        "demographics": {"name": "John Doe", "dob": "1955-03-15", "gender": "M"},
        "medications": ["Metformin 500mg", "Lisinopril 10mg"],
        "allergies": [],
        "conditions": ["Type 2 Diabetes"],
        "vital_signs": {"blood_pressure": "340/180", "heart_rate": 72},
        "last_updated": "2024-06-15"
    })

    example_response = json.dumps({
        "overall_score": 62,
        "breakdown": {
            "completeness": 60,
            "accuracy": 50,
            "timeliness": 70,
            "clinical_plausibility": 40
        },
        "issues_detected": [
            {"field": "allergies", "issue": "No allergies documented - likely incomplete", "severity": "medium"},
            {"field": "vital_signs.blood_pressure", "issue": "Blood pressure 340/180 is physiologically implausible", "severity": "high"},
            {"field": "last_updated", "issue": "Data is 7+ months old", "severity": "medium"}
        ]
    })

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": example_patient},
        {"role": "assistant", "content": example_response},
        {"role": "user", "content": json.dumps(data)}
    ]

    content, err = call_ollama(messages)
    if err:
        return jsonify(err[1]), err[0]

    required = ['overall_score', 'breakdown', 'issues_detected']
    parsed, err = validate_llm_json(content, required)
    if err:
        return jsonify(err[1]), err[0]

    cache_set(key, parsed)
    return jsonify(parsed)


# Health check endpoint
@app.route('/api/health', methods=['GET'])
def health():
    return jsonify({'status': 'ok', 'message': 'API is running'}), 200


# Error handling
@app.errorhandler(404)
def not_found(error):
    return jsonify({'error': 'Not found'}), 404

@app.errorhandler(500)
def internal_error(error):
    return jsonify({'error': 'Internal server error'}), 500

if __name__ == '__main__':
    port = int(os.getenv('PORT', 8000))
    try:
        app.run(host='0.0.0.0', port=port, debug=True)
    except OSError as e:
        if "Address already in use" in str(e):
            print(f"\n Error: Port {port} is already in use!")
            print(f"   • Change PORT in .env file")
            print(f"   • Or kill the process: lsof -i :{port}")
        else:
            raise
