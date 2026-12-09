import re

from django.contrib.auth import get_user_model
from django.contrib.auth import SESSION_KEY
from django.conf import settings
from django.core.cache import cache
from django.core import mail
from django.template.loader import get_template
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from children.models import Child

from .models import AccountProfile


class SponsorDashboardTemplateTests(SimpleTestCase):
    def test_dashboard_template_renders(self):
        rendered = get_template('accounts/sponsor_dashboard.html').render({})

        self.assertIn('Sponsor Workspace', rendered)


class UnifiedLogoutTests(TestCase):
    def test_role_specific_logout_routes_return_to_public_home(self):
        user_model = get_user_model()
        logout_routes = (
            ('admin', AccountProfile.ROLE_ADMIN, 'logout'),
            ('staff', AccountProfile.ROLE_STAFF, 'logout'),
            ('donor', AccountProfile.ROLE_DONOR, 'donor_logout'),
            ('sponsor', AccountProfile.ROLE_SPONSOR, 'sponsor_logout'),
        )

        for username, role, route_name in logout_routes:
            user = user_model.objects.create_user(
                username=username,
                password='test-password',
            )
            AccountProfile.objects.create(user=user, role=role)
            self.client.force_login(user)

            response = self.client.get(reverse(route_name))

            self.assertRedirects(response, reverse('home'))
            self.assertNotIn(SESSION_KEY, self.client.session)

        home_page = self.client.get(reverse('home'))
        self.assertEqual(home_page.status_code, 200)


class AccountNavigationTests(TestCase):
    def test_donor_portal_link_uses_the_shared_login(self):
        response = self.client.get(reverse('index'))

        self.assertContains(response, f'href="{reverse("admin_login")}?role=donor"')

    def test_mobile_menu_button_opens_student_portal_navigation(self):
        response = self.client.get(reverse('index'))

        self.assertContains(response, 'aria-controls="mobileMenu"')
        self.assertContains(response, 'class="mobile-student-link"')
        self.assertContains(response, f'href="{reverse("child_portal_login")}" class="mobile-student-link"')

    def test_ai_tools_section_only_links_to_available_features(self):
        admin = get_user_model().objects.create_superuser(
            username='ai-tools-admin',
            email='ai-tools-admin@example.com',
            password='test-password',
        )
        self.client.force_login(admin)

        response = self.client.get(reverse('dashboard'), {'section': 'ai'})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'AI &amp; Monitoring Tools')
        self.assertContains(response, reverse('sponsor_matching_dashboard'))
        self.assertContains(response, '?section=health')
        self.assertContains(response, reverse('education_progress_monitoring'))
        self.assertContains(response, reverse('donation_forecast'))
        self.assertNotContains(response, 'Smart Document Search')
        self.assertNotContains(response, 'Automated Report Generator')
        self.assertNotContains(response, 'Sentiment Analysis')

    def test_password_reset_page_opens_with_code_request_form(self):
        response = self.client.get(reverse('password_reset'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="email"')
        self.assertContains(response, 'Send verification code')


class AuthenticationRateLimitTests(TestCase):
    def setUp(self):
        cache.clear()

    def post_login(self, email):
        return self.client.post(reverse('admin_login'), {
            'email': email,
            'role': AccountProfile.ROLE_ADMIN,
            'password': 'wrong-password',
        })

    @override_settings(ACCOUNT_RATE_LIMITS={
        'login': '2/m/ip',
        'login_failed': '10/15m/key',
        'signup': '2/h/ip',
    })
    def test_login_attempts_are_limited_across_admin_and_account_portals(self):
        admin_response = self.client.post('/admin/login/', {
            'username': 'missing-admin',
            'password': 'wrong-password',
        })
        self.assertEqual(admin_response.status_code, 200)

        first_account_attempt = self.post_login('missing@example.com')
        self.assertEqual(first_account_attempt.status_code, 200)

        limited_response = self.post_login('another@example.com')
        self.assertEqual(limited_response.status_code, 429)

    @override_settings(ACCOUNT_RATE_LIMITS={
        'login': '100/m/ip',
        'login_failed': '2/15m/key',
        'signup': '2/h/ip',
    })
    def test_failed_logins_are_limited_per_email(self):
        self.assertEqual(self.post_login('target@example.com').status_code, 200)
        self.assertEqual(self.post_login('target@example.com').status_code, 200)
        self.assertEqual(self.post_login('target@example.com').status_code, 429)
        self.assertEqual(self.post_login('other@example.com').status_code, 200)

    @override_settings(ACCOUNT_RATE_LIMITS={
        'login': '100/m/ip',
        'login_failed': '10/15m/key',
        'signup': '2/h/ip',
    })
    def test_signup_attempts_are_limited_across_signup_portals(self):
        self.client.get(reverse('admin_signup'))
        self.assertEqual(self.client.post(reverse('admin_signup'), {}).status_code, 200)
        self.assertEqual(self.client.post(reverse('donor_signup'), {}).status_code, 200)
        self.assertEqual(self.client.post(reverse('sponsor_signup'), {}).status_code, 429)

    @override_settings(ACCOUNT_RATE_LIMITS={
        'login': '1/m/ip',
        'login_failed': '10/15m/key',
        'signup': '1/h/ip',
    })
    def test_allauth_login_and_signup_routes_use_configured_limits(self):
        login_url = reverse('account_login')
        self.assertEqual(self.client.post(login_url, {}).status_code, 200)
        self.assertEqual(self.client.post(login_url, {}).status_code, 429)

        cache.clear()
        signup_url = reverse('account_signup')
        self.assertEqual(self.client.post(signup_url, {}).status_code, 200)
        self.assertEqual(self.client.post(signup_url, {}).status_code, 429)


class SharedAccountProfileTests(TestCase):
    def test_every_account_role_has_shared_profile_and_password_pages(self):
        user_model = get_user_model()
        for role, _ in AccountProfile.ROLE_CHOICES:
            user = user_model.objects.create_user(
                username=f'profile-{role}',
                email=f'profile-{role}@example.com',
                password='test-password',
                first_name='Profile',
                last_name=role.title(),
            )
            AccountProfile.objects.create(user=user, role=role)
            if role == AccountProfile.ROLE_STAFF:
                from staff_management.models import StaffMember

                StaffMember.objects.create(
                    user=user,
                    staff_id='PROFILE-STAFF',
                    position='Teacher',
                    department='Education',
                )

            self.client.force_login(user)
            profile_response = self.client.get(reverse('user_profile'))
            self.assertEqual(profile_response.status_code, 200, role)
            self.assertContains(profile_response, 'My Profile')
            self.assertContains(
                profile_response,
                f'href="{reverse("user_profile")}"',
            )
            self.assertContains(
                profile_response,
                f'href="{reverse("user_change_password")}"',
            )
            self.assertContains(profile_response, 'Logout')
            if role == AccountProfile.ROLE_STAFF:
                self.assertContains(profile_response, 'Show Employee Card')
                self.assertContains(
                    profile_response,
                    f'href="{reverse("staff_my_card")}"',
                )

            password_response = self.client.get(reverse('user_change_password'))
            self.assertEqual(password_response.status_code, 200, role)
            self.assertContains(password_response, 'Change Password')

    def test_profile_saves_contact_fields_and_rejects_duplicate_email(self):
        user_model = get_user_model()
        user = user_model.objects.create_user(
            username='profile-owner',
            email='profile-owner@example.com',
            password='test-password',
        )
        AccountProfile.objects.create(user=user, role=AccountProfile.ROLE_STAFF)
        other_user = user_model.objects.create_user(
            username='profile-other',
            email='profile-other@example.com',
            password='test-password',
        )
        AccountProfile.objects.create(user=other_user, role=AccountProfile.ROLE_DONOR)
        self.client.force_login(user)

        invalid_response = self.client.post(reverse('user_profile'), {
            'first_name': 'Updated',
            'last_name': 'Name',
            'email': other_user.email,
            'phone': '03001234567',
            'cnic': '12345-1234567-1',
        })

        self.assertEqual(invalid_response.status_code, 200)
        self.assertContains(invalid_response, 'An account with this email already exists.')
        user.refresh_from_db()
        self.assertEqual(user.email, 'profile-owner@example.com')

        valid_response = self.client.post(reverse('user_profile'), {
            'first_name': 'Updated',
            'last_name': 'Name',
            'email': 'updated-profile@example.com',
            'phone': '03001234567',
            'cnic': '12345-1234567-1',
        })

        self.assertRedirects(valid_response, reverse('user_profile'))
        user.refresh_from_db()
        user.account_profile.refresh_from_db()
        self.assertEqual(user.first_name, 'Updated')
        self.assertEqual(user.last_name, 'Name')
        self.assertEqual(user.email, 'updated-profile@example.com')
        self.assertEqual(user.account_profile.phone, '03001234567')
        self.assertEqual(user.account_profile.cnic, '12345-1234567-1')


class ChildPortalTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='child-portal-user',
            email='child-portal@example.com',
            password='test-password',
        )
        AccountProfile.objects.create(user=self.user, role=AccountProfile.ROLE_CHILD)
        Child.objects.create(
            child_id='CHILD-PORTAL-1',
            full_name='Portal Student',
            portal_user=self.user,
        )
        self.client.force_login(self.user)

    def test_child_portal_does_not_offer_messages(self):
        response = self.client.get(
            reverse('child_portal_dashboard'),
            {'section': 'messages'},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['active_section'], 'overview')
        self.assertNotContains(response, 'Messages')
        self.assertNotIn(
            'messages',
            [item['id'] for item in response.context['nav_items']],
        )

        notifications = self.client.get(reverse('notification_list'))
        self.assertContains(notifications, 'Child Portal')
        self.assertNotContains(notifications, 'Messages')

    def test_child_cannot_send_sponsorship_messages(self):
        response = self.client.post(
            reverse('sponsor_message_send', args=[1]),
            {'body': 'Please reply to me.'},
        )

        self.assertEqual(response.status_code, 403)

    def test_linked_child_can_sign_in_and_open_the_portal(self):
        self.client.logout()

        response = self.client.post(reverse('child_portal_login'), {
            'email': self.user.email,
            'password': 'test-password',
        })

        self.assertRedirects(response, reverse('child_portal_dashboard'))
        self.assertEqual(
            self.client.get(reverse('child_portal_dashboard')).status_code,
            200,
        )

    def test_unlinked_child_account_gets_actionable_login_error(self):
        unlinked_user = get_user_model().objects.create_user(
            username='unlinked-child',
            email='unlinked-child@example.com',
            password='test-password',
        )
        AccountProfile.objects.create(
            user=unlinked_user,
            role=AccountProfile.ROLE_CHILD,
        )
        self.client.logout()

        response = self.client.post(reverse('child_portal_login'), {
            'email': unlinked_user.email,
            'password': 'test-password',
        })

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'has not been linked to a child record')


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class PasswordResetFlowTests(TestCase):
    def _request_code(self, user):
        response = self.client.post(reverse('password_reset'), {'email': user.email})

        self.assertRedirects(response, reverse('password_reset_verify'))
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [user.email])
        code_match = re.search(r'(?<!\d)(\d{6})(?!\d)', mail.outbox[0].body)
        self.assertIsNotNone(code_match)
        return code_match.group(1)

    def test_email_code_resets_the_password_without_a_link(self):
        user = get_user_model().objects.create_user(
            username='password-reset-user',
            email='password-reset@example.com',
            password='Old-password-123!',
        )

        code = self._request_code(user)
        self.assertIn('password reset code', mail.outbox[0].subject.lower())
        self.assertNotRegex(mail.outbox[0].body, r'https?://')
        response = self.client.get(reverse('password_reset_verify'))
        self.assertContains(response, 'name="verification_code"')
        response = self.client.post(reverse('password_reset_verify'), {
            'verification_code': code,
            'new_password1': 'New-strong-password-2026!',
            'new_password2': 'New-strong-password-2026!',
        }, follow=True)

        self.assertRedirects(response, reverse('login'))
        self.assertContains(response, 'Password updated. Sign in with your new password.')
        user.refresh_from_db()
        self.assertTrue(user.check_password('New-strong-password-2026!'))
        self.assertNotIn('password_reset_code_challenge', self.client.session)

    def test_every_account_role_can_request_a_reset_email(self):
        for index, (role, _) in enumerate(AccountProfile.ROLE_CHOICES):
            user = get_user_model().objects.create_user(
                username=f'reset-{role}',
                email=f'reset-{role}@example.com',
                password='Old-password-123!',
            )
            AccountProfile.objects.create(user=user, role=role)
            if role == AccountProfile.ROLE_CHILD:
                Child.objects.create(
                    child_id=f'RESET-{index}',
                    full_name=f'Reset User {index}',
                    portal_user=user,
                )

            response = self.client.post(reverse('password_reset'), {'email': user.email})
            self.assertRedirects(response, reverse('password_reset_verify'))
            self.assertEqual(mail.outbox[-1].to, [user.email])
            self.assertRegex(mail.outbox[-1].body, r'(?<!\d)\d{6}(?!\d)')
            self.assertNotRegex(mail.outbox[-1].body, r'https?://')

    def test_staff_without_a_usable_password_can_reset_with_their_email(self):
        user = get_user_model().objects.create_user(
            username='staff-without-password',
            email='staff-reset@example.com',
            password=None,
        )
        AccountProfile.objects.create(user=user, role=AccountProfile.ROLE_STAFF)
        self.assertFalse(user.has_usable_password())

        code = self._request_code(user)
        response = self.client.post(reverse('password_reset_verify'), {
            'verification_code': code,
            'new_password1': 'New-staff-password-2026!',
            'new_password2': 'New-staff-password-2026!',
        }, follow=True)

        self.assertRedirects(response, reverse('login'))
        user.refresh_from_db()
        self.assertTrue(user.check_password('New-staff-password-2026!'))

    def test_unknown_email_gets_generic_verification_screen_without_email(self):
        response = self.client.post(
            reverse('password_reset'),
            {'email': 'unknown@example.com'},
        )

        self.assertRedirects(response, reverse('password_reset_verify'))
        self.assertEqual(len(mail.outbox), 0)
        response = self.client.get(reverse('password_reset_verify'))
        self.assertContains(response, 'If an active account')
        self.assertContains(response, 'name="verification_code"')

    def test_expired_code_cannot_reset_password(self):
        user = get_user_model().objects.create_user(
            username='expired-reset-user',
            email='expired-reset@example.com',
            password='Old-password-123!',
        )
        code = self._request_code(user)
        session = self.client.session
        challenge = session['password_reset_code_challenge']
        challenge['expires_at'] = 1
        session['password_reset_code_challenge'] = challenge
        session.save()

        response = self.client.post(reverse('password_reset_verify'), {
            'verification_code': code,
            'new_password1': 'New-strong-password-2026!',
            'new_password2': 'New-strong-password-2026!',
        })

        self.assertRedirects(response, reverse('password_reset'))
        user.refresh_from_db()
        self.assertTrue(user.check_password('Old-password-123!'))

    def test_five_incorrect_codes_invalidate_the_challenge(self):
        user = get_user_model().objects.create_user(
            username='attempt-limit-user',
            email='attempt-limit@example.com',
            password='Old-password-123!',
        )
        correct_code = self._request_code(user)
        wrong_code = f'{(int(correct_code) + 1) % 1_000_000:06d}'

        for _ in range(5):
            response = self.client.post(reverse('password_reset_verify'), {
                'verification_code': wrong_code,
                'new_password1': 'New-strong-password-2026!',
                'new_password2': 'New-strong-password-2026!',
            })

        self.assertRedirects(response, reverse('password_reset'))
        self.assertNotIn('password_reset_code_challenge', self.client.session)
        user.refresh_from_db()
        self.assertTrue(user.check_password('Old-password-123!'))

    def test_duplicate_email_does_not_choose_an_arbitrary_account(self):
        user = get_user_model().objects.create_user(
            username='duplicate-email-one',
            email='duplicate-reset@example.com',
            password='Old-password-123!',
        )
        get_user_model().objects.create_user(
            username='duplicate-email-two',
            email=user.email,
            password='Old-password-123!',
        )

        response = self.client.post(reverse('password_reset'), {'email': user.email})

        self.assertRedirects(response, reverse('password_reset_verify'))
        self.assertEqual(len(mail.outbox), 0)
        response = self.client.get(reverse('password_reset_verify'))
        self.assertContains(response, 'If an active account')


class RememberMeTests(TestCase):
    login_routes = (
        (AccountProfile.ROLE_ADMIN, 'login'),
        (AccountProfile.ROLE_SPONSOR, 'sponsor_login'),
        (AccountProfile.ROLE_DONOR, 'admin_login'),
    )

    def _login_url(self, role, route_name):
        url = reverse(route_name)
        if role == AccountProfile.ROLE_DONOR:
            return f'{url}?role=donor'
        return url

    def _create_user(self, role, index):
        user = get_user_model().objects.create_user(
            username=f'remember-{role}-{index}',
            email=f'remember-{role}-{index}@example.com',
            password='Strong-test-password-2026!',
        )
        AccountProfile.objects.create(user=user, role=role)
        return user

    def test_checked_remember_me_keeps_session_persistent(self):
        for index, (role, route_name) in enumerate(self.login_routes):
            user = self._create_user(role, index)
            response = self.client.post(self._login_url(role, route_name), {
                'email': user.email,
                'password': 'Strong-test-password-2026!',
                'role': role,
                'remember': 'on',
            })

            self.assertEqual(response.status_code, 302)
            self.assertFalse(self.client.session.get_expire_at_browser_close())
            self.assertGreaterEqual(
                self.client.session.get_expiry_age(),
                settings.SESSION_COOKIE_AGE - 5,
            )
            self.client.logout()

    def test_unchecked_remember_me_expires_at_browser_close(self):
        for index, (role, route_name) in enumerate(self.login_routes):
            user = self._create_user(role, index)
            response = self.client.post(self._login_url(role, route_name), {
                'email': user.email,
                'password': 'Strong-test-password-2026!',
                'role': role,
            })

            self.assertEqual(response.status_code, 302)
            self.assertTrue(self.client.session.get_expire_at_browser_close())
            self.client.logout()

    def test_legacy_donor_login_url_redirects_to_shared_role_login(self):
        response = self.client.get(reverse('donor_login_legacy'))

        self.assertRedirects(
            response,
            f"{reverse('admin_login')}?role=donor",
            fetch_redirect_response=False,
        )

    def test_shared_login_page_uses_donor_role_from_query_string(self):
        response = self.client.get(reverse('admin_login'), {'role': 'donor'})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['selected_role'], AccountProfile.ROLE_DONOR)
