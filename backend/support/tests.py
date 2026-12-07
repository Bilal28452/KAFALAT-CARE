from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import AccountProfile
from donations.models import Donation
from staff_management.models import StaffMember
from sponsorships.models import Notification

from .constants import CATEGORY_CHOICES_BY_ROLE
from .models import SupportMessage, SupportTicket


User = get_user_model()


class SupportTicketTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username='support-admin',
            email='admin@example.com',
            password='test-password-123',
        )
        AccountProfile.objects.create(user=self.admin, role=AccountProfile.ROLE_ADMIN)

        self.donor = self.create_user('donor', AccountProfile.ROLE_DONOR)
        self.other_donor = self.create_user('other-donor', AccountProfile.ROLE_DONOR)
        self.sponsor = self.create_user('sponsor', AccountProfile.ROLE_SPONSOR)
        self.teacher = self.create_staff_user('teacher', 'Teacher', 'ST-TCH')
        self.doctor = self.create_staff_user('doctor', 'Doctor', 'ST-DOC')
        self.caretaker = self.create_staff_user('caretaker', 'Caretaker', 'ST-CARE')

    def create_user(self, username, role):
        user = User.objects.create_user(
            username=username,
            email=f'{username}@example.com',
            password='test-password-123',
        )
        AccountProfile.objects.create(user=user, role=role)
        return user

    def create_staff_user(self, username, position, staff_id):
        user = self.create_user(username, AccountProfile.ROLE_STAFF)
        StaffMember.objects.create(
            user=user,
            staff_id=staff_id,
            position=position,
            department='Support Test',
        )
        return user

    def create_ticket(self, requester=None, role='donor', status='open', closed_at=None):
        requester = requester or self.donor
        ticket = SupportTicket.objects.create(
            requester=requester,
            requester_role=role,
            subject='Test support request',
            category=CATEGORY_CHOICES_BY_ROLE[role][0][0],
            status=status,
            closed_at=closed_at,
        )
        SupportMessage.objects.create(
            ticket=ticket,
            sender=requester,
            body='Original support request.',
        )
        return ticket

    def test_admin_can_mark_all_support_messages_read(self):
        ticket = self.create_ticket()
        unread_reply = SupportMessage.objects.create(
            ticket=ticket,
            sender=self.donor,
            body='Another requester message.',
        )
        notification = Notification.objects.create(
            recipient=self.admin,
            title='New support ticket',
            body='A requester sent a message.',
            url=reverse('support_admin_ticket', args=[ticket.pk]),
        )

        self.client.force_login(self.admin)
        response = self.client.post(reverse('support_mark_all_read'))

        self.assertRedirects(response, reverse('support_admin_inbox'))
        unread_reply.refresh_from_db()
        notification.refresh_from_db()
        self.assertIsNotNone(unread_reply.read_at)
        self.assertIsNotNone(notification.read_at)

    def test_user_can_mark_all_support_messages_read(self):
        ticket = self.create_ticket()
        unread_reply = SupportMessage.objects.create(
            ticket=ticket,
            sender=self.admin,
            body='An admin reply.',
        )
        notification = Notification.objects.create(
            recipient=self.donor,
            title='Admin replied',
            body='The admin replied to your ticket.',
            url=reverse('support_ticket_thread', args=[ticket.pk]),
        )

        self.client.force_login(self.donor)
        response = self.client.post(reverse('support_mark_all_read'))

        self.assertRedirects(response, reverse('support_ticket_list'))
        unread_reply.refresh_from_db()
        notification.refresh_from_db()
        self.assertIsNotNone(unread_reply.read_at)
        self.assertIsNotNone(notification.read_at)

    def test_each_supported_role_can_create_a_ticket(self):
        role_users = (
            (self.donor, 'donor'),
            (self.sponsor, 'sponsor'),
            (self.teacher, 'teacher'),
            (self.doctor, 'doctor'),
            (self.caretaker, 'caretaker'),
        )
        for user, role in role_users:
            with self.subTest(role=role):
                self.client.force_login(user)
                self.client.get(reverse('support_ticket_create'))
                response = self.client.post(
                    reverse('support_ticket_create'),
                    {
                        'subject': f'{role} help',
                        'category': CATEGORY_CHOICES_BY_ROLE[role][0][0],
                        'body': 'Please help with this issue.',
                        'urgent_flag': 'on',
                        'priority': 'urgent',
                    },
                )
                self.assertEqual(response.status_code, 302)
                ticket = SupportTicket.objects.get(requester=user)
                self.assertEqual(ticket.requester_role, role)
                self.assertEqual(ticket.messages.count(), 1)
                self.assertTrue(ticket.urgent_flag)
                self.assertEqual(ticket.priority, SupportTicket.PRIORITY_URGENT)
                self.assertFalse(ticket.priority_reviewed)

    def test_user_list_and_filtered_admin_inbox_render(self):
        ticket = self.create_ticket()
        self.client.force_login(self.donor)
        response = self.client.get(reverse('support_ticket_list'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, ticket.subject)

        self.client.force_login(self.admin)
        response = self.client.get(
            reverse('support_admin_inbox'),
            {'role': 'donor', 'status': 'open', 'unread': 'on'},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, ticket.subject)
        self.assertContains(response, 'Mark all as read')

    def test_admin_can_assign_ticket_and_set_final_priority(self):
        second_admin = self.create_user('support-admin-2', AccountProfile.ROLE_ADMIN)
        ticket = self.create_ticket()
        self.client.force_login(self.admin)
        response = self.client.post(
            reverse('support_admin_ticket', args=[ticket.pk]),
            {
                'action': 'update',
                'status': SupportTicket.STATUS_IN_PROGRESS,
                'priority': SupportTicket.PRIORITY_HIGH,
                'assigned_admin': second_admin.pk,
            },
        )
        self.assertRedirects(response, reverse('support_admin_ticket', args=[ticket.pk]))
        ticket.refresh_from_db()
        self.assertEqual(ticket.assigned_admin, second_admin)
        self.assertEqual(ticket.priority, SupportTicket.PRIORITY_HIGH)
        self.assertTrue(ticket.priority_reviewed)
        self.assertEqual(ticket.status, SupportTicket.STATUS_IN_PROGRESS)
        self.assertTrue(Notification.objects.filter(
            recipient=second_admin,
            url=reverse('support_admin_ticket', args=[ticket.pk]),
        ).exists())

    def test_urgent_flag_promotes_unreviewed_priority_and_can_be_cleared(self):
        ticket = self.create_ticket()
        self.client.force_login(self.donor)

        response = self.client.post(
            reverse('support_ticket_thread', args=[ticket.pk]),
            {'action': 'urgency', 'urgent_flag': 'on'},
        )
        self.assertRedirects(response, reverse('support_ticket_thread', args=[ticket.pk]))
        ticket.refresh_from_db()
        self.assertTrue(ticket.urgent_flag)
        self.assertEqual(ticket.priority, SupportTicket.PRIORITY_URGENT)
        self.assertFalse(ticket.priority_reviewed)

        response = self.client.post(
            reverse('support_ticket_thread', args=[ticket.pk]),
            {'action': 'urgency'},
        )
        self.assertRedirects(response, reverse('support_ticket_thread', args=[ticket.pk]))
        ticket.refresh_from_db()
        self.assertFalse(ticket.urgent_flag)
        self.assertEqual(ticket.priority, SupportTicket.PRIORITY_NORMAL)

    def test_admin_priority_decision_is_not_changed_by_later_user_flag(self):
        ticket = self.create_ticket()
        self.client.force_login(self.admin)
        response = self.client.post(
            reverse('support_admin_ticket', args=[ticket.pk]),
            {
                'action': 'update',
                'status': SupportTicket.STATUS_IN_PROGRESS,
                'priority': SupportTicket.PRIORITY_NORMAL,
                'assigned_admin': '',
            },
        )
        self.assertRedirects(response, reverse('support_admin_ticket', args=[ticket.pk]))
        ticket.refresh_from_db()
        self.assertTrue(ticket.priority_reviewed)

        self.client.force_login(self.donor)
        self.client.post(
            reverse('support_ticket_thread', args=[ticket.pk]),
            {'action': 'urgency', 'urgent_flag': 'on'},
        )
        ticket.refresh_from_db()
        self.assertTrue(ticket.urgent_flag)
        self.assertEqual(ticket.priority, SupportTicket.PRIORITY_NORMAL)

    def test_users_cannot_view_other_tickets_and_non_admins_cannot_open_admin_inbox(self):
        ticket = self.create_ticket()
        self.client.force_login(self.other_donor)
        self.assertEqual(
            self.client.get(reverse('support_ticket_thread', args=[ticket.pk])).status_code,
            404,
        )
        self.assertEqual(self.client.get(reverse('support_admin_inbox')).status_code, 403)

        self.client.force_login(self.admin)
        response = self.client.get(reverse('support_admin_ticket', args=[ticket.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'A requester urgent flag starts the priority at Urgent.')

    def test_internal_notes_are_visible_only_to_admins(self):
        ticket = self.create_ticket()
        self.client.force_login(self.admin)
        response = self.client.post(
            reverse('support_admin_ticket', args=[ticket.pk]),
            {
                'action': 'message',
                'body': 'Internal investigation details.',
                'is_internal_note': 'on',
            },
        )
        self.assertRedirects(response, reverse('support_admin_ticket', args=[ticket.pk]))

        self.client.force_login(self.donor)
        response = self.client.get(reverse('support_ticket_thread', args=[ticket.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'Internal investigation details.')

        self.client.force_login(self.admin)
        response = self.client.get(reverse('support_admin_ticket', args=[ticket.pk]))
        self.assertContains(response, 'Internal investigation details.')

    def test_closed_ticket_can_be_reopened_only_within_fourteen_days(self):
        within_window = self.create_ticket(
            status=SupportTicket.STATUS_CLOSED,
            closed_at=timezone.now() - timedelta(days=13),
        )
        outside_window = self.create_ticket(
            status=SupportTicket.STATUS_CLOSED,
            closed_at=timezone.now() - timedelta(days=15),
        )
        self.client.force_login(self.donor)

        response = self.client.post(
            reverse('support_ticket_thread', args=[within_window.pk]),
            {'body': 'Reopening this ticket.'},
        )
        self.assertRedirects(response, reverse('support_ticket_thread', args=[within_window.pk]))
        within_window.refresh_from_db()
        self.assertEqual(within_window.status, SupportTicket.STATUS_OPEN)
        self.assertIsNone(within_window.closed_at)

        response = self.client.post(
            reverse('support_ticket_thread', args=[outside_window.pk]),
            {'body': 'This reply must be rejected.'},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'can no longer receive replies')
        self.assertEqual(outside_window.messages.count(), 1)

    def test_requester_can_close_ticket_and_admin_can_reopen_it(self):
        ticket = self.create_ticket()
        self.client.force_login(self.donor)
        response = self.client.post(reverse('support_ticket_close', args=[ticket.pk]))
        self.assertRedirects(response, reverse('support_ticket_thread', args=[ticket.pk]))
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, SupportTicket.STATUS_CLOSED)
        self.assertIsNotNone(ticket.closed_at)

        self.client.force_login(self.admin)
        response = self.client.post(
            reverse('support_admin_ticket', args=[ticket.pk]),
            {
                'action': 'update',
                'status': SupportTicket.STATUS_IN_PROGRESS,
                'priority': SupportTicket.PRIORITY_NORMAL,
                'assigned_admin': '',
            },
        )
        self.assertRedirects(response, reverse('support_admin_ticket', args=[ticket.pk]))
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, SupportTicket.STATUS_IN_PROGRESS)
        self.assertIsNone(ticket.closed_at)

    def test_notifications_are_in_app_only_for_new_tickets_and_admin_replies(self):
        self.client.force_login(self.donor)
        with patch('sponsorships.notifications.send_mail') as send_mail:
            response = self.client.post(
                reverse('support_ticket_create'),
                {
                    'subject': 'Payment support',
                    'category': 'donation_payment',
                    'body': 'Please check this payment.',
                },
            )
            self.assertEqual(response.status_code, 302)
            ticket = SupportTicket.objects.get(requester=self.donor)
            self.assertTrue(Notification.objects.filter(
                recipient=self.admin,
                url=reverse('support_admin_ticket', args=[ticket.pk]),
            ).exists())

            self.client.force_login(self.admin)
            response = self.client.post(
                reverse('support_admin_ticket', args=[ticket.pk]),
                {
                    'action': 'message',
                    'body': 'We are reviewing your payment.',
                },
            )
            self.assertRedirects(response, reverse('support_admin_ticket', args=[ticket.pk]))
            self.assertTrue(Notification.objects.filter(
                recipient=self.donor,
                url=reverse('support_ticket_thread', args=[ticket.pk]),
            ).exists())
            send_mail.assert_not_called()

    def test_fifth_ticket_per_hour_is_allowed_but_sixth_is_rejected(self):
        for index in range(5):
            self.create_ticket()
        self.client.force_login(self.donor)
        response = self.client.post(
            reverse('support_ticket_create'),
            {
                'subject': 'Sixth ticket',
                'category': 'other',
                'body': 'This should be rate limited.',
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'up to five support tickets per hour')
        self.assertEqual(SupportTicket.objects.filter(requester=self.donor).count(), 5)

    def test_donors_can_only_link_their_own_donations(self):
        donation = Donation.objects.create(
            donor=self.other_donor,
            donor_name='Other Donor',
            amount='500.00',
        )
        self.client.force_login(self.donor)
        response = self.client.post(
            reverse('support_ticket_create'),
            {
                'subject': 'Donation question',
                'category': 'donation_payment',
                'related_donation': donation.pk,
                'body': 'Please check this donation.',
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(SupportTicket.objects.filter(requester=self.donor).exists())
