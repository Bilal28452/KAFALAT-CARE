from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import AccountProfile
from children.models import Child
from staff_management.models import StaffMember

from .forms import SponsorshipForm
from .matching import eligible_children_for_sponsorship
from .models import Sponsorship


@override_settings(
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    EMAIL_HOST='smtp.test',
)
class SponsorMatchingRotationTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        admin = user_model.objects.create_superuser(
            username='match-admin',
            email='match-admin@example.com',
            password='test-password',
        )
        self.client.force_login(admin)
        sponsor = user_model.objects.create_user(
            username='match-sponsor',
            email='match-sponsor@example.com',
            password='test-password',
        )
        AccountProfile.objects.create(user=sponsor, role=AccountProfile.ROLE_SPONSOR)
        self.sponsorship = Sponsorship.objects.create(
            sponsor=sponsor,
            sponsor_code='MATCH-REQUEST-1',
            sponsor_name='Matching Sponsor',
            monthly_amount='5000.00',
            status='pending',
        )
        self.first_child = self.create_child('MATCH-001', 'First Match Child')
        self.second_child = self.create_child('MATCH-002', 'Second Match Child')

    def create_child(self, child_id, full_name, **extra):
        fields = {
            'needs_summary': 'Needs support with school supplies and transport.',
            'monthly_support_need': '1000.00',
        }
        fields.update(extra)
        return Child.objects.create(
            child_id=child_id,
            full_name=full_name,
            **fields,
        )

    @staticmethod
    def recommendation(child, similarity):
        return {
            'child_id': child.pk,
            'semantic_similarity': similarity,
            'rank': 1,
        }

    def generate_url(self):
        return reverse('sponsorship_match_generate', args=[self.sponsorship.pk])

    def test_rematching_shows_one_new_child_and_skips_seen_children(self):
        with patch('sponsorships.views.request_sponsor_recommendations') as generate:
            generate.return_value = (
                'test-matching-model',
                [
                    self.recommendation(self.first_child, 0.91),
                    self.recommendation(self.second_child, 0.82),
                ],
            )
            response = self.client.post(self.generate_url(), follow=True)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(generate.call_args.kwargs['limit'], 1)
        self.sponsorship.refresh_from_db()
        self.assertEqual(
            [item['child_id'] for item in self.sponsorship.match_recommendations],
            [self.first_child.pk],
        )
        self.assertEqual(self.sponsorship.match_seen_child_ids, [self.first_child.pk])
        self.assertContains(response, self.first_child.full_name)
        recommendation_rows = response.context['pending_requests'][0].ai_recommendation_rows
        self.assertEqual([row['child'] for row in recommendation_rows], [self.first_child])

        with patch('sponsorships.views.request_sponsor_recommendations') as generate:
            generate.return_value = (
                'test-matching-model',
                [self.recommendation(self.second_child, 0.82)],
            )
            response = self.client.post(self.generate_url(), follow=True)

        self.assertEqual(
            [child.pk for child in generate.call_args.args[1]],
            [self.second_child.pk],
        )
        self.sponsorship.refresh_from_db()
        self.assertEqual(
            [item['child_id'] for item in self.sponsorship.match_recommendations],
            [self.second_child.pk],
        )
        self.assertEqual(
            self.sponsorship.match_seen_child_ids,
            [self.first_child.pk, self.second_child.pk],
        )
        self.assertContains(response, self.second_child.full_name)
        recommendation_rows = response.context['pending_requests'][0].ai_recommendation_rows
        self.assertEqual([row['child'] for row in recommendation_rows], [self.second_child])

        with patch('sponsorships.views.request_sponsor_recommendations') as generate:
            response = self.client.post(self.generate_url(), follow=True)

        generate.assert_not_called()
        self.assertContains(response, 'No new eligible matches remain.')
        self.assertContains(response, self.second_child.full_name)

    def test_previously_sponsored_children_are_never_eligible_again(self):
        marked_child = self.create_child(
            'MATCH-003',
            'Previously Sponsored Child',
            has_been_sponsored=True,
        )
        historical_child = self.create_child('MATCH-004', 'Ended Sponsorship Child')
        Sponsorship.objects.create(
            sponsor_code='MATCH-OLD-1',
            sponsor_name='Previous Sponsor',
            monthly_amount='1000.00',
            status='ended',
            child=historical_child,
        )

        eligible = eligible_children_for_sponsorship(self.sponsorship)

        self.assertNotIn(marked_child, eligible)
        self.assertNotIn(historical_child, eligible)
        self.assertIn(self.first_child, eligible)
        self.assertIn(self.second_child, eligible)

    def test_rematch_skips_all_recommendations_saved_before_rotation(self):
        third_child = self.create_child('MATCH-007', 'Third Match Child')
        self.sponsorship.match_recommendations = [
            self.recommendation(self.first_child, 0.91),
            self.recommendation(self.second_child, 0.82),
        ]
        self.sponsorship.save(update_fields=['match_recommendations'])

        with patch('sponsorships.views.request_sponsor_recommendations') as generate:
            generate.return_value = (
                'test-matching-model',
                [self.recommendation(third_child, 0.76)],
            )
            response = self.client.post(self.generate_url(), follow=True)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [child.pk for child in generate.call_args.args[1]],
            [third_child.pk],
        )
        self.sponsorship.refresh_from_db()
        self.assertEqual(
            self.sponsorship.match_seen_child_ids,
            [self.first_child.pk, self.second_child.pk, third_child.pk],
        )
        self.assertContains(response, third_child.full_name)

    def test_dashboard_offers_manual_override_from_eligible_children(self):
        self.create_child(
            'MATCH-008',
            'Previously Sponsored Override Child',
            has_been_sponsored=True,
        )
        self.create_child(
            'MATCH-009',
            'Over Budget Override Child',
            monthly_support_need='7000.00',
        )

        response = self.client.get(reverse('sponsor_matching_dashboard'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Manual override')
        self.assertContains(response, self.first_child.full_name)
        self.assertContains(response, self.second_child.full_name)
        self.assertContains(response, 'value="admin_override"')
        eligible_ids = {
            child.pk
            for child in response.context['pending_requests'][0].admin_override_children
        }
        self.assertEqual(eligible_ids, {self.first_child.pk, self.second_child.pk})

    def test_admin_can_override_ai_match_with_another_eligible_child(self):
        staff_user = get_user_model().objects.create_user(
            username='override-caretaker',
            email='override-caretaker@example.com',
            password='test-password',
        )
        AccountProfile.objects.create(user=staff_user, role=AccountProfile.ROLE_STAFF)
        staff = StaffMember.objects.create(
            user=staff_user,
            staff_id='MATCH-OVERRIDE-STAFF',
            position='Caretaker',
            department='Child Care',
        )
        self.sponsorship.match_recommendations = [
            self.recommendation(self.first_child, 0.91),
        ]
        self.sponsorship.save(update_fields=['match_recommendations'])

        with (
            patch(
                'sponsorships.views.select_sponsor_contact',
                return_value=(
                    staff,
                    {
                        'selection_basis': 'assigned_child_caretaker',
                        'reason': 'Test caretaker assignment.',
                    },
                ),
            ),
            patch('sponsorships.views.attach_sponsor_contact_to_child'),
        ):
            response = self.client.post(
                reverse('sponsorship_approve', args=[self.sponsorship.pk]),
                {
                    'child_id': self.second_child.pk,
                    'selection_mode': 'admin_override',
                    'admin_notes': 'Admin reviewed this alternative.',
                },
            )

        self.assertEqual(response.status_code, 302)
        self.sponsorship.refresh_from_db()
        self.first_child.refresh_from_db()
        self.second_child.refresh_from_db()
        self.assertEqual(self.sponsorship.status, 'active')
        self.assertEqual(self.sponsorship.child, self.second_child)
        self.assertEqual(self.sponsorship.match_decision_source, 'admin_override')
        self.assertFalse(self.first_child.has_been_sponsored)
        self.assertTrue(self.second_child.has_been_sponsored)

    def test_admin_cannot_approve_a_previously_sponsored_child(self):
        previously_sponsored = self.create_child(
            'MATCH-005',
            'Do Not Reuse Child',
            has_been_sponsored=True,
        )

        response = self.client.post(
            reverse('sponsorship_approve', args=[self.sponsorship.pk]),
            {
                'child_id': previously_sponsored.pk,
                'selection_mode': 'admin_override',
                'admin_notes': 'Manual choice reviewed.',
            },
        )

        self.assertEqual(response.status_code, 404)
        self.sponsorship.refresh_from_db()
        self.assertEqual(self.sponsorship.status, 'pending')

    def test_approval_marks_child_as_previously_sponsored(self):
        staff_user = get_user_model().objects.create_user(
            username='match-caretaker',
            email='match-caretaker@example.com',
            password='test-password',
        )
        AccountProfile.objects.create(user=staff_user, role=AccountProfile.ROLE_STAFF)
        staff = StaffMember.objects.create(
            user=staff_user,
            staff_id='MATCH-STAFF-1',
            position='Caretaker',
            department='Child Care',
        )
        self.sponsorship.match_recommendations = [
            self.recommendation(self.first_child, 0.91),
        ]
        self.sponsorship.save(update_fields=['match_recommendations'])

        with (
            patch(
                'sponsorships.views.select_sponsor_contact',
                return_value=(
                    staff,
                    {
                        'selection_basis': 'assigned_child_caretaker',
                        'reason': 'Test caretaker assignment.',
                    },
                ),
            ),
            patch('sponsorships.views.attach_sponsor_contact_to_child'),
        ):
            response = self.client.post(
                reverse('sponsorship_approve', args=[self.sponsorship.pk]),
                {
                    'child_id': self.first_child.pk,
                    'selection_mode': 'ai_recommended',
                    'admin_notes': 'Best match for sponsor.',
                },
                follow=True,
            )

        self.assertEqual(response.status_code, 200)
        self.sponsorship.refresh_from_db()
        self.first_child.refresh_from_db()
        self.assertEqual(self.sponsorship.status, 'active')
        self.assertEqual(self.sponsorship.child, self.first_child)
        self.assertTrue(self.first_child.has_been_sponsored)

    def test_sponsorship_form_only_offers_unmatched_available_children(self):
        previously_sponsored = self.create_child(
            'MATCH-006',
            'Unavailable for Matching',
            has_been_sponsored=True,
        )

        form = SponsorshipForm()

        self.assertNotIn(previously_sponsored, form.fields['child'].queryset)
        self.assertIn(self.first_child, form.fields['child'].queryset)
