from datetime import date, timedelta
from io import StringIO
from unittest.mock import patch

import requests
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .education_progress import analyze_education_progress
from .models import Attendance, Child, Course, EducationResult, HealthRecord
from .progress_ai_client import request_progress_analysis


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


@override_settings(AI_SERVICE_API_KEY='')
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
        self.assertEqual(finding['method'], 'Rule-based')
        self.assertEqual(finding['date_window']['start'], (today - timedelta(days=29)).isoformat())
        self.assertEqual(finding['date_window']['end'], today.isoformat())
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

    def test_low_score_evidence_lists_all_values_used_by_existing_rule(self):
        for score in (20, 30, 40):
            EducationResult.objects.create(child=self.child, score=score)

        analysis = analyze_education_progress(
            list(self.child.education_results.all()),
            [],
        )
        finding = next(
            item for item in analysis['findings']
            if item['code'] == 'LOW_RECORDED_AVERAGE'
        )

        self.assertEqual(finding['evidence']['average_score'], 30.0)
        self.assertEqual(
            [item['score'] for item in finding['evidence']['scores_used']],
            [20.0, 30.0, 40.0],
        )

    @override_settings(AI_SERVICE_URL='http://ai.test', AI_SERVICE_API_KEY='test-key')
    @patch('children.progress_ai_client.requests.post')
    def test_page_sends_only_anonymous_numeric_progress_data(self, post):
        demo_child = Child.objects.create(
            child_id='DEMO-CH-001',
            full_name='Demo Private Name',
        )
        EducationResult.objects.create(child=demo_child, score=73)
        today = timezone.localdate()
        Attendance.objects.create(
            child=demo_child,
            date=today - timedelta(days=1),
            status='present',
        )
        post.return_value.json.return_value = {
            'student_findings': [{
                'alias': 'Student A',
                'findings': [{
                    'method': 'ML trend',
                    'metric': 'Score',
                    'message': 'Monthly average scores increased from 62.0% to 73.0%.',
                    'action': 'Check the original score records.',
                    'date_window': {'start': '2026-07-01', 'end': '2026-12-31'},
                    'numbers': {
                        'monthly_values': [{
                            'month': '2026-12',
                            'month_label': 'December 2026',
                            'score_count': 1,
                            'mean_score': 73.0,
                        }],
                        'start_score': 62.0,
                        'end_score': 73.0,
                        'change_points': 11.0,
                        'mean_score': 68.5,
                        'source_records': 3,
                        'observations': 3,
                        'slope_points_per_month': 2.2,
                    },
                }, {
                    'method': 'Unusual pattern',
                    'metric': 'Combined score and attendance',
                    'message': 'This score-and-attendance pattern differs from the comparison group.',
                    'action': 'Check the source records and ask assigned staff to review.',
                    'date_window': {'start': '2026-07-01', 'end': '2026-12-31'},
                    'numbers': {
                        'eligible_cohort_size': 15,
                        'isolation_forest_score': -0.61,
                        'score_mean': 68.5,
                        'score_slope_points_per_month': 2.2,
                        'attendance_mean_percent': 90.0,
                        'attendance_slope_percentage_points_per_month': -0.3,
                        'score_months': 3,
                        'attendance_months': 3,
                        'attendance_days_in_eligible_months': 15,
                    },
                }],
                'data_notes': ['Score trend needs more data.'],
            }, {
                'alias': 'Student B',
                'findings': [],
                'data_notes': ['Score trend needs more data.'],
            }],
            'summary': {
                'text': 'Available history is limited.',
                'source': 'gemini',
                'evidence': {
                    'date_window': {'start': '2026-07-01', 'end': '2026-12-31'},
                    'children_reviewed': 1,
                    'score_trend_children': 1,
                    'attendance_trend_children': 0,
                    'eligible_for_unusual_detection': 0,
                    'unusual_pattern_children': 0,
                    'average_score_change_points': 2.5,
                    'average_attendance_change_percentage_points': 6.0,
                },
            },
            'unusual_detection': {'ran': False},
        }

        response = self.client.get(reverse('education_progress_monitoring'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Demo data')
        self.assertContains(response, 'AI summary (anonymous totals)')
        self.assertContains(response, 'ML trend')
        self.assertContains(response, 'Unusual pattern')
        self.assertContains(response, 'December 2026: 73.0% from 1 score(s)')
        self.assertContains(
            response,
            'Average score change from first to latest month: 2.5 percentage points',
        )
        self.assertContains(response, 'Suggested next step')
        self.assertContains(response, 'Score summaries available')
        self.assertNotContains(response, 'Changepoints')
        self.assertNotContains(response, 'Slopepointspermonth')
        payload = post.call_args.kwargs['json']
        self.assertEqual(set(payload['students'][0]), {
            'alias',
            'scores',
            'attendance',
        })
        self.assertNotIn('DEMO-CH-001', str(payload))
        self.assertNotIn('Demo Private Name', str(payload))

    @override_settings(AI_SERVICE_URL='http://ai.test', AI_SERVICE_API_KEY='test-key')
    @patch('children.progress_ai_client.requests.post')
    def test_trend_only_is_not_labeled_as_needing_staff_review(self, post):
        post.return_value.json.return_value = {
            'student_findings': [{
                'alias': 'Student A',
                'findings': [{
                    'method': 'ML trend',
                    'metric': 'Score',
                    'message': (
                        'Monthly average scores increased from 62.0% in July 2026 '
                        'to 73.0% in December 2026.'
                    ),
                    'action': 'Check the original score records.',
                    'date_window': {'start': '2026-07-01', 'end': '2026-12-31'},
                    'numbers': {
                        'monthly_values': [{
                            'month': '2026-12',
                            'month_label': 'December 2026',
                            'score_count': 1,
                            'mean_score': 73.0,
                        }],
                        'start_month': 'July 2026',
                        'end_month': 'December 2026',
                        'start_score': 62.0,
                        'end_score': 73.0,
                        'change_points': 11.0,
                        'mean_score': 68.5,
                        'source_records': 3,
                        'observations': 3,
                        'slope_points_per_month': 2.2,
                    },
                }],
                'data_notes': [],
            }],
            'summary': {
                'text': 'Monthly scores increased in the available records.',
                'source': 'template',
                'evidence': {
                    'date_window': {'start': '2026-07-01', 'end': '2026-12-31'},
                    'children_reviewed': 1,
                    'score_trend_children': 1,
                    'attendance_trend_children': 0,
                    'eligible_for_unusual_detection': 0,
                    'unusual_pattern_children': 0,
                    'unusual_detection_ran': False,
                    'minimum_children_for_unusual_detection': 15,
                    'average_score_change_points': 11.0,
                    'average_attendance_change_percentage_points': None,
                },
            },
            'unusual_detection': {
                'ran': False,
                'message': 'The comparison needs at least 15 children with enough records.',
            },
        }

        response = self.client.get(reverse('education_progress_monitoring'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Trend summary')
        self.assertNotContains(response, 'Needs staff review')

    @override_settings(AI_SERVICE_URL='http://ai.test', AI_SERVICE_API_KEY='test-key')
    @patch('children.progress_ai_client.requests.post')
    def test_student_filter_matches_name_or_id_without_narrowing_ml_cohort(self, post):
        Child.objects.create(
            child_id='EDU002',
            full_name='Other Test Child',
        )
        post.return_value.json.return_value = {
            'student_findings': [{
                'alias': alias,
                'findings': [],
                'data_notes': [],
            } for alias in ('Student A', 'Student B')],
            'summary': {
                'text': 'Group summary.',
                'source': 'template',
                'evidence': {
                    'date_window': {'start': '2026-07-01', 'end': '2026-12-31'},
                    'children_reviewed': 2,
                    'score_trend_children': 0,
                    'attendance_trend_children': 0,
                    'eligible_for_unusual_detection': 0,
                    'unusual_pattern_children': 0,
                    'unusual_detection_ran': False,
                    'minimum_children_for_unusual_detection': 15,
                    'average_score_change_points': None,
                    'average_attendance_change_percentage_points': None,
                },
            },
            'unusual_detection': {
                'ran': False,
                'message': 'The comparison needs at least 15 children with enough records.',
            },
        }

        cases = (
            ('EDU001', 'Education Test Child', 'Other Test Child'),
            ('Other Test', 'Other Test Child', 'Education Test Child'),
            ('No matching name', None, None),
        )
        for search, matching_name, hidden_name in cases:
            with self.subTest(search=search):
                response = self.client.get(
                    reverse('education_progress_monitoring'),
                    {'student': search},
                )

                self.assertEqual(response.status_code, 200)
                self.assertContains(response, 'Group overview (all students)')
                if matching_name:
                    self.assertContains(response, matching_name)
                    self.assertNotContains(response, hidden_name)
                    self.assertContains(response, 'Showing 1 matching student')
                else:
                    self.assertContains(response, 'No students matched')

        self.assertEqual(post.call_count, len(cases))
        for call in post.call_args_list:
            self.assertEqual(len(call.kwargs['json']['students']), 2)

    @override_settings(AI_SERVICE_URL='http://ai.test', AI_SERVICE_API_KEY='test-key')
    @patch('children.progress_ai_client.requests.post')
    def test_missing_progress_route_explains_that_ai_service_needs_restart(self, post):
        response = requests.Response()
        response.status_code = 404
        post.return_value.raise_for_status.side_effect = requests.HTTPError(
            response=response,
        )

        result = request_progress_analysis([], timezone.localdate())

        self.assertIn('endpoint is missing', result['error'])
        self.assertIn('Restart the AI service', result['error'])


class ProgressDemoSeederTests(TestCase):
    @override_settings(DEBUG=True, SAFEPAY_ENV='sandbox')
    def test_seeds_idempotent_attendance_and_scores_for_demo_children_only(self):
        demo_child = Child.objects.create(
            child_id='DEMO-CH-009',
            full_name='Synthetic Demo Child',
        )
        regular_child = Child.objects.create(
            child_id='CH-REGULAR',
            full_name='Regular Child',
        )
        Attendance.objects.create(
            child=regular_child,
            date=timezone.localdate(),
            status='present',
        )

        call_command(
            'seed_progress_demo',
            confirm_demo_data=True,
            stdout=StringIO(),
        )

        first_attendance_count = Attendance.objects.filter(child=demo_child).count()
        first_score_count = EducationResult.objects.filter(child=demo_child).count()
        self.assertGreater(first_attendance_count, 0)
        self.assertEqual(first_score_count, 6)
        self.assertEqual(Attendance.objects.filter(child=regular_child).count(), 1)
        self.assertEqual(EducationResult.objects.filter(child=regular_child).count(), 0)
        self.assertTrue(all(
            result.remarks.startswith('DEMO-PROGRESS:')
            for result in EducationResult.objects.filter(child=demo_child)
        ))

        call_command(
            'seed_progress_demo',
            confirm_demo_data=True,
            stdout=StringIO(),
        )

        self.assertEqual(
            Attendance.objects.filter(child=demo_child).count(),
            first_attendance_count,
        )
        self.assertEqual(
            EducationResult.objects.filter(child=demo_child).count(),
            first_score_count,
        )
        self.assertEqual(Child.objects.count(), 2)

    def test_requires_explicit_demo_confirmation(self):
        with self.assertRaisesMessage(CommandError, 'explicit confirmation'):
            call_command('seed_progress_demo')

    @override_settings(DEBUG=False, SAFEPAY_ENV='sandbox')
    def test_refuses_to_seed_when_debug_is_disabled(self):
        with self.assertRaisesMessage(CommandError, 'DEBUG is False'):
            call_command('seed_progress_demo', confirm_demo_data=True)
        self.assertEqual(Attendance.objects.count(), 0)
        self.assertEqual(EducationResult.objects.count(), 0)

    @override_settings(DEBUG=True, SAFEPAY_ENV='production')
    def test_refuses_to_seed_when_safepay_is_in_production_mode(self):
        with self.assertRaisesMessage(CommandError, 'SafePay is in production mode'):
            call_command('seed_progress_demo', confirm_demo_data=True)
        self.assertEqual(Attendance.objects.count(), 0)
        self.assertEqual(EducationResult.objects.count(), 0)
