"""Web Push delivery for saved in-app notifications."""
import json
import logging
from pathlib import Path

from requests.exceptions import RequestException
from django.conf import settings
from django.urls import reverse

from .models import Notification, WebPushSubscription

logger = logging.getLogger(__name__)

GENERIC_PUSH_TITLE = 'KafalatCare update'
GENERIC_PUSH_BODY = 'You have a new notification. Sign in to view it.'


def web_push_is_configured():
    return bool(
        getattr(settings, 'WEB_PUSH_ENABLED', False)
        and getattr(settings, 'WEB_PUSH_VAPID_PUBLIC_KEY', '')
        and getattr(settings, 'WEB_PUSH_VAPID_PRIVATE_KEY', '')
    )


def _private_key_value():
    value = settings.WEB_PUSH_VAPID_PRIVATE_KEY
    key_path = Path(value)
    if not key_path.is_absolute():
        key_path = (settings.REPO_ROOT / key_path).resolve()
    if key_path.is_file():
        return str(key_path)
    return value


def _send(subscription, payload):
    from pywebpush import WebPushException, webpush

    subscription_info = {
        'endpoint': subscription.endpoint,
        'keys': {
            'p256dh': subscription.p256dh,
            'auth': subscription.auth,
        },
    }
    try:
        webpush(
            subscription_info=subscription_info,
            data=json.dumps(payload),
            vapid_private_key=_private_key_value(),
            vapid_claims={'sub': settings.WEB_PUSH_VAPID_SUBJECT},
            ttl=60,
            timeout=8,
        )
        return True
    except WebPushException as error:
        response = getattr(error, 'response', None)
        status_code = getattr(response, 'status_code', None)
        if status_code in {404, 410}:
            subscription.delete()
            logger.info('Removed an expired web-push subscription.')
        else:
            logger.warning('Web-push provider rejected a notification (HTTP %s).', status_code)
        return False
    except RequestException as error:
        # Requests may include the unguessable subscription URL in its exception.
        # Log only the exception type so push credentials never land in logs.
        logger.warning('Could not reach the web-push provider (%s).', type(error).__name__)
        return False
    except Exception:
        logger.exception('Could not send a web-push notification.')
        return False


def send_notification_push(notification_id):
    if not web_push_is_configured():
        return 0
    notification = Notification.objects.filter(pk=notification_id).only(
        'recipient_id',
    ).first()
    if notification is None:
        return 0

    payload = {
        'title': GENERIC_PUSH_TITLE,
        'body': GENERIC_PUSH_BODY,
        'url': reverse('notification_open', kwargs={'pk': notification.pk}),
    }
    subscriptions = WebPushSubscription.objects.filter(user_id=notification.recipient_id)
    return sum(1 for subscription in subscriptions if _send(subscription, payload))


def send_test_push(user):
    if not web_push_is_configured():
        return 0
    payload = {
        'title': GENERIC_PUSH_TITLE,
        'body': 'Push notifications are working on this device.',
        'url': reverse('notification_list'),
    }
    subscriptions = WebPushSubscription.objects.filter(user=user)
    return sum(1 for subscription in subscriptions if _send(subscription, payload))
