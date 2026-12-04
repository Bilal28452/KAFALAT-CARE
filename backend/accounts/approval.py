from django.contrib.auth import get_user_model
from django.db.models import Q
from django.urls import reverse

from .models import AccountProfile


ACCOUNT_APPROVAL_PENDING_MESSAGE = (
    'Your account is waiting for administrator approval. '
    'You can sign in after it has been approved.'
)


def account_login_url(role):
    if role == AccountProfile.ROLE_SPONSOR:
        return reverse('sponsor_login')
    if role == AccountProfile.ROLE_CHILD:
        return reverse('child_portal_login')
    return f"{reverse('admin_login')}?role={role}"


def notify_admins_of_account_request(user):
    profile = AccountProfile.objects.filter(user=user).first()
    if profile is None:
        return

    User = get_user_model()
    administrators = User.objects.filter(is_active=True).filter(
        Q(is_superuser=True) | Q(account_profile__role=AccountProfile.ROLE_ADMIN)
    )
    if not administrators.exists():
        return

    from sponsorships.notifications import notify_users

    name = user.get_full_name() or user.get_username()
    role = profile.get_role_display().lower()
    notify_users(
        administrators,
        'Account approval requested',
        f'{name} requested an account with the {role} role. Review it in User Management.',
        f"{reverse('user_list')}?status=inactive",
        send_email=False,
    )
