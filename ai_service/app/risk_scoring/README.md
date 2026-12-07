# Child risk scoring AI service

This package provides the child risk scoring model inside KafalatCare's existing
Flask AI service. The model is a Random Forest trained on generated synthetic
records. Predictions are staff decision-support suggestions, not assessments or
decisions made by the system.

## Train the demonstration model

Run these commands from the repository root, using the AI service environment:

```bash
python -m ai_service.app.risk_scoring.generate_data
python -m ai_service.app.risk_scoring.train_model
```

Training writes `risk_model.joblib` under this package's ignored `models/`
directory and produces evaluation plots when Matplotlib is installed. Restart
the AI service after training so it loads the new model.

## Endpoint

The existing AI service exposes `POST /predict-risk`. Requests must include the
same `X-API-Key` used by the backend. The JSON body must contain all model
features: `age`, `attendance`, `avg_marks`, `marks_trend`, `illness_count`,
`weight_change`, `bmi`, `incidents`, `behaviour_rating`, `sleep_issues`,
`chronic_condition`, and `months_in_orphanage`.

```json
{
  "age": 12,
  "attendance": 55,
  "avg_marks": 40,
  "marks_trend": -8,
  "illness_count": 3,
  "weight_change": -5,
  "bmi": 16,
  "incidents": 3,
  "behaviour_rating": 2,
  "sleep_issues": 1,
  "chronic_condition": 0,
  "months_in_orphanage": 24
}
```

The response includes a risk class, uncalibrated class scores, confidence, and
up to three descriptive signals. Missing values may be sent as `null`; the
trained pipeline fills them with training-set medians. If no trained model
artifact exists, the endpoint returns HTTP 503.

## Limitations

The model learns hand-written patterns from synthetic data. Its evaluation
measures how well it recovers those synthetic labels; it does not establish
real-world accuracy, safety, fairness, or clinical validity. Do not use its
predictions for real child-welfare decisions without appropriately governed,
staff-labeled training data and independent evaluation. Staff remain
responsible for reviewing records and making every assessment.
