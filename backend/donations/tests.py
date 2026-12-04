from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .dashboard import stats
from .forecasting import (
    MIN_HISTORY_MONTHS,
    _shift_month,
    calculate_forecast,
    make_forecast,
)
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


class DonationForecastTests(TestCase):
    def setUp(self):
        admin = get_user_model().objects.create_superuser(
            username='donation-forecast-admin',
            email='donation-forecast-admin@example.com',
            password='test-password',
        )
        self.client.force_login(admin)

    def test_demo_forecast_is_repeatable_and_does_not_create_donations(self):
        first = make_forecast('demo')
        second = make_forecast('demo')

        self.assertTrue(first['can_forecast'])
        self.assertEqual(first['history_months'], 25)
        self.assertEqual(first['forecast_amount'], second['forecast_amount'])
        self.assertEqual(first['history'][-1]['source_month'], date(2025, 6, 1))
        self.assertEqual(
            first['history'][-1]['month'],
            _shift_month(timezone.localdate().replace(day=1), -1),
        )
        self.assertTrue(first['drop_warning'])
        self.assertEqual(Donation.objects.count(), 0)

        response = self.client.get(reverse('donation_forecast'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Demo forecast — synthetic Kaggle data.')
        self.assertContains(response, 'currency is unspecified')
        self.assertContains(response, 'Possible donation drop ahead')
        self.assertContains(response, 'dataset units')
        self.assertContains(response, 'Forecast (estimate)')
        self.assertContains(response, 'id="donation-history-panel" hidden')
        self.assertContains(response, 'data-monthly-history')
        self.assertContains(response, 'data-yearly-history')

    def test_time_series_forecast_exposes_trend_and_estimated_range(self):
        today = timezone.localdate()
        current_month = today.replace(day=1)
        history = [
            {
                'month': _shift_month(current_month, index - 24),
                'amount': Decimal('100000.00') + Decimal('2500.00') * index,
            }
            for index in range(24)
        ]

        result = calculate_forecast(history)

        self.assertTrue(result['can_forecast'])
        self.assertEqual(result['trend'], 'increasing')
        self.assertGreater(result['forecast_amount'], history[-1]['amount'])
        self.assertLessEqual(result['lower_bound'], result['forecast_amount'])
        self.assertGreaterEqual(result['upper_bound'], result['forecast_amount'])
        self.assertEqual(result['confidence'], 'Higher')

    def test_time_series_forecast_flags_a_significant_projected_drop(self):
        current_month = timezone.localdate().replace(day=1)
        history = [
            {
                'month': _shift_month(current_month, index - 12),
                'amount': Decimal('100000.00') - Decimal('5000.00') * index,
            }
            for index in range(12)
        ]

        result = calculate_forecast(history)

        self.assertTrue(result['can_forecast'])
        self.assertEqual(result['trend'], 'decreasing')
        self.assertTrue(result['drop_warning'])
        self.assertLessEqual(result['change_from_recent_percent'], -10)

    def test_actual_forecast_uses_only_completed_donations(self):
        today = timezone.localdate()
        current_month = today.replace(day=1)
        expected_total = Decimal('0.00')
        for index in range(MIN_HISTORY_MONTHS):
            month = _shift_month(current_month, index - MIN_HISTORY_MONTHS)
            amount = Decimal('10000.00') + Decimal(index * 100)
            Donation.objects.create(
                donor_name=f'Completed donor {index}',
                amount=amount,
                status='completed',
                donated_at=month.replace(day=15),
            )
            expected_total += amount
        Donation.objects.create(
            donor_name='Pending donor',
            amount=Decimal('900000.00'),
            status='pending',
            donated_at=_shift_month(current_month, -1).replace(day=16),
        )
        Donation.objects.create(
            donor_name='Failed donor',
            amount=Decimal('800000.00'),
            status='failed',
            donated_at=_shift_month(current_month, -2).replace(day=16),
        )
        Donation.objects.create(
            donor_name='Incomplete current month donation',
            amount=Decimal('700000.00'),
            status='completed',
            donated_at=current_month,
        )

        response = self.client.get(reverse('donation_forecast'), {'source': 'actual'})

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['can_forecast'])
        self.assertEqual(
            sum(item['amount'] for item in response.context['history']),
            expected_total,
        )
        self.assertContains(response, 'Actual mode uses completed donation records only.')
        self.assertContains(response, 'PKR 10,000')
        self.assertEqual(
            sum(item['amount'] for item in response.context['yearly_history']),
            expected_total,
        )
        self.assertNotContains(response, 'Demo forecast — synthetic Kaggle data.')

    def test_actual_forecast_reports_insufficient_history_without_substituting_demo(self):
        current_month = timezone.localdate().replace(day=1)
        Donation.objects.create(
            donor_name='Single completed donation',
            amount=Decimal('1000.00'),
            status='completed',
            donated_at=_shift_month(current_month, -1),
        )

        response = self.client.get(reverse('donation_forecast'), {'source': 'actual'})

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context['can_forecast'])
        self.assertContains(response, 'Not enough actual donation history yet')
        self.assertNotContains(response, 'Demo forecast — synthetic Kaggle data.')
        self.assertEqual(response.context['confidence'], 'Insufficient data')

    def test_non_admin_cannot_view_forecast(self):
        user = get_user_model().objects.create_user(
            username='forecast-non-admin',
            password='test-password',
        )
        self.client.force_login(user)

        response = self.client.get(reverse('donation_forecast'))

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse('index'))

    def test_invalid_forecast_source_is_rejected(self):
        response = self.client.get(reverse('donation_forecast'), {'source': 'unknown'})

        self.assertEqual(response.status_code, 400)
