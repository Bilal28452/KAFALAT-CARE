# KafalatCare AI Service: API Contract (v1)

The agreement between the backend and the AI service. Both developers must agree on it.
If anything changes in this file, tell the other developer.

Base URL (local): `http://localhost:5000`
Every request (except `/health`) must include the header: `X-API-Key: <AI_SERVICE_API_KEY>`
Error format: `{ "error": "<code>", "message": "<human-readable text>" }`
Both Django and the Flask service load this shared key from the repository-root `.env` file. Protected requests fail closed with `503 service_misconfigured` if the key is empty.

---

## GET /health
Checks that the service is alive.
Response `200`: `{ "status": "ok", "service": "kafalatcare-ai" }`

---

## POST /health-pattern   (Status: READY)
Analyses a child's health records and returns alerts (rule-based).

**When to call:** when an authorized staff member clicks **Analyze Health Patterns** on a
child's Health Timeline. The Django backend sends that child's saved health records.
The rules use the latest record and a rolling 30-day window where applicable.

Request:
```json
{
  "child_id": 17,
  "records": [
    { "date": "2026-03-01", "weight_kg": 30.0, "temperature_c": 36.8, "symptoms": [] },
    { "date": "2026-03-10", "weight_kg": 29.0, "temperature_c": 38.4, "symptoms": ["cough"] }
  ]
}
```
- `date` is required, format `YYYY-MM-DD`
- `weight_kg` and `temperature_c` are optional (may be null)
- `symptoms` is an optional list of text values

Response `200`:
```json
{
  "child_id": 17,
  "alerts": [
    {
      "code": "FEVER_WITH_RESPIRATORY",
      "severity": "high",
      "message": "Fever together with cough/cold symptoms. A doctor's assessment is recommended.",
      "evidence": { "temperature_c": 38.4, "symptoms": ["cough"] },
      "source": "rule_based",
      "ai_suggested": true,
      "needs_staff_review": true
    }
  ],
  "alert_count": 1,
  "analyzed_records": 2,
  "latest_record_date": "2026-03-10",
  "note": "AI Suggested. Staff make the final decision."
}
```
Alert codes: `FEVER`, `FEVER_WITH_RESPIRATORY`, `PERSISTENT_FEVER`, `WEIGHT_LOSS`, `REPEATED_ILLNESS`
Severity: `high` | `medium` | `low`

The Django integration maps `last_checkup` to `date`, the optional `temperature_c` field to
`temperature_c`, parseable kilogram weights to `weight_kg`, and comma/semicolon/newline-separated
symptoms to `symptoms`. Results are shown on the child's Health Timeline for staff review;
they are not persisted as medical records or treated as a diagnosis.

Errors: `400 validation_error`, `401 unauthorized`

---

## POST /match   (Status: READY)
Ranks eligible child profiles against a sponsor's support interests using a pretrained multilingual sentence-embedding model. This is model inference, not a model trained on KafalatCare history and not a probability of sponsorship success.

The Django backend must filter out unavailable children and children whose estimated monthly requirement exceeds the sponsor's budget before calling this endpoint. It must send only the sponsor's budget/interests and a staff-reviewed, non-identifying child needs profile. Do not send names, contact details, CNIC, diagnosis, or medical records.

Request:
```json
{
  "sponsor": {
    "monthly_budget": 5000,
    "support_interests": ["education", "nutrition"],
    "support_notes": "I prefer supporting learning and school supplies."
  },
  "children": [
    {
      "child_id": 17,
      "priority_level": "high",
      "support_needs": ["education"],
      "needs_summary": "Needs school books and a uniform for the current academic year.",
      "monthly_support_need": 4500
    }
  ],
  "limit": 5
}
```

Response:
```json
{
  "model": "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
  "ranking_method": "pretrained_multilingual_semantic_similarity",
  "score_note": "Semantic similarity is a relevance signal, not a probability of sponsorship success.",
  "recommendations": [
    {
      "child_id": 17,
      "semantic_similarity": 0.74,
      "priority_level": "high",
      "support_needs": ["education"],
      "needs_summary": "Needs school books and a uniform for the current academic year.",
      "monthly_support_need": 4500,
      "rank": 1
    }
  ]
}
```

On the first `/match` request the service downloads and loads the configured model. Set `SPONSOR_MATCH_MODEL_NAME` to override the default. Requires `sentence-transformers` in the AI service environment.
Install the AI service dependencies from the repository root with `python -m pip install -r ai_service/requirements.txt`.

Errors: `400 validation_error`, `401 unauthorized`, `503 model_unavailable` or `service_misconfigured`.

## POST /staff/assign-sponsor-contact   (Status: READY)
Selects a sponsor contact from active, qualified staff supplied by Django. The service prefers a current contact, then an already assigned caretaker for the child, then the qualified caretaker with the lowest current child caseload. This is deterministic workload routing, not AI.

Request fields: `candidates` list with `staff_id`, `active`, `qualified`, `assigned_to_child`, `is_current_contact`, and `assigned_children_count`.

Response fields: `staff_id`, `selection_basis`, and `reason`. Django remains responsible for persisting the assignment.

Errors: `400 bad_request`, `422 assignment_unavailable`, `401 unauthorized`.

---

## Upcoming endpoints (not built yet)
`/progress-monitor`, `/risk-score`, `/forecast`, `/summarize`, `/generate-report`, `/chat`
