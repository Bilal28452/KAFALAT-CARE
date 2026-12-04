from django.contrib import admin
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import RequestFactory, TestCase
from django.urls import reverse

from .admin import AuditLogAdmin
from .dashboard import audit_section
from .models import AccountProfile, AuditLog


User = get_user_model()


class AuditLogImmutabilityTests(TestCase):
    def setUp(self):
        self.audit_log = AuditLog.objects.create(
            action='VIEW',
            module='Dashboard',
            details='Original audit details',
        )

    def test_audit_logs_cannot_be_updated_or_deleted(self):
        with self.assertRaises(ValidationError):
            self.audit_log.details = 'Changed details'
            self.audit_log.save()

        with self.assertRaises(ValidationError):
            AuditLog.objects.filter(pk=self.audit_log.pk).update(
                details='Changed details',
            )

        with self.assertRaises(ValidationError):
            AuditLog.objects.filter(pk=self.audit_log.pk).delete()

        with self.assertRaises(ValidationError):
            self.audit_log.delete()

        self.audit_log.refresh_from_db()
        self.assertEqual(self.audit_log.details, 'Original audit details')

    def test_django_admin_is_read_only_for_audit_logs(self):
        admin_user = User.objects.create_superuser(
            username='audit-admin',
            email='audit-admin@example.com',
            password='test-password',
        )
        request = RequestFactory().get('/admin/accounts/auditlog/')
        request.user = admin_user
        model_admin = AuditLogAdmin(AuditLog, admin.site)

        self.assertTrue(model_admin.has_view_permission(request))
        self.assertFalse(model_admin.has_add_permission(request))
        self.assertFalse(model_admin.has_change_permission(request))
        self.assertFalse(model_admin.has_delete_permission(request))


class AuditLogPageTests(TestCase):
    def setUp(self):
        self.admin_user = User.objects.create_superuser(
            username='audit-page-admin',
            email='audit-page-admin@example.com',
            password='test-password',
        )
        AccountProfile.objects.create(
            user=self.admin_user,
            role=AccountProfile.ROLE_ADMIN,
        )
        self.audit_log = AuditLog.objects.create(
            user=self.admin_user,
            user_role='Admin',
            action='VIEW',
            module='Children',
            record_id='CH-100',
            ip_address='192.0.2.10',
            user_agent='Audit page test browser',
            status=AuditLog.STATUS_SUCCESS,
            details='Reviewed a child record.',
        )

    def test_dashboard_links_to_app_owned_read_only_audit_details(self):
        section = audit_section()
        row = next(
            row for row in section['rows']
            if row['view_url'] == reverse(
                'audit_log_detail',
                args=[self.audit_log.pk],
            )
        )
        self.assertNotIn('edit_url', row)
        self.assertNotIn('delete_url', row)
        self.assertTrue(section['hide_edit'])
        self.assertTrue(section['hide_delete'])

        self.client.force_login(self.admin_user)
        response = self.client.get(
            reverse('audit_log_detail', args=[self.audit_log.pk]),
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Audit Log Details')
        self.assertContains(response, 'Reviewed a child record.')
        self.assertContains(response, 'Back to Audit Logs')
        self.assertNotContains(
            response,
            reverse('admin:accounts_auditlog_change', args=[self.audit_log.pk]),
        )

    def test_non_admin_cannot_view_audit_details(self):
        user = User.objects.create_user(
            username='audit-staff',
            password='test-password',
        )
        AccountProfile.objects.create(user=user, role=AccountProfile.ROLE_STAFF)
        self.client.force_login(user)

        response = self.client.get(
            reverse('audit_log_detail', args=[self.audit_log.pk]),
        )

        self.assertEqual(response.status_code, 403)
