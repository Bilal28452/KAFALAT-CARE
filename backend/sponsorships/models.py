from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from accounts.cnic import normalize_cnic
from children.models import Child


class Sponsorship(models.Model):
    STATUS_CHOICES = [
        ('pending', 'Pending Admin Approval'),
        ('active', 'Active'),
        ('paused', 'Paused'),
        ('ended', 'Ended'),
        ('rejected', 'Rejected'),
    ]

    sponsor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    sponsor_code = models.CharField(max_length=30, unique=True)
    sponsor_name = models.CharField(max_length=140)
    cnic = models.CharField(max_length=20)
    phone = models.CharField(max_length=40, blank=True)
    email = models.EmailField(blank=True)
    child = models.ForeignKey(Child, on_delete=models.SET_NULL, null=True, blank=True, related_name='sponsorships')
    support_interests = models.JSONField(default=list, blank=True)
    support_notes = models.TextField(blank=True)
    monthly_amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    assigned_staff = models.ForeignKey(
        'staff_management.StaffMember',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='sponsorship_contact_assignments',
    )
    start_date = models.DateField(default=timezone.localdate)
    payment_method = models.CharField(max_length=60, blank=True)
    last_payment_date = models.DateField(null=True, blank=True)
    next_payment_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='active')
    ai_match_score = models.PositiveSmallIntegerField(default=0)
    match_recommendations = models.JSONField(default=list, blank=True)
    match_seen_child_ids = models.JSONField(default=list, blank=True)
    matching_model = models.CharField(max_length=150, blank=True)
    match_generated_at = models.DateTimeField(null=True, blank=True)
    match_decision_source = models.CharField(
        max_length=20,
        choices=[('ai_recommended', 'AI recommended'), ('admin_override', 'Admin override')],
        blank=True,
    )
    match_decision_reason = models.TextField(blank=True)
    admin_notes = models.TextField(blank=True)
    agreement_accepted_at = models.DateTimeField(null=True, blank=True)
    agreement_version = models.CharField(max_length=30, blank=True)
    minimum_commitment_end_date = models.DateField(null=True, blank=True)
    ended_at = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-start_date']
        constraints = [
            models.UniqueConstraint(
                fields=('sponsor',),
                condition=(
                    models.Q(sponsor__isnull=False)
                    & models.Q(status__in=['pending', 'active', 'paused'])
                ),
                name='one_current_sponsorship_per_sponsor',
            ),
        ]

    def clean(self):
        super().clean()
        try:
            self.cnic = normalize_cnic(self.cnic, required=True)
        except ValidationError as error:
            raise ValidationError({'cnic': error})

    def __str__(self):
        return f'{self.sponsor_name} -> {self.child or "Unassigned"}'


class ChildNeedsContribution(models.Model):
    SOURCE_SPONSOR = 'sponsor'
    SOURCE_ADMIN_REQUEST = 'admin_request'
    SOURCE_CHOICES = [
        (SOURCE_SPONSOR, 'Sponsor contribution'),
        (SOURCE_ADMIN_REQUEST, 'Admin request'),
    ]

    STATUS_REQUESTED = 'requested'
    STATUS_PENDING = 'pending'
    STATUS_PAID = 'paid'
    STATUS_FAILED = 'failed'
    STATUS_CHOICES = [
        (STATUS_REQUESTED, 'Awaiting sponsor payment'),
        (STATUS_PENDING, 'Payment processing'),
        (STATUS_PAID, 'Paid'),
        (STATUS_FAILED, 'Payment failed'),
    ]

    sponsorship = models.ForeignKey(
        Sponsorship,
        on_delete=models.PROTECT,
        related_name='child_needs_contributions',
    )
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_child_needs_contributions',
    )
    source = models.CharField(max_length=20, choices=SOURCE_CHOICES)
    title = models.CharField(max_length=120)
    details = models.TextField(max_length=1000)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default=STATUS_REQUESTED,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    paid_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount__gt=0),
                name='child_needs_contribution_amount_positive',
            ),
        ]

    def __str__(self):
        return f'{self.title} - {self.amount} PKR ({self.get_status_display()})'


class SponsorshipConversation(models.Model):
    sponsorship = models.ForeignKey(Sponsorship, on_delete=models.CASCADE, related_name='conversations')
    staff = models.ForeignKey(
        'staff_management.StaffMember',
        on_delete=models.SET_NULL,
        null=True,
        related_name='sponsorship_conversations',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=('sponsorship', 'staff'), name='unique_sponsorship_staff_conversation'),
        ]
        ordering = ['-updated_at']

    def __str__(self):
        return f'{self.sponsorship.sponsor_name} - {self.staff or "Unassigned staff"}'


class SponsorshipMessage(models.Model):
    conversation = models.ForeignKey(
        SponsorshipConversation,
        on_delete=models.CASCADE,
        related_name='messages',
    )
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    body = models.TextField(max_length=4000)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['created_at']

    def __str__(self):
        return f'Message in conversation {self.conversation_id} by {self.sender}'


class Notification(models.Model):
    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='sponsorship_notifications',
    )
    title = models.CharField(max_length=160)
    body = models.CharField(max_length=300)
    url = models.CharField(max_length=500, blank=True)
    portal_role = models.CharField(max_length=20, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']

    def save(self, *args, **kwargs):
        if not self.portal_role and self.recipient_id:
            profile = getattr(self.recipient, 'account_profile', None)
            if profile:
                self.portal_role = profile.role
            elif self.recipient.is_superuser:
                self.portal_role = 'admin'
        super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.title} for {self.recipient}'


class WebPushSubscription(models.Model):
    """A browser push endpoint owned by one signed-in account."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='web_push_subscriptions',
    )
    endpoint = models.TextField(unique=True)
    p256dh = models.CharField(max_length=200)
    auth = models.CharField(max_length=100)
    user_agent = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at', '-pk']

    def __str__(self):
        return f'Web push subscription for user {self.user_id}'
