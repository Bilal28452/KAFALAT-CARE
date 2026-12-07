from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .dashboard import stats
from .models import Donation


class DonationDashboardStatsTests(TestCase):
    def test_stats_sums_only_completed_donations_from_the_last_30_days(self):
        today = timezone.localdate()
        Donation.objects.create(
            donor_name='Recent donation',
            amount=Decimal('1200.00'),
            status='completed',
            donated_at=today - timedelta(days=29),
        )
        Donation.objects.create(
            donor_name='Older donation',
            amount=Decimal('3000.00'),
            status='completed',
            donated_at=today - timedelta(days=30),
        )
        Donation.objects.create(
            donor_name='Pending donation',
            amount=Decimal('5000.00'),
            status='pending',
            donated_at=today,
        )

        self.assertEqual(stats()['last_30_days_donations'], Decimal('1200.00'))


class DonationForecastViewTests(TestCase):
    def setUp(self):
        admin = get_user_model().objects.create_superuser(
            username='donation-forecast-admin',
            email='donation-forecast-admin@example.com',
            password='test-password',
        )
        self.client.force_login(admin)

    @staticmethod
    def forecast_result(mode='synthetic', **overrides):
        result = {
            'mode': mode,
            'error': False,
            'message': 'Forecast is ready.',
            'forecast_available': True,
            'confidence': 'medium',
            'history': [{'date': '2026-12-06', 'amount': 1200.0}],
            'forecast': [{'date': '2026-12-07', 'amount': 800.0}],
            'model_mae': 10.0,
            'baseline_mae': 20.0,
            'chart_data': {
                'labels': ['2026-12-06', '2026-12-07'],
                'actual': [1200.0, None],
                'forecast': [1200.0, 800.0],
            },
        }
        result.update(overrides)
        return result

    def test_demo_forecast_uses_ai_service_and_does_not_create_donations(self):
        forecast = self.forecast_result()
        with (
            patch('donations.views.get_forecast', return_value=forecast) as get_forecast,
            patch('donations.views.notify_admins_of_forecast', return_value=[]),
        ):
            response = self.client.get(reverse('donation_forecast'), {'source': 'demo'})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['selected_source'], 'demo')
        self.assertEqual(response.context['forecast_total'], 800.0)
        self.assertEqual(response.context['history_total'], 1200.0)
        self.assertContains(response, 'Demo forecast.')
        self.assertContains(response, 'Generated preview data')
        get_forecast.assert_called_once_with('demo')
        self.assertEqual(Donation.objects.count(), 0)

    def test_real_history_filters_group_completed_donations_by_date(self):
        today = timezone.localdate()
        Donation.objects.create(
            donor_name='First donor', amount=Decimal('1000.00'),
            status='completed', donated_at=today,
        )
        Donation.objects.create(
            donor_name='Second donor', amount=Decimal('500.00'),
            status='completed', donated_at=today,
        )
        Donation.objects.create(
            donor_name='Previous day donor', amount=Decimal('250.00'),
            status='completed', donated_at=today - timedelta(days=1),
        )
        Donation.objects.create(
            donor_name='Pending donor', amount=Decimal('9000.00'),
            status='pending', donated_at=today,
        )
        forecast = self.forecast_result(
            mode='real', forecast_available=False, forecast=[],
            message='More history is needed.',
            chart_data={'labels': ['2026-12-06'], 'actual': [1200.0], 'forecast': [None]},
        )
        with (
            patch('donations.views.get_forecast', return_value=forecast) as get_forecast,
            patch('donations.views.notify_admins_of_forecast', return_value=[]),
        ):
            response = self.client.get(reverse('donation_forecast'), {
                'source': 'real', 'year': str(today.year), 'month': str(today.month),
            })

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['selected_source'], 'real')
        self.assertEqual(response.context['donation_count'], 3)
        self.assertEqual(len(response.context['page_obj']), 2)
        self.assertEqual(
            sum(row['amount'] for row in response.context['page_obj']),
            1750.0,
        )
        self.assertContains(response, 'Real donation history.')
        get_forecast.assert_called_once_with('real')

    def test_invalid_source_falls_back_to_auto(self):
        forecast = self.forecast_result(
            mode='real', error=True, message='AI service unavailable.',
            forecast_available=False, history=[], forecast=[],
            chart_data={'labels': [], 'actual': [], 'forecast': []},
        )
        with (
            patch('donations.views.get_forecast', return_value=forecast) as get_forecast,
            patch('donations.views.notify_admins_of_forecast', return_value=[]),
        ):
            response = self.client.get(reverse('donation_forecast'), {'source': 'unknown'})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'AI service unavailable.')
        get_forecast.assert_called_once_with('auto')

    def test_non_admin_cannot_view_forecast(self):
        user = get_user_model().objects.create_user(
            username='forecast-non-admin', password='test-password',
        )
        self.client.force_login(user)

        response = self.client.get(reverse('donation_forecast'))

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse('index'))
