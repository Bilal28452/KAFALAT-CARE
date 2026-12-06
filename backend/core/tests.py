from datetime import date

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.template.loader import render_to_string
from django.test import TransactionTestCase

from accounts.models import AuditLog
from children.models import Attendance, Child, EducationResult
from core.models import KCIdentifier
from core.templatetags.record_identifiers import kc_id, row_serial
from donations.models import Donation


class KCIdentifierTests(TransactionTestCase):
    reset_sequences = True

    def test_list_identifiers_include_page_offset_and_user_account_ids(self):
        user = get_user_model().objects.create_user(
            username='kc-list-user',
            password='test-password',
        )
        child = Child.objects.create(
            child_id='KC-LIST-CHILD',
            full_name='List Test Child',
        )
        page = Paginator(range(45), 20).page(2)

        self.assertEqual(row_serial({'page_obj': page}, 2), 22)
        self.assertEqual(row_serial({}, 2, page), 22)
        self.assertEqual(row_serial({}, 2), 2)
        self.assertEqual(kc_id(user), 'KC_01')
        self.assertEqual(kc_id(child), 'KC_02')
        self.assertEqual(kc_id(object()), '')

    def test_dashboard_table_renders_serial_and_record_identifier_columns(self):
        rendered = render_to_string('accounts/dashboard/_section_table.html', {
            'section': {
                'id': 'test-records',
                'title': 'Test records',
                'icon': 'bi bi-list',
                'headings': ['Name'],
                'rows': [{'kc_id': 'KC_42', 'cells': ['Test record']}],
            },
        })

        self.assertIn('<th>Sr. No.</th>', rendered)
        self.assertIn('<th>KC ID</th>', rendered)
        self.assertIn('KC_42', rendered)
        self.assertIn('Test record', rendered)

    def test_new_business_and_login_records_share_an_immutable_sequence(self):
        user = get_user_model().objects.create_user(
            username='kc-sequence-user',
            password='test-password',
        )
        child = Child.objects.create(
            child_id='KC-TEST-CHILD',
            full_name='KC Test Child',
        )
        donation = Donation.objects.create(donor_name='KC Test Donor')

        self.assertEqual(user.kc_identifier_record.kc_id, 'KC_01')
        self.assertEqual(child.kc_id, 'KC_02')
        self.assertEqual(donation.kc_id, 'KC_03')
        self.assertEqual(KCIdentifier.objects.count(), 3)

        child.kc_identifier_id = user.kc_identifier_record.kc_identifier_id
        with self.assertRaisesMessage(ValidationError, 'A record KC ID cannot be changed.'):
            child.save()

    def test_existing_record_without_kc_id_remains_unassigned_when_updated(self):
        child = Child.objects.create(
            child_id='KC-LEGACY-CHILD',
            full_name='Legacy Child',
        )
        Child._base_manager.filter(pk=child.pk).update(kc_identifier=None)
        child.refresh_from_db()
        identifier_count = KCIdentifier.objects.count()

        child.full_name = 'Updated Legacy Child'
        child.save()

        self.assertEqual(child.kc_id, '')
        self.assertEqual(KCIdentifier.objects.count(), identifier_count)

    def test_new_records_cannot_supply_or_update_a_kc_id(self):
        identifier = KCIdentifier.objects.create()
        child = Child(
            child_id='KC-MANUAL-CHILD',
            full_name='Manual ID Child',
            kc_identifier_id=identifier.pk,
        )

        with self.assertRaisesMessage(ValidationError, 'KC IDs are generated automatically.'):
            child.save()

        generated_child = Child.objects.create(
            child_id='KC-UPDATE-CHILD',
            full_name='Update ID Child',
        )
        with self.assertRaisesMessage(ValidationError, 'A record KC ID cannot be changed.'):
            Child.objects.filter(pk=generated_child.pk).update(kc_identifier_id=identifier.pk)

    def test_bulk_created_records_receive_global_ids(self):
        child = Child.objects.create(
            child_id='KC-BULK-CHILD',
            full_name='Bulk Test Child',
        )
        records = Attendance.objects.bulk_create([
            Attendance(child=child, date=date(2026, 12, 1), status='present'),
            Attendance(child=child, date=date(2026, 12, 2), status='absent'),
        ])

        self.assertEqual([record.kc_id for record in records], ['KC_02', 'KC_03'])

    def test_existing_model_save_overrides_and_immutable_bulk_create_receive_ids(self):
        child = Child.objects.create(
            child_id='KC-SAVE-CHILD',
            full_name='Save Override Child',
        )
        result = EducationResult.objects.create(child=child, score=72)
        audit_logs = AuditLog.objects.bulk_create([
            AuditLog(action='VIEW', module='Test'),
            AuditLog(action='CREATE', module='Test'),
        ])

        self.assertEqual(child.kc_id, 'KC_01')
        self.assertEqual(result.kc_id, 'KC_02')
        self.assertEqual([record.kc_id for record in audit_logs], ['KC_03', 'KC_04'])
