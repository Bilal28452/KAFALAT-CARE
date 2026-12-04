from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import (
    Attendance,
    Child,
    ChildRiskReview,
    Course,
    EducationResult,
    HealthRecord,
)
from .risk_scoring import score_child_wellbeing
from staff_management.models import CareIncident, DailyCareLog


class ChildRiskScoringTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser(
            username='child-risk-admin',
            email='child-risk-admin@example.com',
            password='test-password',
        )
        self.child = Child.objects.create(
            child_id='RISK001',
            full_name='Risk Scoring Test Child',
        )
        self.client.force_login(self.admin)

    def test_scoring_combines_recent_health_education_and_care_signals(self):
        today = timezone.localdate()
        HealthRecord.objects.create(
            child=self.child,
            last_checkup=today - timedelta(days=2),
            status='under_care',
            priority_level='high',
            follow_up_status='pending',
            follow_up_due=today - timedelta(days=1),
        )

        for days_ago, status in (
            (4, 'present'),
            (3, 'present'),
            (2, 'absent'),
            (1, 'absent'),
            (0, 'absent'),
        ):
            Attendance.objects.create(
                child=self.child,
                date=today - timedelta(days=days_ago),
                status=status,
            )

        course = Course.objects.create(title='Mathematics', code='RISK-MATH')
        for score in (90, 70, 50):
            EducationResult.objects.create(
                child=self.child,
                course=course,
                score=score,
            )

        for days_ago in range(3):
            DailyCareLog.objects.create(
                child=self.child,
                date=today - timedelta(days=days_ago),
                hygiene_status='completed',
                rest_status='restless',
                mood='upset',
            )

        CareIncident.objects.create(
            child=self.child,
            category='behavior',
            severity='high',
            description='Test incident',
        )

        assessment = score_child_wellbeing(self.child, today=today)

        self.assertTrue(assessment['can_score'])
        self.assertEqual(assessment['available_domain_count'], 3)
        self.assertGreaterEqual(assessment['score'], 60)
        self.assertEqual(assessment['risk_level'], 'high')
        self.assertTrue(assessment['evidence_snapshot']['domains'])

    def test_insufficient_recent_domains_do_not_receive_a_low_score(self):
        HealthRecord.objects.create(
            child=self.child,
            last_checkup=timezone.localdate(),
        )

        assessment = score_child_wellbeing(self.child)

        self.assertFalse(assessment['can_score'])
        self.assertIsNone(assessment['score'])
        self.assertIsNone(assessment['risk_level'])
        self.assertEqual(assessment['available_domain_count'], 1)

    def test_override_requires_a_reason_and_saves_an_auditable_review(self):
        today = timezone.localdate()
        HealthRecord.objects.create(
            child=self.child,
            last_checkup=today,
        )
        for days_ago in range(5):
            Attendance.objects.create(
                child=self.child,
                date=today - timedelta(days=days_ago),
                status='present',
            )

        url = reverse('child_risk_assessment', args=[self.child.pk])
        assessment = score_child_wellbeing(self.child, today=today)
        self.assertTrue(assessment['can_score'])

        invalid_response = self.client.post(url, {
            'final_level': 'high',
            'override_reason': '',
            'reviewer_notes': '',
        })

        self.assertEqual(invalid_response.status_code, 200)
        self.assertIn('override_reason', invalid_response.context['review_form'].errors)
        self.assertEqual(ChildRiskReview.objects.count(), 0)

        response = self.client.post(url, {
            'final_level': 'high',
            'override_reason': 'Staff reviewed additional case notes.',
            'reviewer_notes': 'Follow up next week.',
        })

        self.assertRedirects(response, url)
        review = ChildRiskReview.objects.get()
        self.assertEqual(review.reviewer, self.admin)
        self.assertEqual(review.suggested_level, assessment['risk_level'])
        self.assertEqual(review.final_level, 'high')
        self.assertEqual(review.override_reason, 'Staff reviewed additional case notes.')
        self.assertEqual(review.evidence_snapshot['method'], 'explainable_rules_v1')

        unavailable_reviewer = get_user_model().objects.create_user(
            username='deleted-risk-reviewer',
            password='test-password',
        )
        review.reviewer = unavailable_reviewer
        review.save(update_fields=['reviewer'])
        unavailable_reviewer.delete()
        response = self.client.get(url)

        self.assertContains(response, 'Staff account unavailable')

    def test_risk_list_and_assessment_require_authorized_access(self):
        response = self.client.get(reverse('child_risk_scoring_list'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.child.child_id)

        donor = get_user_model().objects.create_user(
            username='risk-score-donor',
            password='test-password',
        )
        self.client.force_login(donor)
        response = self.client.get(
            reverse('child_risk_assessment', args=[self.child.pk])
        )

        self.assertRedirects(response, reverse('index'))
