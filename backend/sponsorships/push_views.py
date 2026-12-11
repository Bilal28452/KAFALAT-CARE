"""Authenticated browser push subscription endpoints."""
import base64
import json
from pathlib import Path
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import FileResponse, JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from .models import WebPushSubscription
from .web_push import send_test_push, web_push_is_configured

MAX_SUBSCRIPTION_BODY = 8192


def _json_body(request):
    try:
        if len(request.body) > MAX_SUBSCRIPTION_BODY:
            return None
        payload = json.loads(request.body or b'{}')
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def _valid_endpoint(value):
    if not isinstance(value, str) or len(value) > 4096:
        return False
    parsed = urlsplit(value)
    if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password:
        return False
    host = parsed.hostname.casefold().rstrip('.')
    return (
        host == 'fcm.googleapis.com'
        or host.endswith('.push.services.mozilla.com')
        or host == 'push.services.mozilla.com'
        or host.endswith('.notify.windows.com')
        or host in {'push.apple.com', 'web.push.apple.com'}
    )


def _valid_key(value, expected_length):
    if not isinstance(value, str) or len(value) > 200:
        return False
    try:
        decoded = base64.urlsafe_b64decode(value + ('=' * (-len(value) % 4)))
    except (ValueError, TypeError):
        return False
    return len(decoded) == expected_length


@require_GET
@never_cache
@ensure_csrf_cookie
def push_config(request):
    return JsonResponse({
        'enabled': web_push_is_configured(),
        'public_key': getattr(settings, 'WEB_PUSH_VAPID_PUBLIC_KEY', ''),
    })


@login_required(login_url='admin_login')
@require_GET
@never_cache
def push_status(request):
    endpoints = list(WebPushSubscription.objects.filter(user=request.user).values_list('endpoint', flat=True))
    from .communication_context import notifications_for

    return JsonResponse({
        'enabled': web_push_is_configured(),
        'endpoints': endpoints,
        'unread_count': notifications_for(request.user).filter(read_at__isnull=True).count(),
    })


@login_required(login_url='admin_login')
@require_http_methods(['POST', 'DELETE'])
@csrf_protect
@never_cache
def push_subscription(request):
    if request.method == 'DELETE':
        payload = _json_body(request)
        endpoint = payload.get('endpoint') if payload else None
        if not _valid_endpoint(endpoint):
            return JsonResponse({'error': 'invalid_subscription'}, status=400)
        WebPushSubscription.objects.filter(user=request.user, endpoint=endpoint).delete()
        return JsonResponse({'deleted': True})

    payload = _json_body(request)
    keys = payload.get('keys') if payload else None
    if (
        not payload
        or not _valid_endpoint(payload.get('endpoint'))
        or not isinstance(keys, dict)
        or not _valid_key(keys.get('p256dh'), 65)
        or not _valid_key(keys.get('auth'), 16)
    ):
        return JsonResponse({'error': 'invalid_subscription'}, status=400)

    user_agent = request.META.get('HTTP_USER_AGENT', '')[:500]
    subscription, created = WebPushSubscription.objects.update_or_create(
        endpoint=payload['endpoint'],
        defaults={
            'user': request.user,
            'p256dh': keys['p256dh'],
            'auth': keys['auth'],
            'user_agent': user_agent,
        },
    )
    return JsonResponse({'subscribed': True, 'created': created}, status=201 if created else 200)


@login_required(login_url='admin_login')
@require_POST
@csrf_protect
@never_cache
def push_test(request):
    if not web_push_is_configured():
        return JsonResponse({'error': 'push_not_configured'}, status=503)
    if not WebPushSubscription.objects.filter(user=request.user).exists():
        return JsonResponse({'error': 'no_subscriptions'}, status=400)
    sent = send_test_push(request.user)
    return JsonResponse({'sent': sent}, status=200 if sent else 502)


@require_GET
@never_cache
def service_worker(request):
    worker_path = settings.REPO_ROOT / 'frontend' / 'static' / 'service-worker.js'
    response = FileResponse(worker_path.open('rb'), content_type='application/javascript; charset=utf-8')
    response['Service-Worker-Allowed'] = '/'
    response['Cache-Control'] = 'no-cache'
    return response
