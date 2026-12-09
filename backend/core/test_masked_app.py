from django.contrib.auth import get_user_model
from django.test import Client, TestCase

from accounts.models import AccountProfile
from staff_management.models import StaffMember


class MaskedAppTests(TestCase):
    def test_generic_entry_returns_navigation_shell(self):
        response = self.client.get("/app/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="kc-masked-url-config"')
        self.assertContains(response, 'id="kc-loading-overlay"')
        self.assertContains(response, "masked_navigation.css")
        self.assertContains(response, "masked_navigation.js")

    def test_existing_pages_receive_masked_navigation_bootstrap(self):
        response = self.client.get("/accounts/admin_login/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="kc-masked-url-config"')
        self.assertContains(response, '"route": "/accounts/admin_login/"')
        self.assertEqual(
            response["X-KC-Page-Route"],
            "/accounts/admin_login/",
        )

    def test_generic_endpoint_dispatches_existing_public_page(self):
        response = self.client.post(
            "/app/",
            HTTP_X_KC_TARGET="/accounts/admin_login/",
            HTTP_X_KC_METHOD="GET",
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Login as:")
        self.assertFalse(response.context["form"].is_bound)
        self.assertFalse(response.context["form"].errors)
        self.assertEqual(
            response["X-KC-Page-Route"],
            "/accounts/admin_login/",
        )

    def test_generic_endpoint_forwards_post_form_data(self):
        response = self.client.post(
            "/app/",
            {
                "email": "missing@example.com",
                "password": "wrong-password",
                "role": "admin",
            },
            HTTP_X_KC_TARGET="/accounts/admin_login/",
            HTTP_X_KC_METHOD="POST",
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Invalid login credentials.")

    def test_generic_endpoint_preserves_login_protection(self):
        response = self.client.post(
            "/app/",
            HTTP_X_KC_TARGET="/accounts/dashboard/?section=overview",
            HTTP_X_KC_METHOD="GET",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["X-KC-Navigation-Redirect"], "1")
        self.assertEqual(response.json()["method"], "GET")
        self.assertIn(
            "/accounts/admin_login/",
            response.json()["redirect"],
        )

    def test_generic_endpoint_dispatches_authorized_dashboard_with_query_state(self):
        user = get_user_model().objects.create_superuser(
            username="masked-route-admin",
            email="masked-route-admin@example.com",
            password="test-password",
        )
        AccountProfile.objects.get_or_create(
            user=user,
            defaults={"role": AccountProfile.ROLE_ADMIN},
        )
        self.client.force_login(user)

        response = self.client.post(
            "/app/",
            HTTP_X_KC_TARGET="/accounts/dashboard/?section=overview",
            HTTP_X_KC_METHOD="GET",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response["X-KC-Page-Route"],
            "/accounts/dashboard/?section=overview",
        )

    def test_generic_endpoint_displays_ai_tools_for_admin(self):
        user = get_user_model().objects.create_superuser(
            username="masked-ai-admin",
            email="masked-ai-admin@example.com",
            password="test-password",
        )
        self.client.force_login(user)

        response = self.client.post(
            "/app/",
            HTTP_X_KC_TARGET="/accounts/dashboard/?section=ai",
            HTTP_X_KC_METHOD="GET",
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "AI &amp; Monitoring Tools")
        self.assertContains(response, "AI Sponsor Matching")
        self.assertEqual(
            response["X-KC-Page-Route"],
            "/accounts/dashboard/?section=ai",
        )

    def test_generic_endpoint_opens_admin_ai_meals_and_attendance_pages(self):
        user = get_user_model().objects.create_superuser(
            username="masked-pages-admin",
            email="masked-pages-admin@example.com",
            password="test-password",
        )
        self.client.force_login(user)
        targets = (
            "/meals/daily-log/",
            "/staff/attendance/",
            "/sponsorships/ai/sponsor-matching/",
            "/children/risk-scoring/",
            "/children/health-pattern-analysis/",
            "/children/education/progress-monitoring/",
            "/donations/forecast/",
        )

        for target in targets:
            with self.subTest(target=target):
                response = self.client.post(
                    "/app/",
                    HTTP_X_KC_TARGET=target,
                    HTTP_X_KC_METHOD="GET",
                )
                self.assertEqual(
                    response.status_code,
                    200,
                    f"Unexpected response for {target}: {response.status_code}",
                )

    def test_staff_attendance_renders_staff_without_linked_user(self):
        user = get_user_model().objects.create_superuser(
            username="masked-attendance-admin",
            email="masked-attendance-admin@example.com",
            password="test-password",
        )
        StaffMember.objects.create(
            staff_id="UNLINKED-STAFF",
            position="Assistant",
            department="Operations",
        )
        self.client.force_login(user)

        response = self.client.post(
            "/app/",
            HTTP_X_KC_TARGET="/staff/attendance/",
            HTTP_X_KC_METHOD="GET",
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "UNLINKED-STAFF")

    def test_generic_endpoint_rejects_external_targets(self):
        response = self.client.post(
            "/app/",
            HTTP_X_KC_TARGET="https://example.com/",
            HTTP_X_KC_METHOD="GET",
        )

        self.assertEqual(response.status_code, 400)

    def test_generic_endpoint_keeps_csrf_protection(self):
        client = Client(enforce_csrf_checks=True)
        client.get("/app/")
        csrf_token = client.cookies["csrftoken"].value

        rejected = client.post(
            "/app/",
            HTTP_X_KC_TARGET="/accounts/admin_login/",
            HTTP_X_KC_METHOD="POST",
        )
        accepted = client.post(
            "/app/",
            {
                "email": "missing@example.com",
                "password": "wrong-password",
                "role": "admin",
            },
            HTTP_X_KC_TARGET="/accounts/admin_login/",
            HTTP_X_KC_METHOD="POST",
            HTTP_X_CSRFTOKEN=csrf_token,
        )

        self.assertEqual(rejected.status_code, 403)
        self.assertEqual(accepted.status_code, 200)
