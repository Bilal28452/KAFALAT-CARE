from flask import Blueprint, jsonify, request

from ..auth import require_api_key
from .assignment import StaffAssignmentError, select_sponsor_contact


bp = Blueprint('staff_assignment', __name__)


@bp.post('/staff/assign-sponsor-contact')
@require_api_key
def assign_sponsor_contact():
    payload = request.get_json(silent=True)
    if payload is None:
        return jsonify(error='bad_request', message='A JSON body is required'), 400
    try:
        return jsonify(select_sponsor_contact(payload))
    except StaffAssignmentError as exc:
        return jsonify(error='assignment_unavailable', message=str(exc)), 422
