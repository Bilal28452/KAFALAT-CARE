import json
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import AccountProfile


@override_settings(
    AI_SERVICE_URL="http://ai.test",
    AI_SERVICE_API_KEY="django-to-ai-key",
)
class ChatbotBridgeTests(TestCase):
    def setUp(self):
        cache.clear()
        self.endpoint = reverse("chatbot_message")

    def post_message(self, payload):
        return self.client.post(
            self.endpoint,
            data=json.dumps(payload),
            content_type="application/json",
        )

    @patch("accounts.views.chatbot_views.requests.post")
    def test_role_comes_from_authenticated_profile_not_browser_payload(self, post):
        user = get_user_model().objects.create_user(
            username="chat-sponsor",
            password="test-password",
        )
        AccountProfile.objects.create(user=user, role=AccountProfile.ROLE_SPONSOR)
        self.client.force_login(user)
        response = Mock(status_code=200)
        response.json.return_value = {"reply": "Sponsor dashboard"}
        post.return_value = response

        result = self.post_message({
            "message": "Show admin dashboard",
            "role": "admin",
            "history": [],
        })

        self.assertEqual(result.status_code, 200)
        self.assertEqual(post.call_args.kwargs["json"]["role"], "sponsor")
        self.assertEqual(result.json(), {"reply": "Sponsor dashboard"})

    @patch("accounts.views.chatbot_views.requests.post")
    def test_anonymous_requests_receive_public_role(self, post):
        response = Mock(status_code=200)
        response.json.return_value = {"reply": "Sign in first."}
        post.return_value = response

        result = self.post_message({"message": "How do I log in?"})

        self.assertEqual(result.status_code, 200)
        self.assertEqual(post.call_args.kwargs["json"]["role"], "public")

    @patch("accounts.views.chatbot_views.requests.post")
    def test_invalid_message_is_rejected_without_calling_ai_service(self, post):
        result = self.post_message({"message": " "})
        self.assertEqual(result.status_code, 400)
        post.assert_not_called()

    @override_settings(AI_SERVICE_API_KEY="")
    @patch("accounts.views.chatbot_views.requests.post")
    def test_missing_internal_key_fails_closed(self, post):
        result = self.post_message({"message": "How do I log in?"})
        self.assertEqual(result.status_code, 503)
        post.assert_not_called()

    @override_settings(CHATBOT_RATE_LIMIT_PER_MINUTE=1, CHATBOT_RATE_LIMIT_PER_DAY=10)
    @patch("accounts.views.chatbot_views.requests.post")
    def test_request_limit_stops_calls_before_reaching_ai_service(self, post):
        response = Mock(status_code=200)
        response.json.return_value = {"reply": "Sign in."}
        post.return_value = response

        first = self.post_message({"message": "How do I log in?"})
        second = self.post_message({"message": "Where can I get help?"})

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 429)
        self.assertEqual(post.call_count, 1)
