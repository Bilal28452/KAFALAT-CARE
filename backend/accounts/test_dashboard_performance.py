from datetime import date
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.template.loader import render_to_string
from django.test import RequestFactory, TestCase
from django.urls import reverse

from accounts.context_processors import dashboard_nav
from children import dashboard as children_dashboard
from children.models import Child, HealthRecord


class DashboardPerformanceTests(TestCase):
    def test_children_dashboard_section_paginates_after_50_rows(self):
        Child.objects.bulk_create([
            Child(child_id=f'DASH-{index:03}', full_name=f'Dashboard Child {index:03}')
            for index in range(51)
        ])
        request = RequestFactory().get('/?section=children')
        request.user = AnonymousUser()

        section = children_dashboard.children_section(request)
        rendered = render_to_string(
            'accounts/dashboard/_section_table.html',
            {'section': section},
        )

        self.assertEqual(len(section['rows']), 50)
        self.assertEqual(section['page_obj'].paginator.count, 51)
        self.assertIn('Page 1 of 2', rendered)
        self.assertIn('Next', rendered)

        next_request = RequestFactory().get('/?section=children&page=2')
        next_request.user = AnonymousUser()
        next_section = children_dashboard.children_section(next_request)
        self.assertEqual(len(next_section['rows']), 1)
        self.assertEqual(next_section['page_obj'].number, 2)

    def test_health_dashboard_paginates_children_without_prefetching_full_histories(self):
        children = Child.objects.bulk_create([
            Child(child_id=f'HEALTH-{index:03}', full_name=f'Health Child {index:03}')
            for index in range(51)
        ])
        HealthRecord.objects.bulk_create([
            HealthRecord(child=child, last_checkup=date(2026, 12, 1))
            for child in children
        ])
        request = RequestFactory().get('/?section=health')
        request.user = AnonymousUser()

        section = children_dashboard.health_section(request)
        rendered = render_to_string(
            'accounts/dashboard/_section_table.html',
            {'section': section},
        )

        self.assertEqual(len(section['rows']), 50)
        self.assertEqual(section['page_obj'].paginator.count, 51)
        self.assertIn('Page 1 of 2', rendered)
        self.assertIn('Next', rendered)

        next_request = RequestFactory().get('/?section=health&page=2')
        next_request.user = AnonymousUser()
        next_section = children_dashboard.health_section(next_request)
        self.assertEqual(len(next_section['rows']), 1)
        self.assertEqual(next_section['page_obj'].number, 2)

    def test_public_navigation_context_does_not_query_admin_dashboard_data(self):
        request = RequestFactory().get('/accounts/')
        request.user = AnonymousUser()

        with self.assertNumQueries(0):
            context = dashboard_nav(request)

        self.assertIsNone(context['active_management_section'])

    def test_dashboard_loads_only_the_selected_management_section(self):
        admin = get_user_model().objects.create_superuser(
            username='dashboard-performance-admin',
            email='dashboard-performance@example.com',
            password='test-password',
        )
        self.client.force_login(admin)

        with (
            patch(
                'children.dashboard.children_section',
                wraps=children_dashboard.children_section,
            ) as children_section,
            patch('children.dashboard.health_section') as health_section,
            patch('children.dashboard.education_section') as education_section,
            patch('staff_management.dashboard.staff_section') as staff_section,
            patch('sponsorships.dashboard.sponsorships_section') as sponsorships_section,
            patch('donations.dashboard.donations_section') as donations_section,
            patch('accounts.dashboard.users_section') as users_section,
            patch('accounts.dashboard.audit_section') as audit_section,
        ):
            response = self.client.get(reverse('dashboard'), {'section': 'children'})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['active_management_section']['id'], 'children')
        children_section.assert_called_once()
        health_section.assert_not_called()
        education_section.assert_not_called()
        staff_section.assert_not_called()
        sponsorships_section.assert_not_called()
        donations_section.assert_not_called()
        users_section.assert_not_called()
        audit_section.assert_not_called()
