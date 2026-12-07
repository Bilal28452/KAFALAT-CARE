"""Create a reproducible synthetic dataset for the demonstration model."""

from pathlib import Path

import numpy as np
import pandas as pd

from .features import FEATURES, TARGET

ROOT = Path(__file__).resolve().parent


def generate_data(n: int = 5000, seed: int = 42) -> pd.DataFrame:
    """Generate correlated synthetic records and rule-based noisy labels."""
    rng = np.random.default_rng(seed)
    age = rng.integers(5, 18, n)
    attendance = np.clip(rng.normal(82, 13, n), 30, 100)
    illness = rng.poisson(1.15 + (attendance < 65) * 0.75, n)
    marks = np.clip(rng.normal(70 - (82 - attendance) * 0.38 - illness * 1.3, 13), 10, 100)
    trend = np.clip(rng.normal((attendance - 75) * 0.10 - illness * 0.5, 6), -15, 15)
    weight_change = np.clip(rng.normal(0.4 - illness * 1.7, 4.2), -20, 20)
    bmi = np.clip(rng.normal(18.5 - np.maximum(0, -weight_change) * 0.12, 2.8), 10, 35)
    incidents = rng.poisson(0.65, n)
    behaviour = np.clip(np.rint(rng.normal(4.2 - incidents * 0.43, 0.75)), 1, 5).astype(int)
    sleep = rng.binomial(1, np.clip(0.12 + incidents * 0.035 + illness * 0.025, 0, 0.65))
    chronic = rng.binomial(1, 0.12, n)
    months = rng.integers(0, 121, n)

    frame = pd.DataFrame({
        "age": age, "attendance": attendance, "avg_marks": marks,
        "marks_trend": trend, "illness_count": illness,
        "weight_change": weight_change, "bmi": bmi, "incidents": incidents,
        "behaviour_rating": behaviour, "sleep_issues": sleep,
        "chronic_condition": chronic, "months_in_orphanage": months,
    })

    # The label signal is an explicit weighted combination of observed feature
    # rules. Only small Gaussian noise is added to the score near tier borders.
    points = (
        (attendance < 70) * 2.0 + (marks < 45) * 2.0
        + (illness >= 3) * 1.5 + (weight_change < -4) * 3.0
        + (incidents >= 3) * 2.0 + (behaviour <= 2) * 2.0
        + chronic * 2.0 + sleep * 1.0
        + (trend < -7) * 1.0 + (bmi < 15) * 1.0
    )
    noisy_points = points + rng.normal(0, 0.5, n)
    # Quantile cutoffs keep this reproducible sample near the requested
    # 60/30/10 mix while every class remains determined by rule score + noise.
    medium_cutoff, high_cutoff = np.quantile(noisy_points, [0.60, 0.90])
    labels = np.where(noisy_points >= high_cutoff, "High",
                      np.where(noisy_points >= medium_cutoff, "Medium", "Low"))
    frame[TARGET] = labels
    numeric_labels = pd.Series(labels).map({"Low": 0, "Medium": 1, "High": 2})
    print(f"Points score / final ordinal label correlation: {pd.Series(points).corr(numeric_labels):.3f}")
    print(f"Rule score cutoffs: Medium >= {medium_cutoff:.2f}, High >= {high_cutoff:.2f}")

    # Missingness applies to feature values only; labels remain trainable.
    for column in FEATURES:
        missing = rng.random(n) < rng.uniform(0.03, 0.05)
        frame.loc[missing, column] = np.nan
    return frame


if __name__ == "__main__":
    output = ROOT / "data" / "synthetic_children.csv"
    output.parent.mkdir(parents=True, exist_ok=True)
    data = generate_data()
    data.to_csv(output, index=False)
    print(f"Saved {len(data)} synthetic records to {output}")
    print("Class distribution:")
    print(data[TARGET].value_counts(normalize=True).reindex(["Low", "Medium", "High"]).mul(100).round(1).astype(str) + "%")
