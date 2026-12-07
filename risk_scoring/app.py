"""FastAPI interface for staff-assisted synthetic risk scoring."""

from pathlib import Path
from typing import Dict, List

import joblib
import numpy as np
import pandas as pd
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from features import CLASSES, FEATURES

ROOT = Path(__file__).resolve().parent
MODEL_PATH = ROOT / "models" / "risk_model.joblib"
DISCLAIMER = "AI-generated suggestion. Final decision rests with staff."

app = FastAPI(title="KafalatCare Child Risk Scoring", version="1.0.0")
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_credentials=False,
    allow_methods=["*"], allow_headers=["*"],
)


class ChildFeatures(BaseModel):
    """Validated feature values expected by the trained model."""
    age: int = Field(ge=5, le=17)
    attendance: float = Field(ge=30, le=100)
    avg_marks: float = Field(ge=10, le=100)
    marks_trend: float = Field(ge=-15, le=15)
    illness_count: int = Field(ge=0)
    weight_change: float = Field(ge=-30, le=30)
    bmi: float = Field(ge=10, le=40)
    incidents: int = Field(ge=0)
    behaviour_rating: int = Field(ge=1, le=5)
    sleep_issues: int = Field(ge=0, le=1)
    chronic_condition: int = Field(ge=0, le=1)
    months_in_orphanage: int = Field(ge=0, le=240)


def _reasons(values: Dict[str, float], model: object) -> List[str]:
    """Return up to three concise signal-based explanations.

    SHAP is attempted when installed and supported; feature importance ranks
    the fallback indicators. Explanations are descriptive, not causal claims.
    """
    classifier = model.named_steps["classifier"]
    contributions = None
    try:
        import shap  # Optional at runtime; fall back for unsupported SHAP versions.
        row = pd.DataFrame([[values[name] for name in FEATURES]], columns=FEATURES)
        transformed = model.named_steps["imputer"].transform(row)
        shap_values = shap.TreeExplainer(classifier).shap_values(transformed)
        array = np.asarray(shap_values)
        if array.ndim == 3:
            # New SHAP layout: samples, features, classes.
            contributions = np.mean(np.abs(array[0]), axis=-1)
        elif array.ndim == 2:
            contributions = np.mean(np.abs(array), axis=0)
    except Exception:
        contributions = None
    if contributions is None or len(contributions) != len(FEATURES):
        contributions = classifier.feature_importances_

    importance = dict(zip(FEATURES, contributions))
    descriptions = {
        "attendance": (values["attendance"] < 70, f"Attendance {values['attendance']:g}% is low"),
        "avg_marks": (values["avg_marks"] < 45, f"Average marks {values['avg_marks']:g} are low"),
        "illness_count": (values["illness_count"] >= 3, f"{values['illness_count']} recent illnesses is elevated"),
        "weight_change": (values["weight_change"] < -4, f"Weight change {values['weight_change']:g}% indicates notable loss"),
        "incidents": (values["incidents"] >= 3, f"{values['incidents']} incidents is elevated"),
        "behaviour_rating": (values["behaviour_rating"] <= 2, f"Behaviour rating {values['behaviour_rating']}/5 is low"),
        "chronic_condition": (values["chronic_condition"] == 1, "A chronic condition was reported"),
        "sleep_issues": (values["sleep_issues"] == 1, "Sleep issues were reported"),
        "marks_trend": (values["marks_trend"] < -7, f"Marks trend {values['marks_trend']:g} points is declining"),
        "bmi": (values["bmi"] < 15, f"BMI {values['bmi']:g} is low"),
    }
    active = [(importance.get(key, 0), text) for key, (condition, text) in descriptions.items() if condition]
    active.sort(reverse=True)
    return [text for _, text in active[:3]] or ["No listed risk indicator crossed its guidance threshold"]


@app.get("/health")
def health() -> dict:
    """Report service and model availability."""
    return {"status": "ok", "model_loaded": MODEL_PATH.exists()}


@app.post("/predict-risk")
def predict_risk(child: ChildFeatures) -> dict:
    """Predict a risk class, calibrated summary score, and reasons."""
    if not MODEL_PATH.exists():
        raise HTTPException(status_code=503, detail="Model file is missing. Run python train_model.py first.")
    try:
        model = joblib.load(MODEL_PATH)
        values = child.model_dump() if hasattr(child, "model_dump") else child.dict()
        row = pd.DataFrame([[values[name] for name in FEATURES]], columns=FEATURES)
        probabilities = model.predict_proba(row)[0]
        raw_probabilities = {str(label): float(prob) for label, prob in zip(model.classes_, probabilities)}
        class_probabilities = {label: raw_probabilities.get(label, 0.0) for label in CLASSES}
        label = str(model.predict(row)[0])
        risk_score = class_probabilities.get("Medium", 0.0) * 0.5 + class_probabilities.get("High", 0.0)
        return {
            "risk_level": label,
            "risk_score": float(risk_score),
            "confidence": float(max(probabilities)),
            "probabilities": class_probabilities,
            "reasons": _reasons(values, model),
            "disclaimer": DISCLAIMER,
        }
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Prediction failed: {exc}") from exc
