from collections import Counter
from datetime import date
from decimal import Decimal
from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.utils import timezone

from donations.models import Donation
from donations.management.commands.seed_demo_donations import (
    DEMO_PAYMENT_METHOD,
    _month_from_offset,
)


class SeedDemoDonationsCommandTests(TestCase):
    @override_settings(DEBUG=True, SAFEPAY_ENV='sandbox')
    def test_creates_idempotent_completed_demo_records_across_24_months(self):
        output = StringIO()
        call_command('seed_demo_donations', confirm_demo_data=True, stdout=output)

        donations = list(Donation.objects.order_by('transaction_id'))
        today = timezone.localdate()
        first_month = _month_from_offset(today.replace(day=1), -23)
        month_counts = Counter(
            (donation.donated_at.year, donation.donated_at.month)
            for donation in donations
        )
        high_value_count = sum(
            Decimal('200000') <= donation.amount <= Decimal('300000')
            for donation in donations
        )
        regular_value_count = sum(
            Decimal('30000') <= donation.amount <= Decimal('100000')
            for donation in donations
        )

        self.assertEqual(len(donations), 100)
        self.assertEqual({donation.status for donation in donations}, {'completed'})
        self.assertTrue(all(donation.donor_name.startswith('DEMO - ') for donation in donations))
        self.assertTrue(all(donation.payment_method == DEMO_PAYMENT_METHOD for donation in donations))
        self.assertTrue(all(donation.transaction_id.startswith('DEMO-DON-') for donation in donations))
        self.assertEqual(high_value_count, 15)
        self.assertEqual(regular_value_count, 85)
        self.assertEqual(len(month_counts), 24)
        self.assertTrue(all(4 <= count <= 5 for count in month_counts.values()))
        self.assertEqual(min(month_counts), (first_month.year, first_month.month))
        self.assertEqual(max(month_counts), (today.year, today.month))
        self.assertIn('No payments were made.', output.getvalue())

        call_command('seed_demo_donations', confirm_demo_data=True, stdout=StringIO())
        self.assertEqual(Donation.objects.count(), 100)

    @override_settings(DEBUG=True, SAFEPAY_ENV='production')
    def test_refuses_to_seed_when_safepay_is_in_production_mode(self):
        with self.assertRaisesMessage(CommandError, 'SafePay is in production mode'):
            call_command('seed_demo_donations', confirm_demo_data=True)
        self.assertEqual(Donation.objects.count(), 0)

    @override_settings(DEBUG=False, SAFEPAY_ENV='sandbox')
    def test_refuses_to_seed_when_debug_is_disabled(self):
        with self.assertRaisesMessage(CommandError, 'DEBUG is False'):
            call_command('seed_demo_donations', confirm_demo_data=True)
        self.assertEqual(Donation.objects.count(), 0)

    @override_settings(DEBUG=True, SAFEPAY_ENV='sandbox')
    def test_refuses_to_overwrite_a_donation_with_a_demo_transaction_id(self):
        original = Donation.objects.create(
            donor_name='Verified donor',
            amount=Decimal('50000.00'),
            transaction_id='DEMO-DON-0001',
            status='completed',
        )

        with self.assertRaisesMessage(CommandError, 'non-demo donation'):
            call_command('seed_demo_donations', confirm_demo_data=True)

        original.refresh_from_db()
        self.assertEqual(original.donor_name, 'Verified donor')
        self.assertEqual(Donation.objects.count(), 1)

    def test_requires_explicit_demo_confirmation(self):
        with self.assertRaisesMessage(CommandError, 'explicit confirmation'):
            call_command('seed_demo_donations')
        self.assertEqual(Donation.objects.count(), 0)
