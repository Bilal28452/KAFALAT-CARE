from django.contrib.auth import get_user_model
from django.db.models.signals import post_save
from django.dispatch import receiver

from allauth.account.signals import user_logged_in, user_signed_up

from .approval import notify_admins_of_account_request
from .models import AccountProfile, KCUserIdentifier


@receiver(post_save, sender=get_user_model())
def assign_kc_identifier_to_new_user(sender, instance, created, raw=False, **kwargs):
    if created and not raw:
        KCUserIdentifier.objects.create(user=instance)


@receiver(user_signed_up)
def create_account_profile_for_social_user(request, user, sociallogin=None, **kwargs):
    AccountProfile.objects.get_or_create(
        user=user,
        defaults={
            'role': AccountProfile.ROLE_DONOR,
        },
    )
    if user.is_active:
        user.is_active = False
        user.save(update_fields=['is_active'])
    notify_admins_of_account_request(user)


@receiver(user_logged_in)
def ensure_account_profile_exists(request, user, **kwargs):
    if not hasattr(user, 'account_profile'):
        AccountProfile.objects.create(user=user, role=AccountProfile.ROLE_DONOR)
