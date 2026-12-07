from django.urls import reverse

from ..access import is_caretaker, is_doctor, is_teacher
from .caretaker_views import caretaker_shell_context
from .doctor_views import doctor_shell_context
from .teacher_views import teacher_shell_context


STAFF_PAGE_TITLES = {
    'staff_my_attendance': 'My Attendance',
    'staff_my_card': 'Employee Card',
    'user_profile': 'My Profile',
    'user_change_password': 'Change Password',
    'staff_leaves': 'Leave Requests',
    'staff_leave_create': 'Apply for Leave',
    'staff_payroll': 'My Salary',
    'doctor_patients': 'My Patients',
    'caretaker_health_tracking': 'Health Tracking',
}


def staff_workspace_context(request, staff_member, active_section):
    is_active_staff = (
        staff_member is not None
        and staff_member.employment_status == 'active'
    )

    if is_active_staff and is_doctor(staff_member):
        context = doctor_shell_context(request, staff_member, 'doctor_dashboard')
    elif is_active_staff and is_teacher(staff_member):
        context = teacher_shell_context(request, staff_member, 'teacher_dashboard')
    elif is_active_staff and is_caretaker(staff_member):
        context = caretaker_shell_context(request, staff_member, 'caretaker_dashboard')
    else:
        staff_name = request.user.get_full_name() or request.user.username or 'Staff Member'
        initials = ''.join(part[0] for part in staff_name.split()[:2]).upper() or 'ST'
        context = {
            'nav_items': [],
            'admin_name': staff_name,
            'admin_role': 'Staff Member',
            'user_initials': initials[:2],
        }

    page_title = STAFF_PAGE_TITLES.get(active_section, 'Staff Workspace')
    if is_active_staff and is_doctor(staff_member):
        profile_home_url = reverse('doctor_dashboard')
    elif is_active_staff and is_teacher(staff_member):
        profile_home_url = reverse('teacher_dashboard')
    elif is_active_staff and is_caretaker(staff_member):
        profile_home_url = reverse('caretaker_dashboard')
    elif staff_member is not None:
        profile_home_url = reverse('staff_my_attendance')
    else:
        profile_home_url = reverse('dashboard')

    context.update({
        'active_section': active_section,
        'active_nav_item': {'label': page_title},
        'active_management_section': None,
        'page_title': page_title,
        'is_staff_portal': True,
        'show_dashboard_nav': True,
        'account_role': 'staff',
        'employee_card_available': is_active_staff,
        'profile_home_url': profile_home_url,
        'section': 'staff',
        'staff_member': staff_member,
    })
    return context
