from functools import lru_cache
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from .features import CLASSES, FEATURES


MODEL_PATH = Path(__file__).resolve().parent / 'models' / 'risk_model.joblib'
DISCLAIMER = 'AI-generated suggestion. Final decision rests with staff.'


class RiskModelUnavailable(Exception):
    """Raised when a trained risk model cannot be loaded."""


@lru_cache(maxsize=1)
def _load_model():
    if not MODEL_PATH.is_file():
        raise RiskModelUnavailable(
            'The child risk model is not trained. Train it before requesting predictions.'
        )
    try:
        return joblib.load(MODEL_PATH)
    except Exception as error:
        raise RiskModelUnavailable(
            'The child risk model could not be loaded.'
        ) from error


def _reasons(values, model):
    """Return concise signals ranked by SHAP or model feature importance."""
    classifier = model.named_steps['classifier']
    contributions = None
    try:
        import shap

        row = pd.DataFrame([[values[name] for name in FEATURES]], columns=FEATURES)
        transformed = model.named_steps['imputer'].transform(row)
        shap_values = shap.TreeExplainer(classifier).shap_values(transformed)
        array = np.asarray(shap_values)
        if array.ndim == 3:
            contributions = np.mean(np.abs(array[0]), axis=-1)
        elif array.ndim == 2:
            contributions = np.mean(np.abs(array), axis=0)
    except Exception:
        contributions = None

    if contributions is None or len(contributions) != len(FEATURES):
        contributions = classifier.feature_importances_
    importance = dict(zip(FEATURES, contributions))

    descriptions = {}
    if values['attendance'] is not None:
        descriptions['attendance'] = (
            values['attendance'] < 70,
            f"Attendance {values['attendance']:g}% is low",
        )
    if values['avg_marks'] is not None:
        descriptions['avg_marks'] = (
            values['avg_marks'] < 45,
            f"Average marks {values['avg_marks']:g} are low",
        )
    if values['illness_count'] is not None:
        descriptions['illness_count'] = (
            values['illness_count'] >= 3,
            f"{values['illness_count']} recent illnesses is elevated",
        )
    if values['weight_change'] is not None:
        descriptions['weight_change'] = (
            values['weight_change'] < -4,
            f"Weight change {values['weight_change']:g}% indicates notable loss",
        )
    if values['incidents'] is not None:
        descriptions['incidents'] = (
            values['incidents'] >= 3,
            f"{values['incidents']} incidents is elevated",
        )
    if values['behaviour_rating'] is not None:
        descriptions['behaviour_rating'] = (
            values['behaviour_rating'] <= 2,
            f"Behaviour rating {values['behaviour_rating']}/5 is low",
        )
    if values['chronic_condition'] is not None:
        descriptions['chronic_condition'] = (
            values['chronic_condition'] == 1,
            'A chronic condition was reported',
        )
    if values['sleep_issues'] is not None:
        descriptions['sleep_issues'] = (
            values['sleep_issues'] == 1,
            'Sleep issues were reported',
        )
    if values['marks_trend'] is not None:
        descriptions['marks_trend'] = (
            values['marks_trend'] < -7,
            f"Marks trend {values['marks_trend']:g} points is declining",
        )
    if values['bmi'] is not None:
        descriptions['bmi'] = (
            values['bmi'] < 15,
            f"BMI {values['bmi']:g} is low",
        )
    active = [
        (importance.get(name, 0), description)
        for name, (condition, description) in descriptions.items()
        if condition
    ]
    active.sort(reverse=True)
    return [
        description for _, description in active[:3]
    ] or ['No listed risk indicator crossed its guidance threshold']


def predict_child_risk(values):
    model = _load_model()
    missing_features = [name for name in FEATURES if values[name] is None]
    row_values = [
        np.nan if values[name] is None else values[name]
        for name in FEATURES
    ]
    row = pd.DataFrame([row_values], columns=FEATURES)
    probabilities = model.predict_proba(row)[0]
    raw_probabilities = {
        str(label): float(probability)
        for label, probability in zip(model.classes_, probabilities)
    }
    class_probabilities = {
        label: raw_probabilities.get(label, 0.0) for label in CLASSES
    }
    risk_level = str(model.predict(row)[0])
    risk_score = (
        class_probabilities.get('Medium', 0.0) * 0.5
        + class_probabilities.get('High', 0.0)
    )
    return {
        'model_version': 'random_forest_synthetic_v1',
        'risk_level': risk_level,
        'risk_score': float(risk_score),
        'confidence': float(max(probabilities)),
        'probabilities': class_probabilities,
        'reasons': _reasons(values, model),
        'missing_features': missing_features,
        'feature_coverage': {
            'available': len(FEATURES) - len(missing_features),
            'total': len(FEATURES),
        },
        'disclaimer': DISCLAIMER,
    }
