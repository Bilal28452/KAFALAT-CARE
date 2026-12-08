import logging
from pathlib import Path

import requests
from django.conf import settings
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_POST

from accounts.models import ChatConversation, ChatMessage

from .chatbot_views import (
    _append_chat_message,
    _is_rate_limited,
    _owned_conversation,
    _role_for_request,
)

logger = logging.getLogger(__name__)
MAX_DOCUMENT_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_MULTIPART_REQUEST_BYTES = MAX_DOCUMENT_UPLOAD_BYTES + 64 * 1024
MAX_SUMMARY_INSTRUCTION_LENGTH = 1000
ALLOWED_DOCUMENT_EXTENSIONS = {".pdf", ".docx", ".txt"}


@require_POST
@csrf_protect
@never_cache
def chatbot_document_summary(request):
    if not request.user.is_authenticated:
        return JsonResponse(
            {"error": "authentication_required", "message": "Sign in to summarize a document."},
            status=401,
        )

    content_length = request.META.get("CONTENT_LENGTH")
    try:
        content_length = int(content_length or 0)
    except ValueError:
        return JsonResponse(
            {"error": "bad_request", "message": "The upload request has an invalid size."},
            status=400,
        )
    if content_length > MAX_MULTIPART_REQUEST_BYTES:
        return JsonResponse(
            {"error": "document_too_large", "message": "The file must be 5 MB or smaller."},
            status=413,
        )
    if not request.content_type.startswith("multipart/form-data"):
        return JsonResponse(
            {"error": "bad_request", "message": "A multipart document upload is required."},
            status=400,
        )
    if request.POST.get("consent") != "true":
        return JsonResponse(
            {
                "error": "consent_required",
                "message": "Confirm that the extracted document text may be sent to Gemini.",
            },
            status=400,
        )
    instruction = request.POST.get("instruction", "")
    if len(instruction) > MAX_SUMMARY_INSTRUCTION_LENGTH:
        return JsonResponse(
            {"error": "validation_error", "message": "The summary request is too long."},
            status=400,
        )

    uploaded_file = request.FILES.get("document")
    if uploaded_file is None or not uploaded_file.name:
        return JsonResponse(
            {"error": "missing_document", "message": "Choose a document to summarize."},
            status=400,
        )
    if Path(uploaded_file.name).suffix.casefold() not in ALLOWED_DOCUMENT_EXTENSIONS:
        return JsonResponse(
            {"error": "unsupported_file_type", "message": "Upload a PDF, DOCX, or TXT file."},
            status=400,
        )
    if uploaded_file.size > MAX_DOCUMENT_UPLOAD_BYTES:
        return JsonResponse(
            {"error": "document_too_large", "message": "The file must be 5 MB or smaller."},
            status=413,
        )
    content = uploaded_file.read(MAX_DOCUMENT_UPLOAD_BYTES + 1)
    if len(content) > MAX_DOCUMENT_UPLOAD_BYTES:
        return JsonResponse(
            {"error": "document_too_large", "message": "The file must be 5 MB or smaller."},
            status=413,
        )

    role = _role_for_request(request)
    conversation_id = request.POST.get('conversation_id')
    conversation = None
    if conversation_id:
        try:
            parsed_conversation_id = int(conversation_id)
        except (TypeError, ValueError):
            return JsonResponse(
                {"error": "validation_error", "message": "The selected conversation is invalid."},
                status=400,
            )
        if parsed_conversation_id <= 0:
            return JsonResponse(
                {"error": "validation_error", "message": "The selected conversation is invalid."},
                status=400,
            )
        conversation = _owned_conversation(request, parsed_conversation_id, role)
        if conversation is None:
            return JsonResponse({"error": "conversation_not_found"}, status=404)

    api_key = settings.AI_SERVICE_API_KEY.strip()
    if not api_key:
        return JsonResponse(
            {"error": "service_misconfigured", "message": "The assistant is not configured yet."},
            status=503,
        )
    if _is_rate_limited(request):
        return JsonResponse(
            {"error": "rate_limited", "message": "The assistant usage limit has been reached. Please try again later."},
            status=429,
        )

    try:
        response = requests.post(
            f"{settings.AI_SERVICE_URL.rstrip('/')}/chat/summarize-document",
            data={
                "role": role,
                "instruction": instruction,
                "consent": "true",
            },
            files={
                "document": (
                    Path(uploaded_file.name).name,
                    content,
                    uploaded_file.content_type or "application/octet-stream",
                ),
            },
            headers={"X-API-Key": api_key},
            timeout=(3, 60),
        )
    except requests.Timeout:
        logger.warning("Chatbot document summarization request timed out")
        return JsonResponse(
            {"error": "service_timeout", "message": "The document took too long to summarize."},
            status=504,
        )
    except requests.RequestException:
        logger.warning("Chatbot document summarization service request failed")
        return JsonResponse(
            {"error": "service_unavailable", "message": "Document summarization is temporarily unavailable."},
            status=503,
        )

    try:
        result = response.json()
    except requests.JSONDecodeError:
        logger.warning("Chatbot document summarization service returned invalid JSON")
        return JsonResponse(
            {"error": "invalid_service_response", "message": "The assistant returned an invalid response."},
            status=502,
        )

    if response.status_code != 200:
        if response.status_code in {400, 413, 422, 429} and isinstance(result, dict):
            return JsonResponse(
                {
                    "error": result.get("error", "document_error"),
                    "message": result.get("message", "The document could not be summarized."),
                },
                status=response.status_code,
            )
        logger.warning("Chatbot document summarization service returned HTTP status %s", response.status_code)
        return JsonResponse(
            {"error": "service_unavailable", "message": "Document summarization is temporarily unavailable."},
            status=503,
        )

    reply = result.get("reply") if isinstance(result, dict) else None
    if not isinstance(reply, str) or not reply.strip():
        logger.warning("Chatbot document summarization response did not contain a reply")
        return JsonResponse(
            {"error": "invalid_service_response", "message": "The assistant returned an invalid response."},
            status=502,
        )
    filename = Path(uploaded_file.name).name[:120]
    user_message = f'Summarize document: {filename}'
    if instruction.strip():
        user_message += f'\nFocus: {instruction.strip()}'
    if conversation is None:
        conversation = ChatConversation.objects.create(
            user=request.user,
            role=role,
            title=user_message[:160],
        )
    _append_chat_message(
        conversation,
        ChatMessage.ROLE_USER,
        user_message,
        is_local=True,
    )
    _append_chat_message(
        conversation,
        ChatMessage.ROLE_ASSISTANT,
        reply.strip(),
        is_local=True,
    )
    return JsonResponse({
        "reply": reply.strip(),
        "conversation_id": conversation.pk,
    })
