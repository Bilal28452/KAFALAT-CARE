import re
from urllib.parse import urlsplit

from accounts.models import AccountProfile
from payments.models import Payment
from staff_management.access import is_caretaker
from staff_management.coverage import children_for_staff
from staff_management.models import StaffCoverage, StaffMember

from .models import Notification, SponsorshipMessage


PORTAL_NOTIFICATION_PREFIXES = {
    AccountProfile.ROLE_ADMIN: (
        '/accounts/users/',
        '/donations/',
        '/support/admin/',
        '/staff/admin/',
        '/children/risk-scoring/pending/',
        '/sponsorships/ai/',
        '/sponsorships/create/',
    ),
    AccountProfile.ROLE_SPONSOR: ('/accounts/sponsor/',),
    AccountProfile.ROLE_DONOR: ('/accounts/donor/',),
    AccountProfile.ROLE_CHILD: ('/accounts/child/',),
    AccountProfile.ROLE_STAFF: (
        '/staff/teacher/',
        '/staff/doctor/',
        '/staff/caretaker/',
        '/staff/attendance/mine/',
        '/staff/my-card/',
        '/staff/payroll/',
    ),
}


def _portal_role_from_url(url):
    path = urlsplit(url).path
    if path.startswith(PORTAL_NOTIFICATION_PREFIXES[AccountProfile.ROLE_ADMIN]):
        return AccountProfile.ROLE_ADMIN
    if re.fullmatch(r'/children/risk-scoring/clinical/\d+/', path):
        return AccountProfile.ROLE_STAFF
    if re.fullmatch(r'/children/\d+/risk-assessment/?', path):
        return AccountProfile.ROLE_STAFF
    if re.match(r'^/sponsorships/\d+(?:/|$)', path):
        return AccountProfile.ROLE_ADMIN
    for role, prefixes in PORTAL_NOTIFICATION_PREFIXES.items():
        if role != AccountProfile.ROLE_ADMIN and path.startswith(prefixes):
            return role
    return ''


def notification_portal_role(user, url=''):
    target_role = _portal_role_from_url(url)
    if target_role:
        return target_role
    profile = getattr(user, 'account_profile', None)
    if profile:
        return profile.role
    return AccountProfile.ROLE_ADMIN if user.is_superuser else ''


def notifications_for(user):
    role = notification_portal_role(user)
    if not role:
        return Notification.objects.none()
    notifications = Notification.objects.filter(
        recipient=user,
        portal_role=role,
    )
    for target_role, prefixes in PORTAL_NOTIFICATION_PREFIXES.items():
        if role != target_role:
            for prefix in prefixes:
                notifications = notifications.exclude(url__startswith=prefix)
    if role != AccountProfile.ROLE_ADMIN:
        notifications = notifications.exclude(
            url__regex=r'^/sponsorships/[0-9]+(?:/|$)',
        )
    return notifications


def unread_messages_for(user):
    profile = getattr(user, 'account_profile', None)
    if not profile:
        return SponsorshipMessage.objects.none()

    messages = SponsorshipMessage.objects.filter(
        conversation__sponsorship__status='active',
        read_at__isnull=True,
    ).exclude(sender=user)

    if profile.role == AccountProfile.ROLE_SPONSOR:
        return messages.filter(
            conversation__sponsorship__sponsor=user,
            conversation__sponsorship__payment_transactions__status=Payment.STATUS_PAID,
        ).distinct()
    if profile.role == AccountProfile.ROLE_STAFF:
        staff_member = StaffMember.objects.filter(
            user=user,
            employment_status='active',
        ).first()
        if staff_member is None or not is_caretaker(staff_member):
            return SponsorshipMessage.objects.none()
        return messages.filter(
            conversation__staff=staff_member,
            conversation__sponsorship__child__in=children_for_staff(
                staff_member,
                StaffCoverage.ROLE_CARETAKER,
            ),
        ).distinct()
    return SponsorshipMessage.objects.none()


def communication_badges(user):
    if not user.is_authenticated:
        return {
            'unread_notification_count': 0,
            'unread_message_count': 0,
        }

    return {
        'unread_notification_count': notifications_for(user).filter(
            read_at__isnull=True,
        ).count(),
        'unread_message_count': unread_messages_for(user).count(),
    }


def communication_activity(user):
    notifications = notifications_for(user).filter(
        read_at__isnull=True,
    )[:5]
    messages = unread_messages_for(user).select_related(
        'sender',
        'conversation__sponsorship__child',
        'conversation__staff__user',
    ).order_by('-created_at')[:5]
    return {
        'dashboard_notifications': notifications,
        'dashboard_messages': messages,
    }
