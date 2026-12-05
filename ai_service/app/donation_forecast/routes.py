from flask import Blueprint, jsonify, request

from ai_service.app.auth import require_api_key
from ai_service.forecasting import build_forecast

bp = Blueprint('donation_forecast', __name__)


@bp.post('/donation-forecast')
@require_api_key
def donation_forecast():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify(error='bad_request', message='A JSON body is required.'), 400

    donations = payload.get('donations', [])
    if not isinstance(donations, list):
        return jsonify(error='validation_error', message='donations must be a list.'), 400
    if len(donations) > 10000:
        return jsonify(error='validation_error', message='Too many donation rows.'), 400

    try:
        result = build_forecast(
            donations,
            horizon=payload.get('horizon', 30),
            as_of=payload.get('as_of'),
            source=payload.get('source', 'auto'),
        )
    except (TypeError, ValueError) as exc:
        return jsonify(error='validation_error', message=str(exc)), 400

    return jsonify(result.to_payload())
