from django.db.models import F
from django.utils import timezone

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
