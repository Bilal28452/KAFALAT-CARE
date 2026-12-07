import json
import hashlib
import logging
import re

import requests
from django.conf import settings
from django.core.cache import cache
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_POST

from accounts.models import AccountProfile
from accounts.chatbot_records import is_record_lookup, local_record_reply
from accounts.chatbot_finance import donation_summary_pdf, donation_summary_reply, is_donation_summary_query
from accounts.chatbot_local import staff_portal_help_reply

logger = logging.getLogger(__name__)
CHILD_RISK_QUERY_PATTERN = re.compile(
    r"^\s*(?:(?:what|show|check|please)\s+(?:is\s+)?(?:the\s+)?)?"
    r"(?:child\s+)?(?:risk(?:\s+(?:score|assessment))?|wellbeing\s+score)"
    r"\s*(?:(?:for|of)\s+(?:child\s+)?)?"
    r"(?P<child_id>[A-Za-z0-9][A-Za-z0-9_-]{0,19})\s*[?.!]*\s*$",
    re.IGNORECASE,
)
MAX_BODY_SIZE = 10_000
MAX_MESSAGE_LENGTH = 1000
MAX_HISTORY_MESSAGES = 6
MAX_HISTORY_ITEM_LENGTH = 1000
PUBLIC_ROLE = "public"
ALLOWED_ROLES = {
    AccountProfile.ROLE_ADMIN,
    AccountProfile.ROLE_DONOR,
    AccountProfile.ROLE_SPONSOR,
    AccountProfile.ROLE_STAFF,
    AccountProfile.ROLE_CHILD,
    PUBLIC_ROLE,
}


def _increment_window(key, timeout):
    if cache.add(key, 1, timeout=timeout):
        return 1
    try:
        return cache.incr(key)
    except ValueError:
        cache.set(key, 1, timeout=timeout)
        return 1


def _is_rate_limited(request):
    if request.user.is_authenticated:
        identity = f"user:{request.user.pk}"
    else:
        identity = f"ip:{request.META.get('REMOTE_ADDR', 'unknown')}"
    identity_hash = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    minute_limit = getattr(settings, "CHATBOT_RATE_LIMIT_PER_MINUTE", 10)
    day_limit = getattr(settings, "CHATBOT_RATE_LIMIT_PER_DAY", 100)
    minute_count = _increment_window(f"chatbot:{identity_hash}:minute", 60)
    day_count = _increment_window(f"chatbot:{identity_hash}:day", 86400)
    return minute_count > minute_limit or day_count > day_limit


def _role_for_request(request):
    if not request.user.is_authenticated:
        return PUBLIC_ROLE
    if request.user.is_superuser:
        return AccountProfile.ROLE_ADMIN
    profile = AccountProfile.objects.filter(user=request.user).only("role").first()
    if profile and profile.role in ALLOWED_ROLES:
        return profile.role
    return PUBLIC_ROLE


def _validate_chat_payload(payload):
    if not isinstance(payload, dict):
        return None

    message = payload.get("message")
    if not isinstance(message, str) or not message.strip() or len(message) > MAX_MESSAGE_LENGTH:
        return None

    history = payload.get("history", [])
    if not isinstance(history, list) or len(history) > MAX_HISTORY_MESSAGES:
        return None

    validated_history = []
    for item in history:
        if not isinstance(item, dict):
            return None
        role = item.get("role")
        content = item.get("content")
        if (
            not isinstance(role, str)
            or role not in {"user", "assistant"}
            or not isinstance(content, str)
            or not content.strip()
            or len(content) > MAX_HISTORY_ITEM_LENGTH
        ):
            return None
        validated_history.append({"role": role, "content": content.strip()})

    return {"message": message.strip(), "history": validated_history}


def _local_child_risk_reply(request, message):
    match = CHILD_RISK_QUERY_PATTERN.fullmatch(message)
    if not match:
        return None

    role = _role_for_request(request)
    if not request.user.is_authenticated or role not in {
        AccountProfile.ROLE_ADMIN,
        AccountProfile.ROLE_STAFF,
    }:
        return 'Child risk assessments are only available to administrators and assigned care staff.'

    from accounts.dashboard import record_audit_log
    from children.health_analysis import can_access_child_health
    from children.models import Child
    from children.risk_scoring import score_child_wellbeing

    child = Child.objects.filter(child_id__iexact=match.group('child_id')).first()
    if child is None:
        return 'No authorized child record matches that ID.'
    allowed, _viewer_role = can_access_child_health(request.user, child)
    if not allowed:
        return 'No authorized child record matches that ID.'

    assessment = score_child_wellbeing(child)
    record_audit_log(
        request,
        'CHATBOT_RISK_QUERY',
        'Child Risk Scoring',
        record_id=child.child_id,
        details='Requested a local child risk assessment through the chatbot',
    )
    if not assessment['can_score']:
        return (
            f'No score is available for {child.child_id}. '
            f'{assessment["data_coverage"]}. '
            'Recent records in at least two domains are required.'
        )

    signal_groups = [
        f'{domain["label"]}: {", ".join(domain["signals"])}'
        for domain in assessment['domains']
        if domain['available'] and domain['signals']
    ]
    evidence = ' '.join(signal_groups) or 'No predefined signals were found in available records.'
    return (
        f'Child {child.child_id}: {assessment["score"]}/100 review-priority points '
        f'({assessment["risk_label"]}). {assessment["data_coverage"]}. '
        f'Evidence: {evidence} '
        'This is an unvalidated local rule-based review aid, not a diagnosis, '
        'probability, or trained Random Forest. Staff must review the records; '
        'no decision is automatic.'
    )


@require_POST
@csrf_protect
@never_cache
def chatbot_message(request):
    content_length = request.META.get("CONTENT_LENGTH")
    try:
        content_length = int(content_length or 0)
    except ValueError:
        return JsonResponse(
            {"error": "bad_request", "message": "The chat request has an invalid size."},
            status=400,
        )
    if content_length > MAX_BODY_SIZE:
        return JsonResponse(
            {"error": "request_too_large", "message": "The chat request is too large."},
            status=413,
        )
    if request.content_type != "application/json":
        return JsonResponse(
            {"error": "bad_request", "message": "A JSON request is required."},
            status=400,
        )

    try:
        body = request.body
        if len(body) > MAX_BODY_SIZE:
            return JsonResponse(
                {"error": "request_too_large", "message": "The chat request is too large."},
                status=413,
            )
        payload = json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return JsonResponse(
            {"error": "bad_request", "message": "The chat request is not valid JSON."},
            status=400,
        )

    validated_payload = _validate_chat_payload(payload)
    if validated_payload is None:
        return JsonResponse(
            {"error": "validation_error", "message": "The chat message or history is invalid."},
            status=400,
        )

    if is_donation_summary_query(validated_payload['message']):
        if _is_rate_limited(request):
            return JsonResponse(
                {"error": "rate_limited", "message": "The chat usage limit has been reached. Please try again later."},
                status=429,
            )
        return JsonResponse(donation_summary_reply(request))

    if is_record_lookup(validated_payload['message']):
        if _is_rate_limited(request):
            return JsonResponse(
                {"error": "rate_limited", "message": "The chat usage limit has been reached. Please try again later."},
                status=429,
            )
        return JsonResponse({"reply": local_record_reply(request, validated_payload['message']), "local": True})

    if CHILD_RISK_QUERY_PATTERN.fullmatch(validated_payload['message']):
        if _is_rate_limited(request):
            return JsonResponse(
                {"error": "rate_limited", "message": "The chat usage limit has been reached. Please try again later."},
                status=429,
            )
        local_risk_reply = _local_child_risk_reply(
            request,
            validated_payload['message'],
        )
        return JsonResponse({"reply": local_risk_reply, "local": True})

    staff_reply = staff_portal_help_reply(request, validated_payload['message'])
    if staff_reply is not None:
        if _is_rate_limited(request):
            return JsonResponse(
                {"error": "rate_limited", "message": "The chat usage limit has been reached. Please try again later."},
                status=429,
            )
        return JsonResponse({"reply": staff_reply, "local": True})

    api_key = settings.AI_SERVICE_API_KEY.strip()
    if not api_key:
        return JsonResponse(
            {"error": "service_misconfigured", "message": "The assistant is not configured yet."},
            status=503,
        )
    if _is_rate_limited(request):
        return JsonResponse(
            {"error": "rate_limited", "message": "The chat usage limit has been reached. Please try again later."},
            status=429,
        )

    validated_payload["role"] = _role_for_request(request)
    try:
        response = requests.post(
            f"{settings.AI_SERVICE_URL.rstrip('/')}/chat",
            json=validated_payload,
            headers={"X-API-Key": api_key},
            timeout=(3, 35),
        )
    except requests.Timeout:
        logger.warning("Chatbot AI service request timed out")
        staff_fallback = staff_portal_help_reply(request, validated_payload['message'], fallback=True)
        if staff_fallback is not None:
            return JsonResponse({"reply": staff_fallback, "local": True})
        return JsonResponse(
            {"error": "service_timeout", "message": "The assistant took too long to respond."},
            status=504,
        )
    except requests.RequestException:
        logger.warning("Chatbot AI service request failed")
        staff_fallback = staff_portal_help_reply(request, validated_payload['message'], fallback=True)
        if staff_fallback is not None:
            return JsonResponse({"reply": staff_fallback, "local": True})
        return JsonResponse(
            {"error": "service_unavailable", "message": "The assistant is temporarily unavailable."},
            status=503,
        )

    if response.status_code == 429:
        staff_fallback = staff_portal_help_reply(request, validated_payload['message'], fallback=True)
        if staff_fallback is not None:
            return JsonResponse({"reply": staff_fallback, "local": True})
        return JsonResponse(
            {"error": "rate_limited", "message": "The assistant has reached its current usage limit."},
            status=429,
        )
    if response.status_code != 200:
        logger.warning("Chatbot AI service returned HTTP status %s", response.status_code)
        staff_fallback = staff_portal_help_reply(request, validated_payload['message'], fallback=True)
        if staff_fallback is not None:
            return JsonResponse({"reply": staff_fallback, "local": True})
        return JsonResponse(
            {"error": "service_unavailable", "message": "The assistant is temporarily unavailable."},
            status=503,
        )

    try:
        result = response.json()
    except requests.JSONDecodeError:
        logger.warning("Chatbot AI service returned invalid JSON")
        staff_fallback = staff_portal_help_reply(request, validated_payload['message'], fallback=True)
        if staff_fallback is not None:
            return JsonResponse({"reply": staff_fallback, "local": True})
        return JsonResponse(
            {"error": "invalid_service_response", "message": "The assistant returned an invalid response."},
            status=502,
        )

    reply = result.get("reply") if isinstance(result, dict) else None
    if not isinstance(reply, str) or not reply.strip():
        logger.warning("Chatbot AI service response did not contain a reply")
        staff_fallback = staff_portal_help_reply(request, validated_payload['message'], fallback=True)
        if staff_fallback is not None:
            return JsonResponse({"reply": staff_fallback, "local": True})
        return JsonResponse(
            {"error": "invalid_service_response", "message": "The assistant returned an invalid response."},
            status=502,
        )
    return JsonResponse({"reply": reply.strip()})


@login_required(login_url='admin_login')
@never_cache
def chatbot_donation_summary_pdf(request):
    return donation_summary_pdf(request)
