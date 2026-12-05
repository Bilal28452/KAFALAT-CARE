from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from children.models import (
    Attendance,
    Child,
    ChildRiskReview,
    Course,
    EducationRecord,
    EducationResult,
    HealthRecord,
)
from donations.models import Donation
from meals.models import ChildAllergy, MealRecord, MealSchedule
from payments.models import Payment, PaymentWebhookEvent
from sponsorships.models import (
    ChildNeedsContribution,
    Notification,
    Sponsorship,
    SponsorshipConversation,
    SponsorshipMessage,
)
from staff_management.models import (
    CareIncident,
    DailyCareLog,
    LeaveRequest,
    SalaryRecord,
    StaffAttendance,
    StaffCoverage,
    StaffMember,
)
from support.models import SupportMessage, SupportTicket


class ProjectDemoSeederTests(TestCase):
    @override_settings(DEBUG=True, SAFEPAY_ENV='sandbox')
    def test_seeds_complete_demo_records_and_is_idempotent(self):
        call_command(
            'seed_test_people',
            confirm_demo_data=True,
            stdout=StringIO(),
            stderr=StringIO(),
        )

        children = Child.objects.filter(child_id__startswith='DEMO-CH-')
        self.assertEqual(children.count(), 100)
        self.assertEqual(EducationRecord.objects.filter(child__in=children).count(), 100)
        self.assertGreaterEqual(EducationResult.objects.filter(child__in=children).count(), 1500)
        self.assertGreaterEqual(Attendance.objects.filter(child__in=children).count(), 50000)
        self.assertEqual(
            Attendance.objects.filter(child__in=children).values('child_id', 'date').distinct().count(),
            Attendance.objects.filter(child__in=children).count(),
        )
        self.assertEqual(HealthRecord.objects.filter(child__in=children).count(), 300)
        self.assertEqual(ChildAllergy.objects.filter(child__in=children).count(), 100)
        self.assertEqual(ChildRiskReview.objects.filter(child__in=children).count(), 100)
        self.assertTrue(all(child.full_name.startswith('DEMO - ') for child in children))
        self.assertTrue(all(child.portal_user_id is None for child in children))
        self.assertTrue(all(child.primary_doctor_id for child in children))
        self.assertTrue(all(child.date_of_birth and child.emergency_contact for child in children))
        self.assertTrue(all(child.monthly_support_need for child in children))

        self.assertEqual(Course.objects.filter(code__startswith='DEMO-COURSE-').count(), 5)
        self.assertGreaterEqual(StaffAttendance.objects.count(), 13000)
        self.assertEqual(StaffMember.objects.filter(staff_id__startswith='DEMO-FULL-ST-').count(), 30)
        self.assertGreaterEqual(LeaveRequest.objects.count(), 30)
        self.assertEqual(StaffCoverage.objects.count(), 30)
        self.assertEqual(SalaryRecord.objects.count(), 360)
        self.assertGreaterEqual(DailyCareLog.objects.count(), 1000)
        self.assertEqual(CareIncident.objects.count(), 25)

        self.assertEqual(MealSchedule.objects.count(), 28)
        self.assertGreaterEqual(MealRecord.objects.filter(child__in=children).count(), 1500)
        self.assertEqual(Sponsorship.objects.filter(sponsor_code__startswith='DEMO-SP-').count(), 50)
        self.assertEqual(ChildNeedsContribution.objects.count(), 50)
        self.assertEqual(SponsorshipConversation.objects.count(), 50)
        self.assertEqual(SponsorshipMessage.objects.count(), 100)
        self.assertEqual(Notification.objects.count(), 50)
        self.assertEqual(Donation.objects.filter(transaction_id__startswith='DEMO-DON-').count(), 100)
        self.assertEqual(Payment.objects.filter(tracker_token__startswith='DEMO-PAY-').count(), 200)
        self.assertEqual(Sponsorship.objects.filter(sponsor__isnull=False).count(), 50)
        self.assertEqual(Donation.objects.filter(donor__isnull=False).count(), 100)
        demo_accounts = get_user_model().objects.filter(
            username__startswith='demo_full_donor_',
        ) | get_user_model().objects.filter(username__startswith='demo_full_sponsor_')
        self.assertEqual(demo_accounts.count(), 150)
        self.assertTrue(all(not account.has_usable_password() for account in demo_accounts))
        self.assertEqual(PaymentWebhookEvent.objects.count(), 0)
        self.assertEqual(SupportTicket.objects.count(), 180)
        self.assertEqual(SupportMessage.objects.count(), 360)

        seeded_counts = {
            'children': children.count(),
            'attendance': Attendance.objects.filter(child__in=children).count(),
            'health': HealthRecord.objects.filter(child__in=children).count(),
            'results': EducationResult.objects.filter(child__in=children).count(),
            'payments': Payment.objects.filter(tracker_token__startswith='DEMO-PAY-').count(),
            'support': SupportTicket.objects.count(),
        }
        call_command(
            'seed_test_people',
            confirm_demo_data=True,
            stdout=StringIO(),
            stderr=StringIO(),
        )
        self.assertEqual(seeded_counts['children'], children.count())
        self.assertEqual(
            seeded_counts['attendance'],
            Attendance.objects.filter(child__in=children).count(),
        )
        self.assertEqual(
            seeded_counts['health'],
            HealthRecord.objects.filter(child__in=children).count(),
        )
        self.assertEqual(
            seeded_counts['results'],
            EducationResult.objects.filter(child__in=children).count(),
        )
        self.assertEqual(
            seeded_counts['payments'],
            Payment.objects.filter(tracker_token__startswith='DEMO-PAY-').count(),
        )
        self.assertEqual(seeded_counts['support'], SupportTicket.objects.count())

    @override_settings(DEBUG=False, SAFEPAY_ENV='sandbox')
    def test_refuses_to_seed_when_debug_is_disabled(self):
        with self.assertRaisesMessage(CommandError, 'DEBUG is False'):
            call_command('seed_test_people', confirm_demo_data=True)
        self.assertEqual(Child.objects.count(), 0)

    @override_settings(DEBUG=True, SAFEPAY_ENV='production')
    def test_refuses_to_seed_when_safepay_is_in_production_mode(self):
        with self.assertRaisesMessage(CommandError, 'SafePay is in production mode'):
            call_command('seed_test_people', confirm_demo_data=True)
        self.assertEqual(Child.objects.count(), 0)

    def test_requires_explicit_demo_confirmation(self):
        with self.assertRaisesMessage(CommandError, 'explicit confirmation'):
            call_command('seed_test_people')
        self.assertEqual(Child.objects.count(), 0)
