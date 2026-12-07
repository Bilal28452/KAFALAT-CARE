from django.db.models import Q
from django.utils import timezone

from children.models import Child, EducationRecord
from .access import is_caretaker, is_doctor, is_teacher
from .models import CareIncident, LeaveRequest, StaffAttendance, StaffCoverage, StaffMember


ROLE_LABELS = {
    StaffCoverage.ROLE_CARETAKER: 'Caretaker',
    StaffCoverage.ROLE_DOCTOR: 'Doctor',
    StaffCoverage.ROLE_TEACHER: 'Teacher',
}
DEFAULT_CHILD_CAPACITIES = {
    StaffCoverage.ROLE_CARETAKER: 5,
    StaffCoverage.ROLE_DOCTOR: 5,
}


def role_matches_staff(staff_member, role):
    return {
        StaffCoverage.ROLE_CARETAKER: is_caretaker,
        StaffCoverage.ROLE_DOCTOR: is_doctor,
        StaffCoverage.ROLE_TEACHER: is_teacher,
    }[role](staff_member)


def is_staff_unavailable(staff_member, day=None):
    day = day or timezone.localdate()
    return (
        LeaveRequest.objects.filter(
            staff=staff_member,
            status='approved',
            start_date__lte=day,
            end_date__gte=day,
        ).exists()
        or StaffAttendance.objects.filter(
            staff=staff_member,
            date=day,
            status='leave',
        ).exists()
    )


def staff_is_eligible(staff_member, role, start_date, end_date, absent_staff=None):
    if (
        staff_member.employment_status != 'active'
        or not staff_member.user_id
        or not staff_member.user.is_active
        or staff_member == absent_staff
        or not role_matches_staff(staff_member, role)
    ):
        return False
    has_leave_overlap = LeaveRequest.objects.filter(
        staff=staff_member,
        status__in=('pending', 'approved'),
        start_date__lte=end_date,
        end_date__gte=start_date,
    ).exists()
    has_attendance_leave = StaffAttendance.objects.filter(
        staff=staff_member,
        status='leave',
        date__range=(start_date, end_date),
    ).exists()
    return not has_leave_overlap and not has_attendance_leave


def eligible_cover_staff(role, start_date, end_date, absent_staff=None):
    candidates = StaffMember.objects.filter(
        employment_status='active',
        user__is_active=True,
        user__account_profile__role='staff',
    ).select_related('user').order_by('staff_id')
    return [
        candidate
        for candidate in candidates
        if staff_is_eligible(candidate, role, start_date, end_date, absent_staff)
    ]


def assigned_children_for_role(staff_member, role):
    children = Child.objects.all()
    if role == StaffCoverage.ROLE_CARETAKER:
        return children.filter(caretakers=staff_member)
    if role == StaffCoverage.ROLE_DOCTOR:
        return children.filter(
            Q(doctors=staff_member) | Q(primary_doctor=staff_member),
        ).distinct()
    if role == StaffCoverage.ROLE_TEACHER:
        return children.filter(education_record__class_teacher=staff_member)
    raise ValueError(f'Unsupported staff coverage role: {role}')


def staff_child_capacity(staff_member, role):
    if staff_member.max_child_assignments is not None:
        return staff_member.max_child_assignments
    return DEFAULT_CHILD_CAPACITIES.get(role)


def staff_child_capacity_status(staff_member, role):
    assigned_count = assigned_children_for_role(staff_member, role).distinct().count()
    capacity = staff_child_capacity(staff_member, role)
    return {
        'assigned_count': assigned_count,
        'capacity': capacity,
        'remaining': max(0, capacity - assigned_count) if capacity is not None else None,
        'configured': capacity is not None,
        'unit': 'students' if role == StaffCoverage.ROLE_TEACHER else 'children',
        'over_capacity': capacity is not None and assigned_count > capacity,
    }


def staff_assignment_option_labels(staff_members, role):
    staff_members = list(staff_members)
    staff_ids = [staff.pk for staff in staff_members]
    child_ids_by_staff = {staff_id: set() for staff_id in staff_ids}

    if role == StaffCoverage.ROLE_CARETAKER:
        assignments = Child.objects.filter(
            caretakers__pk__in=staff_ids,
        ).values_list('caretakers__pk', 'pk').distinct()
        for staff_id, child_id in assignments:
            child_ids_by_staff[staff_id].add(child_id)
    elif role == StaffCoverage.ROLE_DOCTOR:
        doctor_assignments = Child.objects.filter(
            doctors__pk__in=staff_ids,
        ).values_list('doctors__pk', 'pk').distinct()
        primary_assignments = Child.objects.filter(
            primary_doctor_id__in=staff_ids,
        ).values_list('primary_doctor_id', 'pk').distinct()
        for staff_id, child_id in list(doctor_assignments) + list(primary_assignments):
            child_ids_by_staff[staff_id].add(child_id)
    elif role == StaffCoverage.ROLE_TEACHER:
        assignments = Child.objects.filter(
            education_record__class_teacher_id__in=staff_ids,
        ).values_list('education_record__class_teacher_id', 'pk').distinct()
        for staff_id, child_id in assignments:
            child_ids_by_staff[staff_id].add(child_id)
    else:
        raise ValueError(f'Unsupported staff coverage role: {role}')

    labels = {}
    unit = 'students' if role == StaffCoverage.ROLE_TEACHER else 'children'
    for staff in staff_members:
        assigned_count = len(child_ids_by_staff[staff.pk])
        capacity = staff_child_capacity(staff, role)
        load = (
            f'{assigned_count}/{capacity} {unit}'
            if capacity is not None
            else f'{assigned_count} assigned; capacity not set'
        )
        labels[staff.pk] = f'{staff} ({load})'
    return labels


def child_assignment_capacity_error(
    staff_member,
    role,
    *,
    child_id=None,
    already_assigned=False,
):
    if already_assigned:
        return None

    capacity = staff_child_capacity(staff_member, role)
    if capacity is None:
        return (
            f'{staff_member.staff_id} has no student capacity set. '
            "Ask an administrator to set this teacher's class-size capacity."
        )

    children = assigned_children_for_role(staff_member, role)
    if child_id is not None:
        children = children.exclude(pk=child_id)
    assigned_count = children.distinct().count()
    if assigned_count >= capacity:
        unit = 'students' if role == StaffCoverage.ROLE_TEACHER else 'children'
        return (
            f'{staff_member.staff_id} is at capacity ({assigned_count}/{capacity} {unit}). '
            'Choose another staff member or ask an administrator to increase the limit.'
        )
    return None


def assignments_for_staff(staff_member, start_date=None, end_date=None):
    assignments = {}
    for role in ROLE_LABELS:
        for child in assigned_children_for_role(staff_member, role).order_by('full_name'):
            assignments[(role, child.pk)] = {
                'role': role,
                'role_label': ROLE_LABELS[role],
                'child': child,
            }

    if start_date and end_date:
        existing_coverages = StaffCoverage.objects.filter(
            cover_staff=staff_member,
            status=StaffCoverage.STATUS_ASSIGNED,
            start_date__lte=end_date,
            end_date__gte=start_date,
        ).filter(
            Q(leave_request__status='approved')
            | Q(staff_attendance__status='leave')
        ).select_related('child')
        for coverage in existing_coverages:
            assignments[(coverage.role, coverage.child_id)] = {
                'role': coverage.role,
                'role_label': ROLE_LABELS[coverage.role],
                'child': coverage.child,
            }

    return sorted(
        assignments.values(),
        key=lambda item: (item['role_label'], item['child'].full_name),
    )


def _temporary_child_ids(staff_member, role, day):
    return StaffCoverage.objects.filter(
        cover_staff=staff_member,
        role=role,
        status=StaffCoverage.STATUS_ASSIGNED,
        start_date__lte=day,
        end_date__gte=day,
    ).filter(
        Q(leave_request__status='approved')
        | Q(staff_attendance__status='leave')
    ).values_list('child_id', flat=True)


def children_for_staff(staff_member, role, day=None):
    day = day or timezone.localdate()
    if is_staff_unavailable(staff_member, day):
        return Child.objects.none()
    return Child.objects.filter(
        Q(pk__in=assigned_children_for_role(staff_member, role).values('pk'))
        | Q(pk__in=_temporary_child_ids(staff_member, role, day))
    ).distinct()


def coverage_child_ids_for_staff(staff_member, role, day=None):
    day = day or timezone.localdate()
    if is_staff_unavailable(staff_member, day):
        return set()
    return set(_temporary_child_ids(staff_member, role, day))


def active_coverage_for_child(absent_staff, child, role, day=None):
    day = day or timezone.localdate()
    coverage = StaffCoverage.objects.filter(
        absent_staff=absent_staff,
        child=child,
        role=role,
        status=StaffCoverage.STATUS_ASSIGNED,
        start_date__lte=day,
        end_date__gte=day,
        cover_staff__employment_status='active',
        cover_staff__user__is_active=True,
    ).filter(
        Q(leave_request__status='approved')
        | Q(staff_attendance__status='leave')
    ).select_related('cover_staff__user').first()
    if coverage and not is_staff_unavailable(coverage.cover_staff, day):
        return coverage
    return None


def doctor_incidents_for_staff(staff_member, day=None):
    day = day or timezone.localdate()
    incident_filter = Q(pk__in=[])
    if not is_staff_unavailable(staff_member, day):
        incident_filter |= Q(assigned_doctor=staff_member)
    coverages = StaffCoverage.objects.filter(
        cover_staff=staff_member,
        role=StaffCoverage.ROLE_DOCTOR,
        status=StaffCoverage.STATUS_ASSIGNED,
        start_date__lte=day,
        end_date__gte=day,
        cover_staff__employment_status='active',
        cover_staff__user__is_active=True,
    ).filter(
        Q(leave_request__status='approved')
        | Q(staff_attendance__status='leave')
    ).values_list('absent_staff_id', 'child_id')
    if not is_staff_unavailable(staff_member, day):
        for absent_staff_id, child_id in coverages:
            incident_filter |= Q(
                assigned_doctor_id=absent_staff_id,
                child_id=child_id,
            )
    return CareIncident.objects.filter(incident_filter).distinct()


def doctor_can_review_incident(staff_member, incident, day=None):
    day = day or timezone.localdate()
    if is_staff_unavailable(staff_member, day):
        return False
    if incident.assigned_doctor_id == staff_member.pk:
        return True
    return StaffCoverage.objects.filter(
        absent_staff_id=incident.assigned_doctor_id,
        cover_staff=staff_member,
        child_id=incident.child_id,
        role=StaffCoverage.ROLE_DOCTOR,
        status=StaffCoverage.STATUS_ASSIGNED,
        start_date__lte=day,
        end_date__gte=day,
    ).filter(
        Q(leave_request__status='approved')
        | Q(staff_attendance__status='leave')
    ).exists()


def education_records_for_teacher(staff_member, day=None):
    return EducationRecord.objects.filter(
        child__in=children_for_staff(staff_member, StaffCoverage.ROLE_TEACHER, day),
    ).select_related('child', 'class_teacher__user')


def sync_emergency_coverage(attendance, actor):
    if attendance.status != 'leave':
        existing_coverages = list(StaffCoverage.objects.filter(
            staff_attendance=attendance,
        ).exclude(status=StaffCoverage.STATUS_CANCELLED).select_related(
            'absent_staff',
            'child',
            'cover_staff',
        ))
        StaffCoverage.objects.filter(
            pk__in=[coverage.pk for coverage in existing_coverages],
        ).update(
            status=StaffCoverage.STATUS_CANCELLED,
            assigned_by=actor,
            updated_at=timezone.now(),
        )
        from sponsorships.care_contacts import notify_sponsors_of_caretaker_coverage

        for coverage in existing_coverages:
            if coverage.role == StaffCoverage.ROLE_CARETAKER:
                coverage.status = StaffCoverage.STATUS_CANCELLED
                notify_sponsors_of_caretaker_coverage(coverage, 'returned')
        return len(existing_coverages)

    if LeaveRequest.objects.filter(
        staff=attendance.staff,
        status='approved',
        start_date__lte=attendance.date,
        end_date__gte=attendance.date,
    ).exists():
        return 0

    assignments = assignments_for_staff(
        attendance.staff,
        attendance.date,
        attendance.date,
    )
    for assignment in assignments:
        coverage, created = StaffCoverage.objects.get_or_create(
            staff_attendance=attendance,
            child=assignment['child'],
            role=assignment['role'],
            defaults={
                'absent_staff': attendance.staff,
                'start_date': attendance.date,
                'end_date': attendance.date,
                'status': StaffCoverage.STATUS_OPEN,
                'assigned_by': actor,
            },
        )
        if not created and coverage.status == StaffCoverage.STATUS_CANCELLED:
            coverage.cover_staff = None
            coverage.status = StaffCoverage.STATUS_OPEN
            coverage.override_reason = ''
            coverage.assigned_by = actor
            coverage.save(update_fields=[
                'cover_staff',
                'status',
                'override_reason',
                'assigned_by',
                'updated_at',
            ])
            created = True
        if created and coverage.role == StaffCoverage.ROLE_CARETAKER:
            from sponsorships.care_contacts import notify_sponsors_of_caretaker_coverage

            notify_sponsors_of_caretaker_coverage(coverage, 'leave_approved')
    return StaffCoverage.objects.filter(
        staff_attendance=attendance,
        status=StaffCoverage.STATUS_OPEN,
    ).count()
