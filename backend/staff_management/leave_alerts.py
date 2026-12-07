from django.contrib.auth import get_user_model
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from accounts.models import AccountProfile
from sponsorships.models import Notification

from .coverage import assignments_for_staff
from .models import LeaveRequest, StaffCoverage


UNCOVERED_LEAVE_NOTIFICATION_TITLE = 'Approved leave needs coverage'


def sync_uncovered_leave_notifications(user=None, day=None):
    """Keep admin alerts synchronized with open responsibilities on approved leave."""
    day = day or timezone.localdate()
    coverage_url = reverse('staff_coverage')
    active_leaves = list(
        LeaveRequest.objects.filter(
            status='approved',
            end_date__gte=day,
        ).select_related('staff__user')
    )

    # Older approved leave records may predate creation of coverage rows.
    # Materialize open rows so an admin can assign a cover from Staff Coverage.
    for leave in active_leaves:
        for item in assignments_for_staff(leave.staff, leave.start_date, leave.end_date):
            coverage, created = StaffCoverage.objects.get_or_create(
                leave_request=leave,
                child=item['child'],
                role=item['role'],
                defaults={
                    'absent_staff': leave.staff,
                    'start_date': leave.start_date,
                    'end_date': leave.end_date,
                    'status': StaffCoverage.STATUS_OPEN,
                },
            )
            if not created and coverage.status == StaffCoverage.STATUS_CANCELLED:
                coverage.absent_staff = leave.staff
                coverage.cover_staff = None
                coverage.start_date = leave.start_date
                coverage.end_date = leave.end_date
                coverage.status = StaffCoverage.STATUS_OPEN
                coverage.assigned_by = None
                coverage.save(update_fields=[
                    'absent_staff',
                    'cover_staff',
                    'start_date',
                    'end_date',
                    'status',
                    'assigned_by',
                    'updated_at',
                ])
                created = True
            if created and item['role'] == StaffCoverage.ROLE_CARETAKER:
                from sponsorships.care_contacts import notify_sponsors_of_caretaker_coverage

                notify_sponsors_of_caretaker_coverage(coverage, 'leave_approved')

    gaps = []
    active_urls = set()
    for leave in active_leaves:
        uncovered_count = StaffCoverage.objects.filter(
            leave_request=leave,
            status=StaffCoverage.STATUS_OPEN,
        ).count()
        if not uncovered_count:
            continue
        alert_url = f'{coverage_url}?leave_request={leave.pk}'
        active_urls.add(alert_url)
        staff_name = (
            leave.staff.user.get_full_name().strip()
            if leave.staff.user_id else ''
        ) or leave.staff.staff_id
        body = (
            f'{staff_name} has {uncovered_count} uncovered responsibility task(s) '
            f'during approved leave from {leave.start_date:%b %d, %Y} to '
            f'{leave.end_date:%b %d, %Y}. Assign coverage; this alert clears when all tasks are covered.'
        )
        gaps.append({
            'leave': leave,
            'uncovered_count': uncovered_count,
            'notification_url': alert_url,
        })

    User = get_user_model()
    if user is not None:
        profile = getattr(user, 'account_profile', None)
        if not (user.is_superuser or (
            profile and profile.role == AccountProfile.ROLE_ADMIN
        )):
            return {'gaps': gaps, 'notification_ids': set()}
    administrators = User.objects.filter(is_active=True).filter(
        Q(is_superuser=True)
        | Q(account_profile__role=AccountProfile.ROLE_ADMIN)
    ).distinct()

    active_notification_ids = set()
    now = timezone.now()
    for administrator in administrators:
        for gap in gaps:
            leave = gap['leave']
            staff_name = (
                leave.staff.user.get_full_name().strip()
                if leave.staff.user_id else ''
            ) or leave.staff.staff_id
            body = (
                f'{staff_name} has {gap["uncovered_count"]} uncovered responsibility task(s) '
                f'during approved leave from {leave.start_date:%b %d, %Y} to '
                f'{leave.end_date:%b %d, %Y}. Assign coverage; this alert clears when all tasks are covered.'
            )
            notification, created = Notification.objects.get_or_create(
                recipient=administrator,
                title=UNCOVERED_LEAVE_NOTIFICATION_TITLE,
                url=gap['notification_url'],
                defaults={
                    'body': body,
                    'portal_role': AccountProfile.ROLE_ADMIN,
                },
            )
            update_fields = []
            if notification.body != body:
                notification.body = body
                update_fields.append('body')
            if notification.read_at is not None:
                notification.read_at = None
                update_fields.append('read_at')
            if notification.portal_role != AccountProfile.ROLE_ADMIN:
                notification.portal_role = AccountProfile.ROLE_ADMIN
                update_fields.append('portal_role')
            if update_fields:
                notification.save(update_fields=update_fields)
            active_notification_ids.add(notification.pk)

        stale_notifications = Notification.objects.filter(
            recipient=administrator,
            title=UNCOVERED_LEAVE_NOTIFICATION_TITLE,
            url__startswith=f'{coverage_url}?leave_request=',
            read_at__isnull=True,
        )
        if active_urls:
            stale_notifications = stale_notifications.exclude(url__in=active_urls)
        stale_notifications.update(read_at=now)

    if user is not None:
        active_notification_ids = set(Notification.objects.filter(
            recipient=user,
            title=UNCOVERED_LEAVE_NOTIFICATION_TITLE,
            url__in=active_urls,
            read_at__isnull=True,
        ).values_list('pk', flat=True))
    return {'gaps': gaps, 'notification_ids': active_notification_ids}
