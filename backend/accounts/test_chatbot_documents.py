from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import AccountProfile


@override_settings(
    AI_SERVICE_URL="http://ai.test",
    AI_SERVICE_API_KEY="django-to-ai-key",
)
class ChatbotDocumentBridgeTests(TestCase):
    def setUp(self):
        cache.clear()
        self.endpoint = reverse("chatbot_document_summary")
        self.user = get_user_model().objects.create_user(
            username="document-sponsor",
            password="test-password",
        )
        AccountProfile.objects.create(user=self.user, role=AccountProfile.ROLE_SPONSOR)

    def post_document(self, filename="notes.txt", content=b"Document text.", consent="true", **extra):
        data = {
            "document": SimpleUploadedFile(
                filename,
                content,
                content_type="application/octet-stream",
            ),
            "instruction": "Summarize in simple language.",
            "consent": consent,
        }
        data.update(extra)
        return self.client.post(self.endpoint, data)

    @patch("accounts.views.chatbot_document_views.requests.post")
    def test_document_upload_requires_sign_in(self, post):
        result = self.post_document()

        self.assertEqual(result.status_code, 401)
        self.assertEqual(result.json()["error"], "authentication_required")
        post.assert_not_called()

    @patch("accounts.views.chatbot_document_views.requests.post")
    def test_document_upload_requires_consent(self, post):
        self.client.force_login(self.user)

        result = self.post_document(consent="false")

        self.assertEqual(result.status_code, 400)
        self.assertEqual(result.json()["error"], "consent_required")
        post.assert_not_called()

    @patch("accounts.views.chatbot_document_views.requests.post")
    def test_document_upload_rejects_unsupported_file_before_proxying(self, post):
        self.client.force_login(self.user)

        result = self.post_document(filename="archive.zip")

        self.assertEqual(result.status_code, 400)
        self.assertEqual(result.json()["error"], "unsupported_file_type")
        post.assert_not_called()

    @patch("accounts.views.chatbot_document_views.requests.post")
    def test_document_is_forwarded_with_session_role_and_consent(self, post):
        self.client.force_login(self.user)
        response = Mock(status_code=200)
        response.json.return_value = {"reply": "Summary"}
        post.return_value = response

        result = self.post_document()

        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["reply"], "Summary")
        self.assertIsInstance(result.json()["conversation_id"], int)
        self.assertEqual(post.call_args.kwargs["data"]["role"], "sponsor")
        self.assertEqual(post.call_args.kwargs["data"]["consent"], "true")
        self.assertEqual(
            post.call_args.kwargs["files"]["document"][:2],
            ("notes.txt", b"Document text."),
        )
