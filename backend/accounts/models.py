from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from .cnic import CNIC_REQUIRED_ROLES, normalize_cnic


class AccountProfile(models.Model):
    ROLE_ADMIN = 'admin'
    ROLE_DONOR = 'donor'
    ROLE_SPONSOR = 'sponsor'
    ROLE_STAFF = 'staff'
    ROLE_CHILD = 'child'

    ROLE_CHOICES = [
        (ROLE_ADMIN, 'Admin'),
        (ROLE_DONOR, 'Donor'),
        (ROLE_SPONSOR, 'Sponsor'),
        (ROLE_STAFF, 'Staff'),
        (ROLE_CHILD, 'Child'),
    ]

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='account_profile',
    )
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default=ROLE_ADMIN)
    phone = models.CharField(max_length=30, blank=True)
    cnic = models.CharField(max_length=20, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def clean(self):
        super().clean()
        self.cnic = normalize_cnic(
            self.cnic,
            required=self.role in CNIC_REQUIRED_ROLES,
        )

    def __str__(self):
        return f'{self.user.email or self.user.username} ({self.get_role_display()})'


class ChatConversation(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='chat_conversations',
    )
    role = models.CharField(max_length=20, choices=AccountProfile.ROLE_CHOICES)
    title = models.CharField(max_length=160)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at', '-pk']
        indexes = [models.Index(fields=['user', 'role', '-updated_at'])]

    def __str__(self):
        return self.title


class ChatMessage(models.Model):
    ROLE_USER = 'user'
    ROLE_ASSISTANT = 'assistant'
    ROLE_CHOICES = [
        (ROLE_USER, 'User'),
        (ROLE_ASSISTANT, 'Assistant'),
    ]

    conversation = models.ForeignKey(
        ChatConversation,
        on_delete=models.CASCADE,
        related_name='messages',
    )
    role = models.CharField(max_length=12, choices=ROLE_CHOICES)
    content = models.TextField()
    is_local = models.BooleanField(
        default=False,
        help_text='Local guidance is saved but excluded from future provider context.',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at', 'pk']

    def __str__(self):
        return f'{self.get_role_display()} message in {self.conversation_id}'


class LearningQuizAttempt(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='learning_quiz_attempts',
    )
    child = models.ForeignKey(
        'children.Child',
        on_delete=models.CASCADE,
        related_name='learning_quiz_attempts',
    )
    subject = models.CharField(max_length=100)
    grade_level = models.CharField(max_length=80, blank=True)
    questions = models.JSONField(default=list)
    answers = models.JSONField(default=list, blank=True)
    score = models.PositiveSmallIntegerField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-pk']
        indexes = [models.Index(fields=['user', 'subject', '-created_at'])]

    def __str__(self):
        return f'{self.subject} quiz for user {self.user_id}'


class AuditLogQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError('Audit log entries cannot be changed.')

    def bulk_update(self, objs, fields, batch_size=None):
        raise ValidationError('Audit log entries cannot be changed.')

    def bulk_create(
        self,
        objs,
        batch_size=None,
        ignore_conflicts=False,
        update_conflicts=False,
        update_fields=None,
        unique_fields=None,
    ):
        if update_conflicts:
            raise ValidationError('Audit log entries cannot be changed.')
        return super().bulk_create(
            objs,
            batch_size=batch_size,
            ignore_conflicts=ignore_conflicts,
            update_conflicts=update_conflicts,
            update_fields=update_fields,
            unique_fields=unique_fields,
        )

    def delete(self):
        raise ValidationError('Audit log entries cannot be deleted.')


class AuditLog(models.Model):
    STATUS_SUCCESS = 'success'
    STATUS_FAILED = 'failed'

    STATUS_CHOICES = [
        (STATUS_SUCCESS, 'Success'),
        (STATUS_FAILED, 'Failed'),
    ]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    user_role = models.CharField(max_length=40, blank=True)
    action = models.CharField(max_length=80)
    module = models.CharField(max_length=80)
    record_id = models.CharField(max_length=80, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=255, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_SUCCESS)
    details = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = AuditLogQuerySet.as_manager()

    class Meta:
        ordering = ['-created_at']

    def save(self, *args, **kwargs):
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise ValidationError('Audit log entries cannot be changed.')
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError('Audit log entries cannot be deleted.')

    def __str__(self):
        return f'{self.created_at:%Y-%m-%d %H:%M} - {self.action} - {self.module}'
