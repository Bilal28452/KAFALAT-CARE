from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import NoReverseMatch, reverse
from django.utils import timezone

from .dashboard import stats
from .models import Donation


class DonationDashboardStatsTests(TestCase):
    def test_stats_sums_completed_donations_in_the_last_30_days(self):
        today = timezone.localdate()
        start_date = today - timedelta(days=29)
        Donation.objects.create(
            donor_name='Recent donation',
            amount=Decimal('1200.00'),
            status='completed',
            donated_at=start_date,
        )
        Donation.objects.create(
            donor_name='Older donation',
            amount=Decimal('3000.00'),
            status='completed',
            donated_at=start_date - timedelta(days=1),
        )
        Donation.objects.create(
            donor_name='Pending donation',
            amount=Decimal('5000.00'),
            status='pending',
            donated_at=today,
        )

        self.assertEqual(stats()['last_30_days_donations'], Decimal('1200.00'))


class DonationForecastRemovalTests(TestCase):
    def test_forecast_url_is_no_longer_registered(self):
        with self.assertRaises(NoReverseMatch):
            reverse('donation_forecast')
