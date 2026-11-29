class StaffAssignmentError(ValueError):
    pass


def select_sponsor_contact(payload):
    if not isinstance(payload, dict):
        raise StaffAssignmentError('Request body must be a JSON object')
    candidates = payload.get('candidates')
    if not isinstance(candidates, list):
        raise StaffAssignmentError("'candidates' must be a list")

    eligible = []
    seen_ids = set()
    for index, candidate in enumerate(candidates):
        if not isinstance(candidate, dict):
            raise StaffAssignmentError(f'candidates[{index}] must be an object')
        staff_id = candidate.get('staff_id')
        if isinstance(staff_id, bool) or not isinstance(staff_id, int) or staff_id <= 0:
            raise StaffAssignmentError(f'candidates[{index}].staff_id must be a positive integer')
        if staff_id in seen_ids:
            raise StaffAssignmentError(f'candidates[{index}].staff_id is duplicated')
        seen_ids.add(staff_id)

        count = candidate.get('assigned_children_count', 0)
        if isinstance(count, bool) or not isinstance(count, int) or count < 0:
            raise StaffAssignmentError(f'candidates[{index}].assigned_children_count must be a non-negative integer')

        if candidate.get('active') and candidate.get('qualified'):
            eligible.append({
                'staff_id': staff_id,
                'assigned_children_count': count,
                'assigned_to_child': bool(candidate.get('assigned_to_child')),
                'is_current_contact': bool(candidate.get('is_current_contact')),
            })

    if not eligible:
        raise StaffAssignmentError('No active qualified staff member is available for this child.')

    current_contact = [staff for staff in eligible if staff['is_current_contact']]
    if current_contact:
        chosen = min(current_contact, key=lambda staff: (staff['assigned_children_count'], staff['staff_id']))
        basis = 'existing_sponsorship_contact'
        reason = 'Kept the active staff contact already assigned to this sponsorship.'
    else:
        child_staff = [staff for staff in eligible if staff['assigned_to_child']]
        if child_staff:
            pool = child_staff
            basis = 'assigned_child_caretaker'
            reason = 'Selected from active caretakers already assigned to this child, balancing current caseload.'
        else:
            pool = eligible
            basis = 'lowest_active_caretaker_caseload'
            reason = 'Selected an active qualified caretaker with the lowest current child caseload.'
        chosen = min(pool, key=lambda staff: (staff['assigned_children_count'], staff['staff_id']))

    return {
        'staff_id': chosen['staff_id'],
        'selection_basis': basis,
        'reason': reason,
    }
