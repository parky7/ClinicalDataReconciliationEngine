"""
Unit tests for Clinical Data Reconciliation Engine API.

Test data modeled after PyHealth clinical data structures
(MIMIC-III schemas: patients, prescriptions, labevents, admissions).
See: https://pyhealth.readthedocs.io/en/latest/api/data.html
"""

import unittest
from unittest.mock import patch
import json
import app as app_module
from app import app


class TestClinicalAPI(unittest.TestCase):

    def setUp(self):
        self.client = app.test_client()
        self.client.testing = True
        # Clear cache between tests
        app_module._cache.clear()

    # -- 1. Health endpoint --
    def test_health_endpoint(self):
        resp = self.client.get('/api/health')
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data['status'], 'ok')

    # -- 2. Medication reconciliation returns expected JSON fields --
    @patch('app.ollama.chat')
    def test_reconcile_medication_response_fields(self, mock_chat):
        mock_chat.return_value = {
            'message': {
                'content': json.dumps({
                    "reconciled_medication": "Metoprolol Tartrate 25mg twice daily",
                    "confidence_score": 0.91,
                    "reasoning": "Primary care record is most recent. Dose matches pharmacy fill.",
                    "recommended_actions": [
                        "Update Hospital EHR to match primary care dosage"
                    ],
                    "clinical_safety_check": "PASSED"
                })
            }
        }

        payload = {
            "patient_context": {
                "age": 67,
                "conditions": ["Coronary atherosclerosis", "Congestive heart failure"],
                "recent_labs": {"eGFR": 58}
            },
            "sources": [
                {"system": "Hospital EHR", "medication": "Metoprolol Tartrate 50mg twice daily",
                 "last_updated": "2025-07-14", "source_reliability": "high"},
                {"system": "Primary Care", "medication": "Metoprolol Tartrate 25mg twice daily",
                 "last_updated": "2025-11-20", "source_reliability": "high"}
            ]
        }

        resp = self.client.post('/api/reconcile/medication',
                                data=json.dumps(payload),
                                content_type='application/json')
        self.assertEqual(resp.status_code, 200)

        result = resp.get_json()
        for field in ['reconciled_medication', 'confidence_score', 'reasoning',
                      'recommended_actions', 'clinical_safety_check']:
            self.assertIn(field, result, f"Missing field: {field}")

    # -- 3. Reconcile endpoint calls ollama with correct message structure --
    @patch('app.ollama.chat')
    def test_reconcile_sends_proper_messages(self, mock_chat):
        mock_chat.return_value = {
            'message': {'content': json.dumps({
                "reconciled_medication": "Norepinephrine 0.1 mcg/kg/min",
                "confidence_score": 0.8,
                "reasoning": "ICU flowsheet is authoritative for infusion rates.",
                "recommended_actions": ["Reconcile pharmacy CPOE order"],
                "clinical_safety_check": "PASSED"
            })}
        }

        payload = {
            "patient_context": {
                "age": 55,
                "conditions": ["Sepsis, pulmonary"],
                "recent_labs": {"lactate": 2.8}
            },
            "sources": [
                {"system": "ICU Flowsheet", "medication": "Norepinephrine 0.1 mcg/kg/min IV continuous",
                 "last_updated": "2025-07-15", "source_reliability": "high"},
                {"system": "Pharmacy CPOE", "medication": "Norepinephrine 0.05 mcg/kg/min IV continuous",
                 "last_updated": "2025-07-15", "source_reliability": "high"}
            ]
        }

        self.client.post('/api/reconcile/medication',
                         data=json.dumps(payload),
                         content_type='application/json')

        mock_chat.assert_called_once()
        call_kwargs = mock_chat.call_args
        messages = call_kwargs.kwargs.get('messages') or call_kwargs[1].get('messages')
        if messages is None and call_kwargs[0]:
            messages = call_kwargs[0][0]

        self.assertEqual(messages[0]['role'], 'system')
        self.assertEqual(messages[-1]['role'], 'user')
        self.assertIn('"Norepinephrine', messages[-1]['content'])

    # -- 4. Data quality validation returns expected JSON fields --
    @patch('app.ollama.chat')
    def test_validate_data_quality_response_fields(self, mock_chat):
        mock_chat.return_value = {
            'message': {
                'content': json.dumps({
                    "overall_score": 48,
                    "breakdown": {
                        "completeness": 60, "accuracy": 30,
                        "timeliness": 55, "clinical_plausibility": 20
                    },
                    "issues_detected": [
                        {"field": "vital_signs.blood_pressure",
                         "issue": "Blood pressure 340/180 is physiologically implausible",
                         "severity": "high"},
                        {"field": "allergies",
                         "issue": "No allergies documented - likely incomplete",
                         "severity": "medium"}
                    ]
                })
            }
        }

        payload = {
            "demographics": {"name": "John Doe", "dob": "1955-03-15", "gender": "M"},
            "medications": ["Metformin 500mg", "Lisinopril 10mg"],
            "allergies": [],
            "conditions": ["Type 2 Diabetes"],
            "vital_signs": {"blood_pressure": "340/180", "heart_rate": 72},
            "last_updated": "2024-06-15"
        }

        resp = self.client.post('/api/validate/data-quality',
                                data=json.dumps(payload),
                                content_type='application/json')
        self.assertEqual(resp.status_code, 200)

        result = resp.get_json()
        self.assertIn('overall_score', result)
        self.assertIn('breakdown', result)
        self.assertIn('issues_detected', result)
        self.assertIsInstance(result['issues_detected'], list)
        self.assertGreater(len(result['issues_detected']), 0)

    # -- 5. Reconcile handles missing optional patient context gracefully --
    @patch('app.ollama.chat')
    def test_reconcile_minimal_payload(self, mock_chat):
        mock_chat.return_value = {
            'message': {
                'content': json.dumps({
                    "reconciled_medication": "Insulin Glargine 20 units daily",
                    "confidence_score": 0.75,
                    "reasoning": "Pharmacy record is most recent fill.",
                    "recommended_actions": ["Confirm with prescriber"],
                    "clinical_safety_check": "PASSED"
                })
            }
        }

        payload = {
            "sources": [
                {"system": "Pharmacy", "medication": "Insulin Glargine 20 units daily",
                 "last_updated": "2025-01-25", "source_reliability": "medium"},
                {"system": "Hospital EHR", "medication": "Insulin Glargine 30 units daily",
                 "last_updated": "2024-10-15", "source_reliability": "high"}
            ]
        }

        resp = self.client.post('/api/reconcile/medication',
                                data=json.dumps(payload),
                                content_type='application/json')
        self.assertEqual(resp.status_code, 200)
        mock_chat.assert_called_once()

    # -- 6. Input validation: missing JSON body --
    def test_reconcile_rejects_empty_body(self):
        resp = self.client.post('/api/reconcile/medication',
                                data='',
                                content_type='application/json')
        self.assertEqual(resp.status_code, 400)
        self.assertIn('error', resp.get_json())

    # -- 7. Input validation: fewer than 2 sources --
    def test_reconcile_rejects_single_source(self):
        payload = {
            "sources": [
                {"system": "Hospital EHR", "medication": "Metformin 500mg",
                 "last_updated": "2025-01-01", "source_reliability": "high"}
            ]
        }
        resp = self.client.post('/api/reconcile/medication',
                                data=json.dumps(payload),
                                content_type='application/json')
        self.assertEqual(resp.status_code, 400)
        self.assertIn('error', resp.get_json())

    # -- 8. Ollama connection failure returns 503 --
    @patch('app.ollama.chat', side_effect=ConnectionError("Connection refused"))
    def test_reconcile_ollama_down(self, mock_chat):
        payload = {
            "sources": [
                {"system": "A", "medication": "Drug A", "last_updated": "2025-01-01", "source_reliability": "high"},
                {"system": "B", "medication": "Drug B", "last_updated": "2025-01-02", "source_reliability": "high"}
            ]
        }
        resp = self.client.post('/api/reconcile/medication',
                                data=json.dumps(payload),
                                content_type='application/json')
        self.assertEqual(resp.status_code, 503)
        self.assertIn('unavailable', resp.get_json()['error'].lower())

    # -- 9. Cache returns same result without calling ollama again --
    @patch('app.ollama.chat')
    def test_cache_prevents_duplicate_ollama_calls(self, mock_chat):
        mock_response = {
            'message': {
                'content': json.dumps({
                    "reconciled_medication": "Lisinopril 10mg daily",
                    "confidence_score": 0.95,
                    "reasoning": "Both sources agree on medication, minor date discrepancy.",
                    "recommended_actions": ["No action needed"],
                    "clinical_safety_check": "PASSED"
                })
            }
        }
        mock_chat.return_value = mock_response

        payload = {
            "patient_context": {"age": 72, "conditions": ["Hypertension"]},
            "sources": [
                {"system": "Hospital EHR", "medication": "Lisinopril 10mg daily",
                 "last_updated": "2025-03-01", "source_reliability": "high"},
                {"system": "Primary Care", "medication": "Lisinopril 10mg daily",
                 "last_updated": "2025-02-15", "source_reliability": "high"}
            ]
        }

        # First call hits ollama
        resp1 = self.client.post('/api/reconcile/medication',
                                 data=json.dumps(payload),
                                 content_type='application/json')
        self.assertEqual(resp1.status_code, 200)

        # Second identical call should use cache
        resp2 = self.client.post('/api/reconcile/medication',
                                 data=json.dumps(payload),
                                 content_type='application/json')
        self.assertEqual(resp2.status_code, 200)

        # Ollama should only have been called once
        mock_chat.assert_called_once()
        self.assertEqual(resp1.get_json(), resp2.get_json())

    # -- 10. LLM returns invalid JSON --
    @patch('app.ollama.chat')
    def test_reconcile_handles_invalid_llm_json(self, mock_chat):
        mock_chat.return_value = {
            'message': {'content': 'This is not JSON at all'}
        }

        payload = {
            "sources": [
                {"system": "A", "medication": "Drug A", "last_updated": "2025-01-01", "source_reliability": "high"},
                {"system": "B", "medication": "Drug B", "last_updated": "2025-01-02", "source_reliability": "high"}
            ]
        }
        resp = self.client.post('/api/reconcile/medication',
                                data=json.dumps(payload),
                                content_type='application/json')
        self.assertEqual(resp.status_code, 502)
        self.assertIn('error', resp.get_json())


if __name__ == '__main__':
    unittest.main()
