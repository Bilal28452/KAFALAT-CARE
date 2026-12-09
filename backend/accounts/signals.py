
from django.dispatch import receiver
from django.contrib.auth.signals import user_logged_in as django_user_logged_in

from allauth.account.signals import user_logged_in, user_signed_up

from .approval import notify_admins_of_account_request
from .dashboard import audit_role_label, record_audit_log
from .models import AccountProfile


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
    request.session.pop('kafalat_social_signup_role', None)
    if not hasattr(user, 'account_profile'):
        AccountProfile.objects.create(user=user, role=AccountProfile.ROLE_DONOR)


@receiver(django_user_logged_in, dispatch_uid='accounts.audit_successful_login')
def audit_successful_login(sender, request, user, **kwargs):
    if request is None or not hasattr(request, 'user'):
        return

    role_name = audit_role_label(user) or 'Unknown'
    record_audit_log(
        request,
        action='LOGIN',
        module='Authentication',
        details=f'Successful sign-in to the {role_name} portal.',
    )
