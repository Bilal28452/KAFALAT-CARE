from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from children.models import Child


class MealReportRiskIndicatorTests(TestCase):
    def test_meal_report_describes_its_rule_based_indicator(self):
        admin = get_user_model().objects.create_superuser(
            username='meal-report-admin',
            email='meal-report-admin@example.com',
            password='test-password',
        )
        child = Child.objects.create(child_id='MEAL001', full_name='Meal Report Test Child')
        self.client.force_login(admin)

        response = self.client.get(reverse('meal_reports'), {'child': child.pk})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Rule-Based Meal Risk Indicator')
        self.assertContains(response, 'not an AI prediction or a medical diagnosis')

    def test_non_admin_is_redirected_from_meal_reports(self):
        user = get_user_model().objects.create_user(
            username='meal-report-user',
            password='test-password',
        )
        self.client.force_login(user)

        response = self.client.get(reverse('meal_reports'))

        self.assertRedirects(response, reverse('index'))

    def test_meal_report_opens_through_masked_navigation(self):
        admin = get_user_model().objects.create_superuser(
            username='masked-meal-report-admin',
            email='masked-meal-report-admin@example.com',
            password='test-password',
        )
        child = Child.objects.create(child_id='MEAL002', full_name='Masked Report Child')
        self.client.force_login(admin)

        response = self.client.post(
            reverse('masked_app'),
            data={},
            HTTP_X_KC_TARGET=f"{reverse('meal_reports')}?child={child.pk}",
            HTTP_X_KC_METHOD='GET',
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '30-Day Meal Statistics')
        self.assertContains(response, child.full_name)
