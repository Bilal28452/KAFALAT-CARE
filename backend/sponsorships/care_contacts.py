from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from accounts.models import AccountProfile
from payments.models import Payment
from staff_management.access import is_caretaker
from staff_management.coverage import active_coverage_for_child, is_staff_unavailable
from staff_management.models import StaffCoverage, StaffMember

from .models import Notification, Sponsorship
from .notifications import notify_users


def primary_caretaker_for_sponsorship(sponsorship):
    assigned_staff = sponsorship.assigned_staff
    if assigned_staff and is_caretaker(assigned_staff):
        return assigned_staff

    if not sponsorship.child_id:
        return None

    return sponsorship.child.caretakers.filter(
        Q(position__icontains='caretaker')
        | Q(position__icontains='care taker')
        | Q(position__icontains='caregiver')
    ).select_related('user').order_by('staff_id').first()


def caretaker_contact_for_sponsorship(sponsorship, day=None):
    day = day or timezone.localdate()
    if not sponsorship.child_id:
        return {
            'staff': None,
            'permanent_staff': None,
            'coverage': None,
            'is_temporary': False,
            'on_leave': False,
        }
    absent_staff = primary_caretaker_for_sponsorship(sponsorship)
    if absent_staff is None:
        return {
            'staff': None,
            'permanent_staff': None,
            'coverage': None,
            'is_temporary': False,
            'on_leave': False,
        }

    coverage = active_coverage_for_child(
        absent_staff,
        sponsorship.child,
        StaffCoverage.ROLE_CARETAKER,
        day,
    )
    if (
        coverage
        and is_caretaker(coverage.cover_staff)
        and coverage.cover_staff.employment_status == 'active'
        and coverage.cover_staff.user_id
        and coverage.cover_staff.user.is_active
    ):
        return {
            'staff': coverage.cover_staff,
            'permanent_staff': absent_staff,
            'coverage': coverage,
            'is_temporary': True,
            'on_leave': True,
        }

    staff_is_active = (
        absent_staff.employment_status == 'active'
        and absent_staff.user_id
        and absent_staff.user.is_active
    )
    on_leave = is_staff_unavailable(absent_staff, day)
    if on_leave:
        coverage = StaffCoverage.objects.filter(
            absent_staff=absent_staff,
            child=sponsorship.child,
            role=StaffCoverage.ROLE_CARETAKER,
            status=StaffCoverage.STATUS_OPEN,
            start_date__lte=day,
            end_date__gte=day,
        ).first()
    return {
        'staff': absent_staff if staff_is_active and not on_leave else None,
        'permanent_staff': absent_staff,
        'coverage': coverage,
        'is_temporary': False,
        'on_leave': on_leave,
    }


def _sponsorships_for_caretaker_coverage(coverage):
    return Sponsorship.objects.filter(
        child_id=coverage.child_id,
        sponsor__is_active=True,
        status='active',
        payment_transactions__status=Payment.STATUS_PAID,
    ).select_related(
        'sponsor',
        'assigned_staff__user',
        'child',
    ).distinct()


def notify_sponsors_of_caretaker_coverage(coverage, event):
    if coverage.role != StaffCoverage.ROLE_CARETAKER:
        return

    title_by_event = {
        'leave_approved': 'Caretaker leave update',
        'cover_assigned': 'Temporary caretaker assigned',
        'cover_updated': 'Temporary caretaker updated',
        'returned': 'Your regular caretaker has returned',
    }
    title = title_by_event.get(event)
    if not title:
        raise ValueError(f'Unsupported caretaker coverage notification event: {event}')

    absent_name = coverage.absent_staff.full_name
    if event == 'returned':
        body = (
            f"{absent_name} has returned from leave and is again your child's regular caretaker."
        )
    elif coverage.status == StaffCoverage.STATUS_ASSIGNED and coverage.cover_staff_id:
        body = (
            f'{absent_name} is away from {coverage.start_date:%b %d, %Y} to '
            f'{coverage.end_date:%b %d, %Y}. {coverage.cover_staff.full_name} is the '
            'temporary caretaker and can be messaged from your child profile.'
        )
    else:
        body = (
            f'{absent_name} is away from {coverage.start_date:%b %d, %Y} to '
            f'{coverage.end_date:%b %d, %Y}. A temporary caretaker has not been assigned yet; '
            'contact the care team administrator for help.'
        )

    child_url = reverse('sponsor_child_detail', kwargs={'pk': coverage.child_id})
    for sponsorship in _sponsorships_for_caretaker_coverage(coverage):
        if primary_caretaker_for_sponsorship(sponsorship) != coverage.absent_staff:
            continue
        url = child_url
        if event == 'returned':
            url = f'{child_url}?coverage_returned={coverage.pk}'
        notify_users(
            [sponsorship.sponsor],
            title,
            body,
            url,
        )


def sync_completed_caretaker_coverage_notifications(sponsor):
    today = timezone.localdate()
    sponsorships = Sponsorship.objects.filter(
        sponsor=sponsor,
        status='active',
        child__isnull=False,
        payment_transactions__status=Payment.STATUS_PAID,
    ).select_related(
        'assigned_staff__user',
        'child',
    ).distinct()

    for sponsorship in sponsorships:
        primary_caretaker = primary_caretaker_for_sponsorship(sponsorship)
        if primary_caretaker is None:
            continue
        current_contact = caretaker_contact_for_sponsorship(sponsorship, today)
        if current_contact['staff'] != primary_caretaker:
            continue

        coverages = StaffCoverage.objects.filter(
            child_id=sponsorship.child_id,
            absent_staff=primary_caretaker,
            role=StaffCoverage.ROLE_CARETAKER,
            status__in=(StaffCoverage.STATUS_ASSIGNED, StaffCoverage.STATUS_OPEN),
            end_date__lt=today,
        ).filter(
            Q(leave_request__status='approved')
            | Q(staff_attendance__status='leave')
        )
        for coverage in coverages:
            url = (
                f"{reverse('sponsor_child_detail', kwargs={'pk': sponsorship.child_id})}"
                f'?coverage_returned={coverage.pk}'
            )
            Notification.objects.get_or_create(
                recipient=sponsor,
                title='Your regular caretaker has returned',
                url=url,
                defaults={
                    'body': (
                        f"{primary_caretaker.full_name} has returned from leave and is again "
                        "your child's regular caretaker."
                    ),
                    'portal_role': AccountProfile.ROLE_SPONSOR,
                },
            )
