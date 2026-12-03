from flask import Blueprint, jsonify, request

from ...app.auth import require_api_key
from ..service import ChatbotError
from .extraction import MAX_DOCUMENT_BYTES
from .service import summarize_document

MAX_MULTIPART_REQUEST_BYTES = MAX_DOCUMENT_BYTES + 64 * 1024

bp = Blueprint("document_summarization", __name__, url_prefix="/chat")


@bp.post("/summarize-document")
@require_api_key
def summarize_uploaded_document():
    if request.mimetype != "multipart/form-data":
        return jsonify(error="bad_request", message="A multipart document upload is required"), 400
    if request.content_length and request.content_length > MAX_MULTIPART_REQUEST_BYTES:
        return jsonify(
            error="document_too_large",
            message="The file must be 5 MB or smaller.",
        ), 413
    if request.form.get("consent") != "true":
        return jsonify(
            error="consent_required",
            message="Confirm that the extracted document text may be sent to Gemini.",
        ), 400

    uploaded_file = request.files.get("document")
    if uploaded_file is None or not uploaded_file.filename:
        return jsonify(error="missing_document", message="Choose a document to summarize"), 400

    content = uploaded_file.stream.read(MAX_DOCUMENT_BYTES + 1)
    try:
        reply = summarize_document(
            request.form.get("role", ""),
            uploaded_file.filename,
            content,
            request.form.get("instruction", ""),
        )
    except ChatbotError as error:
        return jsonify(error=error.code, message=error.message), error.status_code
    return jsonify(reply=reply)
