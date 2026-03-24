# Clinical Data Reconciliation Engine

An AI-powered web application that reconciles conflicting clinical data across healthcare systems and validates medical record quality. Built with Flask, Ollama (Llama 3), and Tailwind CSS.

## Features

- **Medication Reconciliation** — Submit conflicting medication records from multiple systems (EHR, primary care, pharmacy) and get an AI-generated reconciliation with confidence scoring
- **Data Quality Validation** — Analyze medical records for completeness, accuracy, timeliness, and clinical plausibility
- **Visual Confidence Scores** — SVG ring gauges display confidence and quality scores with color-coded indicators (red < 50, yellow 50–79, green 80+)
- **Data Quality Score Bars** — Horizontal progress bars for each quality category, color-coded red/yellow/green
- **Approve / Reject AI Suggestions** — Clinicians can approve or reject reconciliation results with a logged decision trail
- **AI Reasoning Display** — Each result includes the model's reasoning in a dedicated card so clinicians can evaluate the logic
- **Error Handling** — Structured error responses for input validation, LLM failures, and rate limits with retry buttons for transient errors
- **Response Caching** — In-memory cache (configurable TTL) to avoid duplicate LLM calls for identical requests
- **XSS Protection** — All dynamic content is escaped before rendering

## LLM Choice

Ollama was chosen do to it's open source nature making it free to use. Better result may be seen with a paid model like Claude Opus or ChatGPT-5.4, but for simple tasks like this Ollama still works well.

## Tech Stack

- **Backend**: Python, Flask, Ollama (Llama 3)
- **Frontend**: HTML5, JavaScript, Tailwind CSS
- **Testing**: unittest with mocked Ollama calls

## Project Structure

```
├── backend/
│   ├── app.py              # Flask API (reconciliation, validation, caching, error handling)
│   ├── test_app.py         # Unit tests (10 tests)
│   ├── requirements.txt    # Python dependencies
│   └── .env                # Environment variables
├── frontend/
│   ├── index.html          # Tabbed UI (Reconciliation / Validation)
│   ├── script.js           # API calls, result rendering, approve/reject logic
│   └── style.css           # Ring gauges, score bars, decision buttons
└── README.md
```

## Future Improvements
With more time I'd make this easily deployable via docker. I would also focus on improving the usability of the dashboard allowing for more robust patient information to be inputted and improving the amount of context we can pass to the LLM. I might also add functionality for uploading a JSON file with many patients so that a reviewer can click through the AI suggestions and when they approve or reject them it will move onto the next one.

## Estimated time spent
I think around 5-6 hours is a decent estimate. I had a big project due monday so I spent less time than I would've liked over the weekend on it

## Getting Started

### Prerequisites

- Python 3.9+
- [Ollama](https://ollama.com) with the `llama3` model pulled:
  ```bash
  ollama pull llama3
  ```

### Backend

```bash
cd backend
pip install -r requirements.txt
python app.py
```

The API runs at `http://localhost:8000`.

### Frontend

```bash
cd frontend
python -m http.server 8080
```

Open `http://localhost:8080` in your browser.

## API Endpoints

### Health Check

**GET** `/api/health`

```json
{"status": "ok", "message": "API is running"}
```

### Medication Reconciliation

**POST** `/api/reconcile/medication`

```json
{
  "patient_context": {
    "age": 67,
    "conditions": ["Type 2 Diabetes", "Hypertension"],
    "recent_labs": {"eGFR": 45}
  },
  "sources": [
    {"system": "Hospital EHR", "medication": "Metformin 1000mg twice daily", "last_updated": "2024-10-15", "source_reliability": "high"},
    {"system": "Primary Care", "medication": "Metformin 500mg twice daily", "last_updated": "2025-01-20", "source_reliability": "high"}
  ]
}
```

**Response:**

```json
{
  "reconciled_medication": "Metformin 500mg twice daily",
  "confidence_score": 0.88,
  "reasoning": "Primary care record is most recent clinical encounter...",
  "recommended_actions": ["Update Hospital EHR to 500mg twice daily"],
  "clinical_safety_check": "PASSED"
}
```

### Data Quality Validation

**POST** `/api/validate/data-quality`

```json
{
  "demographics": {"name": "John Doe", "dob": "1955-03-15", "gender": "M"},
  "medications": ["Metformin 500mg", "Lisinopril 10mg"],
  "allergies": [],
  "conditions": ["Type 2 Diabetes"],
  "vital_signs": {"blood_pressure": "340/180", "heart_rate": 72},
  "last_updated": "2024-06-15"
}
```

**Response:**

```json
{
  "overall_score": 62,
  "breakdown": {"completeness": 60, "accuracy": 50, "timeliness": 70, "clinical_plausibility": 40},
  "issues_detected": [
    {"field": "vital_signs.blood_pressure", "issue": "Blood pressure 340/180 is physiologically implausible", "severity": "high"}
  ]
}
```

### Error Responses

| Status | Meaning |
|--------|---------|
| `400` | Invalid input (missing body, < 2 sources) |
| `429` | Rate limited |
| `502` | LLM returned invalid or incomplete JSON |
| `503` | Ollama unreachable |

## Running Tests

```bash
cd backend
python -m unittest test_app -v
```

10 tests covering: health check, response field validation, message structure, input validation, Ollama connection failure, response caching, and invalid LLM output handling.

## Environment Variables

Create a `.env` file in `backend/`:

```env
PORT=8000
CACHE_TTL=300
```

| Variable | Default | Description |
|----------|---------|-------------|
| `PORT` | `8000` | Flask server port |
| `CACHE_TTL` | `300` | Cache time-to-live in seconds |

## Troubleshooting

**API Connection Failed** — Ensure Flask is running on the correct port and Ollama is started (`ollama serve`).

**LLM Response Errors (502)** — The model may return malformed JSON. The backend validates and returns a structured error. Try re-submitting.

**Port Already in Use** — Change `PORT` in `.env` or kill the process: `lsof -i :8000`.
