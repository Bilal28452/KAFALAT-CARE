from flask import Blueprint, jsonify, request

from ..app.auth import require_api_key
from .service import ChatbotError, generate_reply

bp = Blueprint("chatbot", __name__)


@bp.post("/chat")
@require_api_key
def chat():
    payload = request.get_json(silent=True)
    if payload is None:
        return jsonify(error="bad_request", message="A JSON body is required"), 400

    try:
        reply = generate_reply(payload)
    except ChatbotError as error:
        return jsonify(error=error.code, message=error.message), error.status_code
    return jsonify(reply=reply)
