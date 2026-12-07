from django.db.models import F
from django.utils import timezone
from django.urls import reverse

from sponsorships.models import Notification

from .models import SupportMessage
from .permissions import get_support_role, is_support_admin


def unread_support_message_count(user):
    if not user.is_authenticated:
        return 0

    unread_messages = SupportMessage.objects.filter(
        read_at__isnull=True,
        is_internal_note=False,
    )
    if is_support_admin(user):
        return unread_messages.filter(
            ticket__requester_id=F('sender_id'),
        ).count()

    if get_support_role(user) is None:
        return 0

    return unread_messages.filter(
        ticket__requester=user,
    ).exclude(sender=user).count()


def support_context(request):
    return {
        'support_unread_count': unread_support_message_count(request.user),
    }


def mark_support_notifications_read(user, ticket_url):
    Notification.objects.filter(
        recipient=user,
        url=ticket_url,
        read_at__isnull=True,
    ).update(read_at=timezone.now())


def mark_all_support_read(user):
    now = timezone.now()

    unread_messages = SupportMessage.objects.filter(
        read_at__isnull=True,
        is_internal_note=False,
    )
    if is_support_admin(user):
        unread_messages.filter(
            ticket__requester_id=F('sender_id'),
        ).update(read_at=now)
        Notification.objects.filter(
            recipient=user,
            read_at__isnull=True,
            url__startswith=reverse('support_admin_inbox').replace('admin/', 'admin/tickets/'),
        ).update(read_at=now)
        return

    if get_support_role(user) is None:
        return

    unread_messages.filter(
        ticket__requester=user,
    ).exclude(sender=user).update(read_at=now)
    Notification.objects.filter(
        recipient=user,
        read_at__isnull=True,
        url__startswith=reverse('support_ticket_list').rstrip('/') + '/tickets/',
    ).update(read_at=now)
