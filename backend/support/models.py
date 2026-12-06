from django.conf import settings
from django.db import models

from core.models import KCIdentifiedModel
from .constants import PRIORITY_CHOICES, ROLE_CHOICES, STATUS_CHOICES


class SupportTicket(KCIdentifiedModel):
    STATUS_OPEN = 'open'
    STATUS_IN_PROGRESS = 'in_progress'
    STATUS_WAITING_USER = 'waiting_user'
    STATUS_CLOSED = 'closed'

    PRIORITY_LOW = 'low'
    PRIORITY_NORMAL = 'normal'
    PRIORITY_HIGH = 'high'
    PRIORITY_URGENT = 'urgent'

    requester = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='support_tickets',
    )
    requester_role = models.CharField(max_length=20, choices=ROLE_CHOICES)
    assigned_admin = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='assigned_support_tickets',
    )
    related_donation = models.ForeignKey(
        'donations.Donation',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='support_tickets',
    )
    related_sponsorship = models.ForeignKey(
        'sponsorships.Sponsorship',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='support_tickets',
    )
    subject = models.CharField(max_length=160)
    category = models.CharField(max_length=40)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='open')
    priority = models.CharField(max_length=20, choices=PRIORITY_CHOICES, default='normal')
    priority_reviewed = models.BooleanField(default=False)
    urgent_flag = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-updated_at', '-pk']

    def __str__(self):
        return f'{self.subject} ({self.get_requester_role_display()})'

    @property
    def category_label(self):
        from .constants import CATEGORY_CHOICES_BY_ROLE

        return dict(CATEGORY_CHOICES_BY_ROLE[self.requester_role]).get(
            self.category,
            self.category,
        )


class SupportMessage(KCIdentifiedModel):
    ticket = models.ForeignKey(
        SupportTicket,
        on_delete=models.CASCADE,
        related_name='messages',
    )
    sender = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='support_messages',
    )
    body = models.TextField(max_length=4000)
    is_internal_note = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['created_at', 'pk']

    def __str__(self):
        kind = 'internal note' if self.is_internal_note else 'message'
        return f'{kind} on ticket {self.ticket_id} by {self.sender}'
