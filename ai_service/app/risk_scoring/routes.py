from flask import Blueprint, current_app, jsonify, request

from ai_service.app.auth import require_api_key

from .features import validate_features
from .service import RiskModelUnavailable, predict_child_risk


bp = Blueprint('child_risk_scoring', __name__)


@bp.post('/predict-risk')
@require_api_key
def predict_risk():
    payload = request.get_json(silent=True)
    if payload is None:
        return jsonify(error='bad_request', message='A JSON body is required.'), 400

    try:
        features = validate_features(payload)
    except ValueError as error:
        return jsonify(error='validation_error', message=str(error)), 400

    try:
        result = predict_child_risk(features)
    except RiskModelUnavailable as error:
        return jsonify(error='model_unavailable', message=str(error)), 503
    except Exception:
        current_app.logger.exception('Child risk model prediction failed.')
        return jsonify(
            error='prediction_failed',
            message='The child risk model could not produce a prediction.',
        ), 500

    return jsonify(result)
