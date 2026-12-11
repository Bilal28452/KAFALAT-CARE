import json
import hashlib
import logging

import requests
from django.conf import settings
from django.core.cache import cache
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.db.models import Avg, Count
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods, require_POST

from accounts.models import AccountProfile, ChatConversation, ChatMessage, LearningQuizAttempt
from accounts.chatbot_records import (
    is_record_lookup,
    local_record_reply,
    own_child_portal_reply,
    _authorized_admin_summary_reply,
    _authorized_staff_reply,
    _role_and_staff_kind,
    own_sponsor_reply,
    own_donor_reply,
)
from accounts.chatbot_finance import donation_summary_pdf
from accounts.chatbot_local import (
    offline_portal_reply,
    child_portal_help_reply,
    role_capabilities_reply,
    sponsor_portal_help_reply,
    sponsor_dashboard_help_reply,
    staff_portal_help_reply,
    public_organization_reply,
    role_functionality_reply,
)
from accounts.chatbot_learning import build_quiz, learning_level, public_questions, subject_key
from children.models import Child, EducationResult

logger = logging.getLogger(__name__)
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
    profile = AccountProfile.objects.filter(user=request.user).only("role").first()
    if profile and profile.role in ALLOWED_ROLES:
        return profile.role
    if request.user.is_superuser:
        return AccountProfile.ROLE_ADMIN
    return PUBLIC_ROLE


def _validate_chat_payload(payload):
    if not isinstance(payload, dict):
        return None

    message = payload.get("message")
    if not isinstance(message, str) or not message.strip() or len(message) > MAX_MESSAGE_LENGTH:
        return None

    conversation_id = payload.get("conversation_id")
    if conversation_id is not None:
        if isinstance(conversation_id, bool):
            return None
        try:
            conversation_id = int(conversation_id)
        except (TypeError, ValueError):
            return None
        if conversation_id <= 0:
            return None

    return {
        "message": message.strip(),
        "conversation_id": conversation_id,
    }


def _owned_conversation(request, conversation_id, role=None):
    role = role or _role_for_request(request)
    return ChatConversation.objects.filter(
        pk=conversation_id,
        user=request.user,
        role=role,
    ).first()


def _append_chat_message(conversation, role, content, *, is_local=False):
    message = conversation.messages.create(
        role=role,
        content=content,
        is_local=is_local,
    )
    conversation.save(update_fields=['updated_at'])
    return message


def _chat_message_json(message):
    return {
        'role': message.role,
        'content': message.content,
        'created_at': message.created_at.isoformat(),
        'is_local': message.is_local,
    }


@require_http_methods(["GET", "DELETE"])
@csrf_protect
@never_cache
def chatbot_conversations(request):
    if not request.user.is_authenticated:
        return JsonResponse({"error": "authentication_required"}, status=401)

    conversations = ChatConversation.objects.filter(
        user=request.user,
        role=_role_for_request(request),
    )
    if request.method == "DELETE":
        ChatConversation.objects.filter(user=request.user).delete()
        return JsonResponse({"deleted": True})

    conversations = conversations.annotate(message_count=Count('messages'))
    return JsonResponse({
        'conversations': [
            {
                'id': item.pk,
                'title': item.title,
                'updated_at': item.updated_at.isoformat(),
                'message_count': item.message_count,
            }
            for item in conversations
        ],
    })


@require_http_methods(["GET", "DELETE"])
@csrf_protect
@never_cache
def chatbot_conversation_detail(request, conversation_id):
    if not request.user.is_authenticated:
        return JsonResponse({"error": "authentication_required"}, status=401)

    conversation = _owned_conversation(request, conversation_id)
    if conversation is None:
        return JsonResponse({"error": "conversation_not_found"}, status=404)

    if request.method == "DELETE":
        conversation.delete()
        return JsonResponse({"deleted": True})

    return JsonResponse({
        'conversation': {
            'id': conversation.pk,
            'title': conversation.title,
            'role': conversation.role,
            'messages': [
                _chat_message_json(message)
                for message in conversation.messages.all()
            ],
        },
    })


@require_http_methods(["GET", "POST", "DELETE"])
@csrf_protect
@never_cache
def chatbot_learning(request):
    if not request.user.is_authenticated or _role_for_request(request) != AccountProfile.ROLE_CHILD:
        return JsonResponse({"error": "student_access_required"}, status=403)

    child = Child.objects.filter(portal_user=request.user).first()
    if child is None:
        return JsonResponse({"error": "student_profile_unavailable"}, status=404)

    if request.method in {'POST', 'DELETE'}:
        try:
            body_size = int(request.META.get('CONTENT_LENGTH') or 0)
        except (TypeError, ValueError):
            return JsonResponse({'error': 'invalid_request'}, status=400)
        if body_size > MAX_BODY_SIZE:
            return JsonResponse({'error': 'request_too_large'}, status=413)
        if _is_rate_limited(request):
            return JsonResponse({'error': 'rate_limited'}, status=429)

    subjects = list(
        EducationResult.objects.filter(child=child, course__isnull=False)
        .order_by('course__title')
        .values_list('course__title', flat=True)
        .distinct()
    )
    for standard in ('Math', 'English', 'Science'):
        if standard not in subjects:
            subjects.append(standard)
    subjects = [subject for subject in subjects if subject_key(subject)]

    if request.method == 'GET':
        attempts = LearningQuizAttempt.objects.filter(
            user=request.user,
            child=child,
            completed_at__isnull=False,
        )
        recent = [
            {
                'subject': attempt.subject,
                'score': attempt.score,
                'level': learning_level(attempt.score or 0),
                'completed_at': attempt.completed_at.isoformat(),
            }
            for attempt in attempts[:20]
        ]
        subject_summary = [
            {
                'subject': item['subject'],
                'average_score': round(item['average_score']),
                'attempts': item['attempts'],
                'level': learning_level(round(item['average_score'])),
            }
            for item in attempts.values('subject').annotate(
                average_score=Avg('score'),
                attempts=Count('pk'),
            ).order_by('subject')
        ]
        return JsonResponse({
            'subjects': subjects,
            'grade': child.get_education_level_display() or 'your current level',
            'subject_summary': subject_summary,
            'recent_results': recent,
        })

    if request.method == 'DELETE':
        LearningQuizAttempt.objects.filter(user=request.user, child=child).delete()
        return JsonResponse({'deleted': True})

    try:
        payload = json.loads(request.body or b'{}')
    except (UnicodeDecodeError, json.JSONDecodeError):
        return JsonResponse({'error': 'invalid_request'}, status=400)
    if not isinstance(payload, dict):
        return JsonResponse({'error': 'invalid_request'}, status=400)

    action = payload.get('action')
    if action == 'start':
        subject = payload.get('subject')
        if not isinstance(subject, str) or subject not in subjects:
            return JsonResponse({'error': 'Choose a listed study subject.'}, status=400)
        questions = build_quiz(subject, child.education_level)
        attempt = LearningQuizAttempt.objects.create(
            user=request.user,
            child=child,
            subject=subject,
            grade_level=child.education_level,
            questions=questions,
        )
        return JsonResponse({
            'quiz_id': attempt.pk,
            'subject': subject,
            'grade': child.get_education_level_display() or 'your current level',
            'questions': public_questions(questions),
        })

    if action == 'submit':
        try:
            quiz_id = int(payload.get('quiz_id'))
        except (TypeError, ValueError):
            return JsonResponse({'error': 'Invalid quiz.'}, status=400)
        answers = payload.get('answers')
        attempt = LearningQuizAttempt.objects.filter(
            pk=quiz_id,
            user=request.user,
            child=child,
            completed_at__isnull=True,
        ).first()
        if attempt is None:
            return JsonResponse({'error': 'Quiz not found or already completed.'}, status=404)
        if not isinstance(answers, list) or len(answers) != len(attempt.questions):
            return JsonResponse({'error': 'Please answer every question.'}, status=400)
        if any(isinstance(answer, bool) or not isinstance(answer, int) or answer not in range(4) for answer in answers):
            return JsonResponse({'error': 'One or more answers are invalid.'}, status=400)

        correct = sum(answer == question['answer'] for answer, question in zip(answers, attempt.questions))
        score = round(correct * 100 / len(attempt.questions))
        attempt.answers = answers
        attempt.score = score
        attempt.completed_at = timezone.now()
        attempt.save(update_fields=['answers', 'score', 'completed_at'])
        return JsonResponse({
            'score': score,
            'correct': correct,
            'total': len(attempt.questions),
            'level': learning_level(score),
            'feedback': [
                {
                    'prompt': question['prompt'],
                    'correct': answer == question['answer'],
                    'correct_answer': question['choices'][question['answer']],
                    'explanation': question['explanation'],
                }
                for answer, question in zip(answers, attempt.questions)
            ],
            'next_step': (
                'Review the explanations, then try another subject or quiz.'
                if score < 70 else 'Great work. Try a different subject or a new quiz to keep learning.'
            ),
        })

    return JsonResponse({'error': 'Unknown learning action.'}, status=400)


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
            {"error": "validation_error", "message": "The chat message or conversation is invalid."},
            status=400,
        )

    if _is_rate_limited(request):
        return JsonResponse(
            {"error": "rate_limited", "message": "The chat usage limit has been reached. Please try again later."},
            status=429,
        )

    role = _role_for_request(request)
    conversation = None
    if request.user.is_authenticated and validated_payload['conversation_id'] is not None:
        conversation = _owned_conversation(
            request,
            validated_payload['conversation_id'],
            role,
        )
        if conversation is None:
            return JsonResponse({"error": "conversation_not_found"}, status=404)

    message_text = validated_payload['message']
    local_reply = None
    public_reply = public_organization_reply(message_text) if role == PUBLIC_ROLE else None
    admin_reply = (
        _authorized_admin_summary_reply(request, message_text)
        if role == AccountProfile.ROLE_ADMIN else None
    )
    staff_reply = (
        _authorized_staff_reply(request, _role_and_staff_kind(request)[1], message_text)
        if role == AccountProfile.ROLE_STAFF else None
    )
    role_specific_reply = public_reply or (
        admin_reply
        or staff_reply
        or own_sponsor_reply(request, message_text)
        or own_donor_reply(request, message_text)
        or own_child_portal_reply(request, message_text)
        or role_functionality_reply(request, role, message_text)
        or role_capabilities_reply(request, role, message_text)
        or sponsor_dashboard_help_reply(role, message_text)
        or sponsor_portal_help_reply(request, message_text)
        or child_portal_help_reply(request, message_text)
    )
    if role_specific_reply is not None:
        local_reply = role_specific_reply
    elif is_record_lookup(message_text):
        local_reply = local_record_reply(request, message_text)
    else:
        local_reply = staff_portal_help_reply(request, message_text)

    api_key = settings.AI_SERVICE_API_KEY.strip()
    if local_reply is None and not api_key:
        local_reply = offline_portal_reply(request, role, message_text)

    if request.user.is_authenticated and conversation is None:
        conversation = ChatConversation.objects.create(
            user=request.user,
            role=role,
            title=message_text[:160],
        )

    if local_reply is not None:
        if not request.user.is_authenticated:
            return JsonResponse({"reply": local_reply, "local": True})
        _append_chat_message(
            conversation,
            ChatMessage.ROLE_USER,
            message_text,
            is_local=True,
        )
        _append_chat_message(
            conversation,
            ChatMessage.ROLE_ASSISTANT,
            local_reply,
            is_local=True,
        )
        return JsonResponse({
            "reply": local_reply,
            "local": True,
            "conversation_id": conversation.pk,
        })

    provider_history = []
    user_message = None
    if request.user.is_authenticated:
        provider_history = list(
            conversation.messages.filter(is_local=False)
            .order_by('-created_at', '-pk')[:MAX_HISTORY_MESSAGES]
        )
        provider_history.reverse()
        provider_history = [
            {
                'role': item.role,
                'content': item.content[:MAX_HISTORY_ITEM_LENGTH],
            }
            for item in provider_history
        ]
        user_message = _append_chat_message(
            conversation,
            ChatMessage.ROLE_USER,
            message_text,
        )
    ai_payload = {
        'role': role,
        'message': message_text,
        'history': provider_history,
    }

    def save_local_fallback(reply):
        if not request.user.is_authenticated:
            return JsonResponse({'reply': reply, 'local': True})
        user_message.is_local = True
        user_message.save(update_fields=['is_local'])
        _append_chat_message(
            conversation,
            ChatMessage.ROLE_ASSISTANT,
            reply,
            is_local=True,
        )
        return JsonResponse({
            'reply': reply,
            'local': True,
            'conversation_id': conversation.pk,
        })

    try:
        response = requests.post(
            f"{settings.AI_SERVICE_URL.rstrip('/')}/chat",
            json=ai_payload,
            headers={"X-API-Key": api_key},
            timeout=(3, 35),
        )
    except requests.Timeout:
        logger.warning("Chatbot AI service request timed out")
        return save_local_fallback(offline_portal_reply(request, role, message_text))
    except requests.RequestException:
        logger.warning("Chatbot AI service request failed")
        return save_local_fallback(offline_portal_reply(request, role, message_text))

    if response.status_code == 429:
        return save_local_fallback(offline_portal_reply(request, role, message_text))
    if response.status_code != 200:
        logger.warning("Chatbot AI service returned HTTP status %s", response.status_code)
        return save_local_fallback(offline_portal_reply(request, role, message_text))

    try:
        result = response.json()
    except requests.JSONDecodeError:
        logger.warning("Chatbot AI service returned invalid JSON")
        return save_local_fallback(offline_portal_reply(request, role, message_text))

    reply = result.get("reply") if isinstance(result, dict) else None
    if not isinstance(reply, str) or not reply.strip():
        logger.warning("Chatbot AI service response did not contain a reply")
        return save_local_fallback(offline_portal_reply(request, role, message_text))

    reply = reply.strip()
    if not request.user.is_authenticated:
        return JsonResponse({"reply": reply})
    _append_chat_message(conversation, ChatMessage.ROLE_ASSISTANT, reply)
    return JsonResponse({
        "reply": reply,
        "conversation_id": conversation.pk,
    })


@login_required(login_url='admin_login')
@never_cache
def chatbot_donation_summary_pdf(request):
    return donation_summary_pdf(request)
