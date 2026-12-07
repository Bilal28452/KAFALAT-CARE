import requests
from django.conf import settings
from django.db.models import Count, Q

from accounts.models import AccountProfile
from children.models import Child
from staff_management.coverage import child_assignment_capacity_error
from staff_management.models import StaffCoverage, StaffMember


class StaffAssignmentError(Exception):
    pass


def select_sponsor_contact(sponsorship, child):
    caretaker_positions = (
        Q(position__icontains='caretaker')
        | Q(position__icontains='care taker')
        | Q(position__icontains='caregiver')
    )
    candidates = list(
        StaffMember.objects.filter(
            caretaker_positions,
            employment_status='active',
            user__isnull=False,
            user__account_profile__role=AccountProfile.ROLE_STAFF,
        ).annotate(
            assigned_children_count=Count('cared_children', distinct=True),
        ).select_related('user').order_by('staff_id')
    )
    if not candidates:
        raise StaffAssignmentError('Add at least one active caretaker before approving a sponsorship match.')

    assigned_to_child_ids = set(child.caretakers.values_list('pk', flat=True))
    eligible_candidates = [
        staff for staff in candidates
        if child_assignment_capacity_error(
            staff,
            StaffCoverage.ROLE_CARETAKER,
            child_id=child.pk,
            already_assigned=staff.pk in assigned_to_child_ids,
        ) is None
    ]
    if not eligible_candidates:
        raise StaffAssignmentError(
            'All active caretakers are at their child capacity. Increase a caretaker capacity '
            'or assign another caretaker before approving this match.'
        )

    payload = {
        'candidates': [
            {
                'staff_id': staff.pk,
                'active': staff.employment_status == 'active',
                'qualified': True,
                'assigned_to_child': staff.pk in assigned_to_child_ids,
                'is_current_contact': sponsorship.assigned_staff_id == staff.pk,
                'assigned_children_count': staff.assigned_children_count,
            }
            for staff in eligible_candidates
        ],
    }
    headers = {}
    if settings.AI_SERVICE_API_KEY:
        headers['X-API-Key'] = settings.AI_SERVICE_API_KEY
    try:
        response = requests.post(
            f"{settings.AI_SERVICE_URL.rstrip('/')}/staff/assign-sponsor-contact",
            json=payload,
            headers=headers,
            timeout=(5, 20),
        )
        response.raise_for_status()
        result = response.json()
    except requests.Timeout as exc:
        raise StaffAssignmentError('The staff assignment service took too long to respond. Try again.') from exc
    except requests.ConnectionError as exc:
        raise StaffAssignmentError('The AI service is not reachable, so the sponsor contact was not assigned.') from exc
    except requests.RequestException as exc:
        detail = ''
        if exc.response is not None:
            try:
                detail = exc.response.json().get('message', '')
            except ValueError:
                detail = ''
        raise StaffAssignmentError(detail or 'A sponsor contact could not be assigned.') from exc
    except ValueError as exc:
        raise StaffAssignmentError('The staff assignment service returned an invalid response.') from exc

    if not isinstance(result, dict):
        raise StaffAssignmentError('The staff assignment service returned an invalid response.')

    selected_id = result.get('staff_id')
    if isinstance(selected_id, bool) or not isinstance(selected_id, int):
        raise StaffAssignmentError('The staff assignment service selected an unavailable staff member.')
    selected = next((staff for staff in eligible_candidates if staff.pk == selected_id), None)
    if selected is None:
        raise StaffAssignmentError('The staff assignment service selected an unavailable staff member.')
    return selected, result


def attach_sponsor_contact_to_child(child, staff_member):
    if not child.caretakers.filter(pk=staff_member.pk).exists():
        capacity_error = child_assignment_capacity_error(
            staff_member,
            StaffCoverage.ROLE_CARETAKER,
            child_id=child.pk,
        )
        if capacity_error:
            raise StaffAssignmentError(capacity_error)
        child.caretakers.add(staff_member)
