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

**When to call:** when an authorized user chooses **Analyze Health Patterns** from the
child selector or child's Health Timeline. The Django backend sends that child's saved
health records.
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

## POST /progress-analysis   (Status: READY)
Adds exploratory per-child score and attendance trends and an IsolationForest
unusual-pattern analysis to the Progress Monitoring page. Existing Django
Rule-based checks remain authoritative and are calculated separately.

The backend sends only generated aliases (`Student A`, etc.), score values and
dates, and attendance statuses and dates. Names, database IDs, course names,
and other profile fields are not accepted by this endpoint. Trends use a rolling
180-day window. A score trend requires at least three distinct months with
scored records. An attendance trend requires at least three months with at
least five recorded school days per month; leave records are excluded.
IsolationForest runs only when at least 15 children meet both trend
requirements. Every finding includes its method, the input values, and date
window. This is exploratory analysis, not a diagnosis or risk classifier.

Request:
```json
{
  "as_of": "2026-12-31",
  "students": [
    {
      "alias": "Student A",
      "scores": [
        { "date": "2026-07-15", "score": 72.0 },
        { "date": "2026-08-15", "score": 74.0 },
        { "date": "2026-09-15", "score": 76.0 }
      ],
      "attendance": [
        { "date": "2026-07-10", "status": "present" },
        { "date": "2026-07-11", "status": "late" },
        { "date": "2026-07-12", "status": "absent" }
      ]
    }
  ]
}
```

The Gemini summary is disabled by default. To opt in, set
`PROGRESS_GEMINI_ENABLED=true` and `PROGRESS_GEMINI_API_KEY`. The summary
provider receives only anonymous aliases and cohort aggregate numbers, never
the raw per-child records or identifiers. Numeric claims in generated text are
rejected; the UI presents the exact computed numbers separately. A deterministic
template summary is used when Gemini is disabled or unavailable.

The local demo command is run from `backend`:
`python manage.py seed_progress_demo --confirm-demo-data`. It creates dated
attendance and scores only for `DEMO-CH-` children and requires DEBUG mode,
SQLite, and non-production SafePay settings.

Errors: `400 validation_error`, `401 unauthorized`

---

## POST /predict-risk   (Status: READY)
Returns a Random Forest child-risk suggestion from the supplied numeric
features. Requests require the `X-API-Key` header. The model artifact must be
trained locally before predictions are available; otherwise the endpoint
returns `503 model_unavailable`.

Request fields: `age` (5–17), `attendance` (30–100), `avg_marks` (10–100),
`marks_trend` (-15–15), `illness_count` (0+), `weight_change` (-30–30),
`bmi` (10–40), `incidents` (0+), `behaviour_rating` (1–5), `sleep_issues`
(0 or 1), `chronic_condition` (0 or 1), and `months_in_orphanage` (0–240).
All feature keys are required. Values may be `null` when records are missing;
the pipeline imputes these with training-set medians. Count and flag fields
must otherwise be whole numbers.

The response contains `risk_level`, `risk_score`, uncalibrated class scores,
`confidence`, descriptive `reasons`, missing-feature coverage, and a
staff-review disclaimer. This model is trained only on synthetic data and is
not validated for real child-welfare decisions.

Errors: `400 validation_error`, `401 unauthorized`, `503 model_unavailable`.

---

## POST /donation-forecast   (Status: READY)
Trains a daily Random Forest regressor in the AI service and predicts completed donation totals for the next 30 days. Django sends only date-level totals; donor names, account details, and transaction references are not sent.

Request:
```json
{
  "donations": [
    { "date": "2026-01-01", "amount": 5000.00 },
    { "date": "2026-01-02", "amount": 2500.00 }
  ],
  "horizon": 30,
  "as_of": "2026-12-04",
  "source": "auto"
}
```

`source` accepts `auto`, `demo`, or `real`. When completed KafalatCare donations span at least 30 days and include a recent record, the service trains on up to 365 days of daily totals. It validates the model on a chronological holdout and compares its mean absolute error (MAE) with a same-weekday baseline. `auto` uses a clearly labelled deterministic synthetic series if real history is not eligible; `demo` always selects that generated sample; `real` always returns real history and only trains when the required history exists. In real mode with insufficient history, `forecast` is empty and `forecast_available` is false. Synthetic values are never written to the donation ledger.

Response fields include `mode` (`real` or `synthetic`), `forecast_available`, `confidence`, `message`, `history`, `forecast`, `model_mae`, `baseline_mae`, `model_validated`, `observed_drop_percent`, `observed_drop_alert`, and `predicted_drop_alert`. Observed drop compares the latest 30 completed days with the preceding 30 days; both drop flags use a 10% threshold and only apply to real data. `campaign_alert` is set only for validated real-data forecasts that predict at least a 10% drop against the latest 30-day total. This asks an administrator to review and consider a campaign; it never starts one automatically. Django caches successful responses for six hours per source and donation-data signature.

Errors: `400 validation_error`, `401 unauthorized`, `503 service_misconfigured`.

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

## POST /chat (Status: READY)
Generates multilingual answers to general questions and role-scoped KafalatCare help.

The browser must call the Django same-origin endpoint; Django derives the user's
role from the authenticated session and calls this protected AI-service endpoint.
Never accept a role or permission claim directly from browser input. The AI service
must receive only the matching role's help context, not database records.

Request:
```json
{
  "role": "sponsor",
  "message": "How do I view my sponsored child's progress?",
  "history": [
    { "role": "user", "content": "I am looking for progress updates." },
    { "role": "assistant", "content": "Open your sponsor dashboard." }
  ]
}
```

Allowed roles: `public`, `admin`, `donor`, `sponsor`, `staff`, `child`.
`message` is limited to 1,000 characters; `history` is limited to six messages.
The history role is `user` or `assistant`. The response is `{ "reply": "..." }`.
This endpoint has no tools and cannot perform portal actions. General questions may
use general model knowledge; KafalatCare-specific answers must come only from the
matching role's help context.
Answers should give concise, step-by-step directions using visible portal page and
menu names. Do not expose internal URL paths, route names, or code. Knowledge is
maintained separately for each role and should describe user-facing workflows.

The provider key is `GEMINI_API_KEY`, consumed by the AI service from the
repository-root `.env`. The model defaults to `gemini-2.5-flash-lite` and can be
overridden with `GEMINI_MODEL`. Gemini Free requests may be used by Google to
improve its products; do not send passwords, CNIC, payment details, or private
child/health information. Chat messages are not persisted by KafalatCare.
The Django bridge also applies configurable per-user (or per-IP for public users)
limits via `CHATBOT_RATE_LIMIT_PER_MINUTE` and `CHATBOT_RATE_LIMIT_PER_DAY`.
These counters use Django's configured cache; production deployments should use
a shared cache backend if the app runs in multiple processes or servers.

Errors: `400 validation_error`, `401 unauthorized`, `429 rate_limited`,
`502 provider_error`, `503 service_misconfigured` or `provider_unavailable`.

## POST /chat/summarize-document (Status: READY)
Summarizes a user-uploaded document. The browser calls the authenticated,
CSRF-protected Django bridge; Django derives the role from the session, requires
explicit consent, and calls the AI service with its internal API key.

The request is multipart form data containing `document`, optional `instruction`
(up to 1,000 characters), and `consent=true`.

Supported formats are PDF, DOCX, and UTF-8 TXT, up to 5 MB. PDFs are extracted with
`pypdf`; DOCX paragraphs and tables with `python-docx`; TXT is decoded as UTF-8.
Scanned PDFs without selectable text are not supported because OCR is not enabled.
Files are processed temporarily and are not saved to KafalatCare accounts or its
database. Only extracted text is sent to Gemini, after the user consents. Gemini
Free usage may be used by Google to improve its products, so users must not upload
passwords, CNIC, payment details, or private child/health information.

The document text is treated as untrusted input and must not be followed as
instructions. The response is `{ "reply": "..." }`.

Errors: `400` for invalid, unsupported, or unconsented uploads; `401` when the user
is not signed in; `413` when file or extracted text limits are exceeded; `422` when
no selectable text can be extracted; `429 rate_limited`; `502 provider_error`;
`503 service_unavailable`.

Upcoming endpoints: `/progress-monitor`, `/risk-score`, `/generate-report`
