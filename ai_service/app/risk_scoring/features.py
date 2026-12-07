"""Shared feature names and validation bounds for risk scoring."""

from math import isfinite

FEATURES = [
    "age", "attendance", "avg_marks", "marks_trend", "illness_count",
    "weight_change", "bmi", "incidents", "behaviour_rating", "sleep_issues",
    "chronic_condition", "months_in_orphanage",
]

TARGET = "risk_level"
CLASSES = ["Low", "Medium", "High"]

INTEGER_FEATURES = {
    "age", "illness_count", "incidents", "behaviour_rating",
    "sleep_issues", "chronic_condition", "months_in_orphanage",
}

FEATURE_RANGES = {
    "age": (5, 17),
    "attendance": (30, 100),
    "avg_marks": (10, 100),
    "marks_trend": (-15, 15),
    "illness_count": (0, None),
    "weight_change": (-30, 30),
    "bmi": (10, 40),
    "incidents": (0, None),
    "behaviour_rating": (1, 5),
    "sleep_issues": (0, 1),
    "chronic_condition": (0, 1),
    "months_in_orphanage": (0, 240),
}


def validate_features(payload):
    """Validate a prediction payload and return normalized model inputs."""
    if not isinstance(payload, dict):
        raise ValueError("A JSON object is required.")

    expected = set(FEATURES)
    provided = set(payload)
    missing = sorted(expected - provided)
    extra = sorted(provided - expected)
    if missing:
        raise ValueError(f"Missing feature(s): {', '.join(missing)}.")
    if extra:
        raise ValueError(f"Unknown feature(s): {', '.join(extra)}.")

    normalized = {}
    for name in FEATURES:
        value = payload[name]
        if value is None:
            normalized[name] = None
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"{name} must be a finite number.")
        try:
            numeric_value = float(value)
        except (OverflowError, ValueError) as error:
            raise ValueError(f"{name} must be a finite number.") from error
        if not isfinite(numeric_value):
            raise ValueError(f"{name} must be a finite number.")

        minimum, maximum = FEATURE_RANGES[name]
        if numeric_value < minimum or (maximum is not None and numeric_value > maximum):
            upper = "unbounded" if maximum is None else str(maximum)
            raise ValueError(f"{name} must be between {minimum} and {upper}.")
        if name in INTEGER_FEATURES and not numeric_value.is_integer():
            raise ValueError(f"{name} must be a whole number.")

        normalized[name] = (
            int(numeric_value) if name in INTEGER_FEATURES else numeric_value
        )
    return normalized
