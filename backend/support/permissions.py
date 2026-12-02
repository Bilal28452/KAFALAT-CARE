from django.contrib.auth import get_user_model
from django.db.models import Q

from accounts.models import AccountProfile
from accounts.views.auth_views import is_admin_user
from staff_management.access import (
    get_active_staff_member,
    is_caretaker,
    is_doctor,
    is_teacher,
)


def get_support_role(user):
    if not user.is_authenticated:
        return None

    profile = getattr(user, 'account_profile', None)
    if profile is None:
        return None
    if profile.role in {AccountProfile.ROLE_DONOR, AccountProfile.ROLE_SPONSOR}:
        return profile.role
    if profile.role != AccountProfile.ROLE_STAFF:
        return None

    staff_member = get_active_staff_member(user)
    if is_teacher(staff_member):
        return 'teacher'
    if is_doctor(staff_member):
        return 'doctor'
    if is_caretaker(staff_member):
        return 'caretaker'
    return None


def is_support_admin(user):
    return user.is_authenticated and is_admin_user(user)


def admin_user_queryset():
    user_model = get_user_model()
    return user_model.objects.filter(
        Q(is_superuser=True) | Q(account_profile__role=AccountProfile.ROLE_ADMIN),
        is_active=True,
    ).distinct().order_by('username')


def get_admin_users():
    return list(admin_user_queryset())
