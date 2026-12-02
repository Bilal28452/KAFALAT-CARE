from accounts.views.dashboard_views import dashboard_context

from ..access import is_caretaker, is_doctor, is_teacher
from .caretaker_views import caretaker_shell_context
from .doctor_views import doctor_shell_context
from .teacher_views import teacher_shell_context


STAFF_PAGE_TITLES = {
    'staff_leaves': 'Leave Requests',
    'staff_leave_create': 'Apply for Leave',
    'staff_payroll': 'My Salary',
}


def staff_workspace_context(request, staff_member, active_section):
    if is_doctor(staff_member):
        context = doctor_shell_context(request, staff_member, 'doctor_dashboard')
    elif is_teacher(staff_member):
        context = teacher_shell_context(request, staff_member, 'teacher_dashboard')
    elif is_caretaker(staff_member):
        context = caretaker_shell_context(request, staff_member, 'caretaker_dashboard')
    else:
        context = dashboard_context(request)

    page_title = STAFF_PAGE_TITLES[active_section]
    context.update({
        'active_section': active_section,
        'active_nav_item': {'label': page_title},
        'active_management_section': None,
        'page_title': page_title,
        'is_staff_portal': True,
        'section': 'staff',
        'staff_member': staff_member,
    })
    return context
