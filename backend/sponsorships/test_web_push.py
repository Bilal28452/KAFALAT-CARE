import base64
import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import WebPushSubscription


def encoded_bytes(size):
    return base64.urlsafe_b64encode(bytes(range(size))).rstrip(b'=').decode('ascii')


class WebPushEndpointTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(username='push-user', password='test-password')
        self.other = user_model.objects.create_user(username='other-push-user', password='test-password')

    @override_settings(WEB_PUSH_ENABLED=True, WEB_PUSH_VAPID_PUBLIC_KEY='test-public-key')
    def test_public_config_exposes_only_public_key_and_sets_csrf_cookie(self):
        response = self.client.get(reverse('push_config'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'enabled': True, 'public_key': 'test-public-key'})
        self.assertIn('csrftoken', response.cookies)

    def test_subscription_requires_authentication(self):
        response = self.client.post(
            reverse('push_subscription'),
            data=json.dumps({}),
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 302)

    def test_valid_subscription_is_saved_and_can_be_removed_by_its_owner(self):
        self.client.force_login(self.user)
        endpoint = 'https://fcm.googleapis.com/fcm/send/test-device'
        payload = {
            'endpoint': endpoint,
            'keys': {'p256dh': encoded_bytes(65), 'auth': encoded_bytes(16)},
        }
        response = self.client.post(
            reverse('push_subscription'), data=json.dumps(payload), content_type='application/json'
        )
        self.assertEqual(response.status_code, 201)
        self.assertTrue(WebPushSubscription.objects.filter(user=self.user, endpoint=endpoint).exists())

        response = self.client.delete(
            reverse('push_subscription'), data=json.dumps({'endpoint': endpoint}), content_type='application/json'
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(WebPushSubscription.objects.filter(endpoint=endpoint).exists())

    def test_other_user_cannot_delete_subscription(self):
        endpoint = 'https://fcm.googleapis.com/fcm/send/owned-by-first-user'
        WebPushSubscription.objects.create(
            user=self.user,
            endpoint=endpoint,
            p256dh=encoded_bytes(65),
            auth=encoded_bytes(16),
        )
        self.client.force_login(self.other)
        response = self.client.delete(
            reverse('push_subscription'), data=json.dumps({'endpoint': endpoint}), content_type='application/json'
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(WebPushSubscription.objects.filter(user=self.user, endpoint=endpoint).exists())

    def test_invalid_subscription_is_rejected(self):
        self.client.force_login(self.user)
        response = self.client.post(
            reverse('push_subscription'),
            data=json.dumps({'endpoint': 'http://example.com/push', 'keys': {}}),
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(WebPushSubscription.objects.count(), 0)

    @override_settings(WEB_PUSH_ENABLED=True)
    def test_push_status_includes_unread_notification_count(self):
        from .models import Notification
        from accounts.models import AccountProfile

        AccountProfile.objects.create(user=self.user, role=AccountProfile.ROLE_DONOR)
        Notification.objects.create(
            recipient=self.user,
            title='Test notification',
            body='Test body',
            portal_role=AccountProfile.ROLE_DONOR,
        )
        self.client.force_login(self.user)
        response = self.client.get(reverse('push_status'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['unread_count'], 1)

    @override_settings(WEB_PUSH_ENABLED=True, WEB_PUSH_VAPID_PUBLIC_KEY='public', WEB_PUSH_VAPID_PRIVATE_KEY='private')
    def test_notification_uses_generic_push_copy(self):
        from .models import Notification
        from .web_push import GENERIC_PUSH_BODY, GENERIC_PUSH_TITLE, send_notification_push

        subscription = WebPushSubscription.objects.create(
            user=self.user,
            endpoint='https://fcm.googleapis.com/fcm/send/test-device',
            p256dh=encoded_bytes(65),
            auth=encoded_bytes(16),
        )
        notification = Notification.objects.create(
            recipient=self.user,
            title='Private health update',
            body='Sensitive private details',
        )
        with patch('sponsorships.web_push._send', return_value=True) as send:
            self.assertEqual(send_notification_push(notification.pk), 1)
        payload = send.call_args.args[1]
        self.assertEqual(payload['title'], GENERIC_PUSH_TITLE)
        self.assertEqual(payload['body'], GENERIC_PUSH_BODY)
        self.assertNotIn('Sensitive private details', json.dumps(payload))
        self.assertEqual(send.call_args.args[0], subscription)
