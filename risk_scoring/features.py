"""Shared feature names and validation bounds for risk scoring."""

FEATURES = [
    "age", "attendance", "avg_marks", "marks_trend", "illness_count",
    "weight_change", "bmi", "incidents", "behaviour_rating", "sleep_issues",
    "chronic_condition", "months_in_orphanage",
]

FEATURE_RANGES = {
    "age": (5, 17), "attendance": (30, 100), "avg_marks": (10, 100),
    "marks_trend": (-15, 15), "illness_count": (0, None),
    "weight_change": (-30, 30), "bmi": (10, 40), "incidents": (0, None),
    "behaviour_rating": (1, 5), "sleep_issues": (0, 1),
    "chronic_condition": (0, 1), "months_in_orphanage": (0, 240),
}

TARGET = "risk_level"
CLASSES = ["Low", "Medium", "High"]
