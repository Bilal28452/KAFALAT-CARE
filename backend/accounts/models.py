from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from core.models import KCIdentifiedModel
from .cnic import CNIC_REQUIRED_ROLES, normalize_cnic


class AccountProfile(KCIdentifiedModel):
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


class AuditLog(KCIdentifiedModel):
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


class KCUserIdentifier(KCIdentifiedModel):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='kc_identifier_record',
    )

    class Meta:
        verbose_name = 'User KC identifier'
        verbose_name_plural = 'User KC identifiers'
