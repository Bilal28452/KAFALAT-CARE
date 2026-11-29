from flask import Blueprint, current_app, jsonify, request

from ..auth import require_api_key
from .service import MatchingModelUnavailable, ValidationError, rank_sponsor_children


bp = Blueprint('sponsor_matching', __name__)


@bp.post('/match')
@require_api_key
def match_sponsors_to_children():
    payload = request.get_json(silent=True)
    if payload is None:
        return jsonify(error='bad_request', message='A JSON body is required'), 400
    try:
        return jsonify(rank_sponsor_children(payload))
    except ValidationError as exc:
        return jsonify(error='validation_error', message=str(exc)), 400
    except MatchingModelUnavailable as exc:
        current_app.logger.exception('Sponsor matching model is unavailable')
        return jsonify(error='model_unavailable', message=str(exc)), 503
