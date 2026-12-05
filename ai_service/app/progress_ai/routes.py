from flask import Blueprint, current_app, jsonify, request

from ai_service.app.auth import require_api_key
from .service import ProgressAnalysisError, analyze_progress


bp = Blueprint('progress_ai', __name__)


@bp.post('/progress-analysis')
@require_api_key
def progress_analysis():
    try:
        result = analyze_progress(request.get_json(silent=True))
    except ProgressAnalysisError as error:
        return jsonify(error='validation_error', message=str(error)), 400

    current_app.logger.info(
        'Progress ML analysis completed for %s anonymous student records',
        len(result['student_findings']),
    )
    return jsonify(result)
