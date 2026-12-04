from datetime import date, timedelta
from unittest.mock import patch

import requests
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .education_progress import analyze_education_progress
from .models import Attendance, Child, Course, EducationResult, HealthRecord


class ChildListTemplateTests(TestCase):
    def setUp(self):
        admin = get_user_model().objects.create_superuser(
            username='children-admin',
            email='children-admin@example.com',
            password='test-password',
        )
        self.client.force_login(admin)
        self.child = Child.objects.create(
            child_id='LIST001',
            full_name='Child List Test',
        )

    def test_child_list_renders_and_searches_children(self):
        response = self.client.get(reverse('child_list'), {'search': 'LIST001'})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.child.full_name)
        self.assertContains(response, self.child.child_id)
        self.assertContains(response, reverse('child_detail', args=[self.child.pk]))


class HealthPatternIntegrationTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_superuser(
            username='health-admin',
            email='health-admin@example.com',
            password='test-password',
        )
        self.client.force_login(user)
        self.child = Child.objects.create(child_id='CH001', full_name='Test Child')
        HealthRecord.objects.create(
            child=self.child,
            last_checkup=date(2026, 3, 10),
            weight='30 kg',
            temperature_c='38.4',
            symptoms='cough, sore throat',
        )

    def test_health_record_detail_renders_valid_back_link(self):
        record = self.child.health_records.get()

        response = self.client.get(reverse('health_record_detail', args=[record.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, reverse('dashboard') + '?section=health')
        self.assertContains(response, '38.4 °C')

    @override_settings(AI_SERVICE_URL='http://ai.test', AI_SERVICE_API_KEY='test-key')
    @patch('children.health_analysis.requests.post')
    def test_analysis_sends_saved_health_data_and_shows_alerts(self, post):
        post.return_value.json.return_value = {
            'analyzed_records': 1,
            'latest_record_date': '2026-03-10',
            'alerts': [{
                'code': 'FEVER',
                'severity': 'medium',
                'message': 'Fever recorded; staff review is recommended.',
                'evidence': {'date': '2026-03-10', 'temperature_c': 38.4},
            }],
            'note': 'AI Suggested. Staff make the final decision.',
        }

        response = self.client.post(
            reverse('health_pattern_analyze', args=[self.child.pk]),
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Fever recorded; staff review is recommended.')
        self.assertContains(response, 'Reviewed 1 health record(s) through 2026-03-10.')
        self.assertContains(response, 'Temperature: 38.4 °C')
        post.assert_called_once()
        self.assertEqual(post.call_args.args[0], 'http://ai.test/health-pattern')
        self.assertEqual(post.call_args.kwargs['headers'], {'X-API-Key': 'test-key'})
        self.assertEqual(post.call_args.kwargs['json'], {
            'child_id': 'CH001',
            'records': [{
                'date': '2026-03-10',
                'weight_kg': 30.0,
                'temperature_c': 38.4,
                'symptoms': ['cough', 'sore throat'],
            }],
        })

    @override_settings(AI_SERVICE_API_KEY='test-key')
    @patch('children.health_analysis.requests.post', side_effect=requests.ConnectionError)
    def test_service_unavailable_is_reported_to_staff(self, post):
        response = self.client.post(
            reverse('health_pattern_analyze', args=[self.child.pk]),
            follow=True,
        )

        self.assertContains(response, 'The AI service could not analyze the saved health records.')

    @override_settings(AI_SERVICE_API_KEY='')
    @patch('children.health_analysis.requests.post')
    def test_missing_ai_service_key_is_reported_without_request(self, post):
        response = self.client.post(
            reverse('health_pattern_analyze', args=[self.child.pk]),
            follow=True,
        )

        self.assertContains(response, 'Health pattern analysis is not configured.')
        post.assert_not_called()


class EducationProgressMonitoringTests(TestCase):
    def setUp(self):
        admin = get_user_model().objects.create_superuser(
            username='education-admin',
            email='education-admin@example.com',
            password='test-password',
        )
        self.client.force_login(admin)
        self.child = Child.objects.create(child_id='EDU001', full_name='Education Test Child')

    def test_sparse_records_show_data_gaps_without_findings(self):
        analysis = analyze_education_progress([], [], today=date(2026, 12, 3))

        self.assertEqual(analysis['findings'], [])
        self.assertEqual(analysis['attendance_days'], 0)
        self.assertEqual(analysis['scored_results'], 0)
        self.assertEqual(len(analysis['data_notes']), 3)

    def test_monitoring_page_explains_when_records_are_insufficient(self):
        response = self.client.get(reverse('education_progress_monitoring'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'More data needed')
        self.assertContains(response, 'Attendance review needs at least 5 recorded school days')
        self.assertContains(response, 'Score-average review needs at least 3 scored results')

    def test_low_attendance_uses_minimum_days_and_excludes_leave(self):
        today = timezone.localdate()
        statuses = ['present', 'present', 'present', 'absent', 'absent', 'leave']
        attendance_records = [
            Attendance(
                pk=index + 1,
                child=self.child,
                date=today - timedelta(days=5 - index),
                status=status,
            )
            for index, status in enumerate(statuses)
        ]

        analysis = analyze_education_progress([], attendance_records, today=today)

        finding = next(item for item in analysis['findings'] if item['code'] == 'LOW_ATTENDANCE')
        self.assertEqual(finding['evidence']['recorded_school_days'], 5)
        self.assertEqual(finding['evidence']['attendance_percent'], 60.0)
        self.assertEqual(analysis['attendance_days'], 5)

    def test_three_recent_absences_are_reported_with_dates(self):
        today = timezone.localdate()
        attendance_records = [
            Attendance(
                pk=index + 1,
                child=self.child,
                date=today - timedelta(days=2 - index),
                status='absent',
            )
            for index in range(3)
        ]

        analysis = analyze_education_progress([], attendance_records, today=today)

        finding = next(item for item in analysis['findings'] if item['code'] == 'ABSENCE_STREAK')
        self.assertEqual(len(finding['evidence']['dates']), 3)

    def test_same_course_score_drop_is_visible_with_evidence(self):
        course = Course.objects.create(title='Mathematics', code='MATH-EDU')
        EducationResult.objects.create(child=self.child, course=course, score=82)
        EducationResult.objects.create(child=self.child, course=course, score=65)

        response = self.client.get(reverse('education_progress_monitoring'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Mathematics score decreased by 17.0 percentage points')
        self.assertContains(response, '82.0%')
        self.assertContains(response, '65.0%')
