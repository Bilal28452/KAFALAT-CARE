from datetime import datetime, time, timedelta
from urllib.parse import urlencode

from django.contrib.auth import get_user_model
from django.core.paginator import Paginator
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.utils.html import format_html

from core.dashboard import badge
from core.pagination import PAGE_SIZE, paginate_queryset
from staff_management.models import StaffMember

from .models import AccountProfile, AuditLog


def users_section(request):
    rows = []
    profiles = AccountProfile.objects.select_related('user').order_by('-created_at', '-pk')
    page_obj, filter_query = paginate_queryset(request, profiles)
    for profile in page_obj.object_list:
        user = profile.user
        rows.append({
            'view_url': reverse('admin:auth_user_change', args=[user.pk]),
            'edit_url': reverse('admin:auth_user_change', args=[user.pk]),
            'delete_url': reverse('user_delete', args=[user.pk]),
            'delete_label': f'user {user.username}',
            'cells': [
                user.username,
                user.get_full_name() or user.username,
                user.email,
                badge(profile.get_role_display(), 'info'),
                profile.phone,
                badge(
                    'Active' if user.is_active else (
                        'Awaiting Approval' if user.last_login is None else 'Inactive'
                    ),
                    'success' if user.is_active else (
                        'warning' if user.last_login is None else 'danger'
                    ),
                ),
                user.last_login or 'Never',
                profile.cnic,
                profile.created_at.date(),
            ],
        })

    return {
        'id': 'users',
        'title': 'User Management',
        'icon': 'bi bi-shield-lock',
        'action_label': 'Add User',
        'action_url': reverse('admin:auth_user_add'),
        'empty_message': 'No user profiles found.',
        'headings': ['Username', 'Full Name', 'Email', 'Role', 'Phone', 'Status', 'Last Login', 'CNIC', 'Created At'],
        'rows': rows,
        'page_obj': page_obj,
        'filter_query': filter_query,
    }


def staff_section(request):
    """Staff section for admin dashboard"""
    staff_members = StaffMember.objects.all().order_by('-created_at', '-pk')
    page_obj, filter_query = paginate_queryset(request, staff_members)

    rows = []
    for staff in page_obj.object_list:
        # Status badge
        if staff.status == 'active':
            status_badge = badge('Active', 'success')
        elif staff.status == 'probation':
            status_badge = badge('Probation', 'warning')
        else:
            status_badge = badge('Inactive', 'danger')

        rows.append({
            'view_url': reverse('staff_detail', args=[staff.pk]),
            'edit_url': reverse('staff_update', args=[staff.pk]),
            'cells': [
                staff.staff_id,
                staff.full_name,
                staff.position,
                staff.department,
                staff.get_shift_display(),
                f'PKR {staff.salary:,.0f}',
                staff.phone or '-',
                status_badge,
            ],
        })

    return {
        'id': 'staff',
        'title': 'Staff Management',
        'icon': 'bi bi-person-badge',
        'action_label': 'Add Staff',
        'action_url': reverse('staff_create'),
        'empty_message': 'No staff members found.',
        'headings': ['Staff ID', 'Full Name', 'Position', 'Department', 'Shift', 'Salary', 'Phone', 'Status'],
        'rows': rows,
        'page_obj': page_obj,
        'filter_query': filter_query,
    }


AUDIT_PERIOD_CHOICES = (
    ('all', 'All time'),
    ('today', 'Today'),
    ('yesterday', 'Yesterday'),
    ('this_week', 'This week'),
    ('last_7_days', 'Last 7 days'),
    ('last_30_days', 'Last 30 days'),
    ('this_month', 'This month'),
    ('last_month', 'Last month'),
    ('this_year', 'This year'),
    ('custom', 'Custom range'),
)


def _audit_date_boundary(day):
    boundary = datetime.combine(day, time.min)
    if timezone.is_aware(timezone.now()):
        return timezone.make_aware(boundary, timezone.get_current_timezone())
    return boundary


def audit_log_queryset(query_params=None):
    """Return audit logs filtered by the selected period and any validation error."""
    query_params = query_params or {}
    period = query_params.get('period', 'all')
    valid_periods = {value for value, _label in AUDIT_PERIOD_CHOICES}
    invalid_period = period not in valid_periods
    if period not in valid_periods:
        period = 'all'

    today = timezone.localdate()
    start_date = None
    end_date = None
    filter_error = 'Choose a valid audit date range.' if invalid_period else ''

    if period == 'today':
        start_date = end_date = today
    elif period == 'yesterday':
        start_date = end_date = today - timedelta(days=1)
    elif period == 'this_week':
        start_date = today - timedelta(days=today.weekday())
        end_date = start_date + timedelta(days=6)
    elif period == 'last_7_days':
        start_date = today - timedelta(days=6)
        end_date = today
    elif period == 'last_30_days':
        start_date = today - timedelta(days=29)
        end_date = today
    elif period == 'this_month':
        start_date = today.replace(day=1)
        next_month = (start_date.replace(day=28) + timedelta(days=4)).replace(day=1)
        end_date = next_month - timedelta(days=1)
    elif period == 'last_month':
        end_date = today.replace(day=1) - timedelta(days=1)
        start_date = end_date.replace(day=1)
    elif period == 'this_year':
        start_date = today.replace(month=1, day=1)
        end_date = today.replace(month=12, day=31)
    elif period == 'custom':
        start_value = query_params.get('start_date', '')
        end_value = query_params.get('end_date', '')
        try:
            start_date = parse_date(start_value) if start_value else None
            end_date = parse_date(end_value) if end_value else None
        except ValueError:
            start_date = end_date = None
        if not start_date or not end_date:
            filter_error = 'Choose both a valid start date and end date for a custom range.'
        elif end_date < start_date:
            filter_error = 'The end date must be on or after the start date.'

    logs = AuditLog.objects.select_related('user', 'user__account_profile').order_by(
        '-created_at', '-pk',
    )
    if filter_error:
        return logs.none(), period, filter_error
    if start_date:
        logs = logs.filter(created_at__gte=_audit_date_boundary(start_date))
    if end_date:
        logs = logs.filter(
            created_at__lt=_audit_date_boundary(end_date + timedelta(days=1)),
        )
    return logs, period, filter_error


def audit_section(request=None):
    rows = []
    User = get_user_model()
    active_admin_ids = set(User.objects.filter(is_active=True).filter(
        Q(is_superuser=True) | Q(account_profile__role=AccountProfile.ROLE_ADMIN),
    ).values_list('pk', flat=True).distinct())
    current_user_id = getattr(getattr(request, 'user', None), 'pk', None)
    query_params = request.GET if request else {}
    logs, period, filter_error = audit_log_queryset(query_params)
    paginator = Paginator(logs, PAGE_SIZE)
    page_obj = paginator.get_page(query_params.get('page', 1))

    filter_params = {'section': 'audit', 'period': period}
    if period == 'custom':
        filter_params['start_date'] = query_params.get('start_date', '')
        filter_params['end_date'] = query_params.get('end_date', '')

    def audit_page_url(page_number):
        return f"{reverse('dashboard')}?{urlencode({**filter_params, 'page': page_number})}"

    pagination_pages = []
    for page_number in paginator.get_elided_page_range(page_obj.number):
        is_page_number = isinstance(page_number, int)
        pagination_pages.append({
            'label': str(page_number),
            'url': audit_page_url(page_number) if is_page_number else '',
            'is_current': is_page_number and page_number == page_obj.number,
            'is_gap': not is_page_number,
        })

    for log in page_obj:
        account_user = log.user
        account_full_name = account_user.get_full_name().strip() if account_user else ''
        account_username = account_user.get_username() if account_user else ''
        account_display = (
            format_html('{} <small class="text-muted">({})</small>', account_full_name, account_username)
            if account_full_name and account_full_name.casefold() != account_username.casefold()
            else account_username or 'System'
        )
        account_is_admin = bool(
            account_user and (
                account_user.is_superuser
                or getattr(getattr(account_user, 'account_profile', None), 'role', None)
                == AccountProfile.ROLE_ADMIN
            )
        )
        cannot_block_last_admin = bool(
            account_user
            and account_user.is_active
            and account_is_admin
            and len(active_admin_ids) <= 1
        )
        is_current_user = bool(account_user and account_user.pk == current_user_id)
        rows.append({
            'view_url': reverse('audit_log_detail', args=[log.pk]),
            'account_toggle_url': (
                reverse('audit_account_toggle', args=[account_user.pk])
                if account_user else None
            ),
            'account_is_active': account_user.is_active if account_user else False,
            'account_name': account_user.get_username() if account_user else '',
            'account_toggle_disabled': cannot_block_last_admin or is_current_user,
            'account_toggle_title': (
                'You cannot block yourself' if is_current_user else (
                    'Cannot block the last active administrator'
                    if cannot_block_last_admin else (
                        'Reactivate this account' if account_user and not account_user.is_active
                        else 'Block this account'
                    )
                )
            ),
            'cells': [
                log.created_at,
                account_display,
                log.user_role,
                log.action,
                log.module,
                log.record_id or 'N/A',
                log.ip_address or '',
                log.user_agent[:60],
                badge(log.get_status_display(), 'info' if log.status == AuditLog.STATUS_SUCCESS else 'danger'),
                log.details,
            ],
        })

    return {
        'id': 'audit',
        'title': 'Audit Logs',
        'icon': 'bi bi-file-earmark-text',
        'action_label': '',
        'empty_message': 'No audit logs match the selected date range.',
        'hide_edit': True,
        'hide_delete': True,
        'page_obj': page_obj,
        'filtered_count': paginator.count,
        'period_choices': AUDIT_PERIOD_CHOICES,
        'audit_period': period,
        'audit_start_date': query_params.get('start_date', ''),
        'audit_end_date': query_params.get('end_date', ''),
        'audit_filter_error': filter_error,
        'pagination_pages': pagination_pages,
        'previous_page_url': audit_page_url(page_obj.previous_page_number()) if page_obj.has_previous() else '',
        'next_page_url': audit_page_url(page_obj.next_page_number()) if page_obj.has_next() else '',
        'headings': ['Timestamp', 'User', 'User Role', 'Action', 'Module', 'Record ID', 'IP Address', 'User Agent', 'Status', 'Details'],
        'rows': rows,
    }


def user_stats():
    User = get_user_model()
    return {
        'total_users': User.objects.count(),
        'admins': AccountProfile.objects.filter(role=AccountProfile.ROLE_ADMIN).count(),
    }


def staff_stats():
    """Staff statistics for dashboard"""
    return {
        'active_staff': StaffMember.objects.filter(status='active').count(),
        'total_staff': StaffMember.objects.count(),
        'probation_staff': StaffMember.objects.filter(status='probation').count(),
    }


def audit_role_label(user):
    profile = getattr(user, 'account_profile', None)
    if not profile:
        return 'Admin' if getattr(user, 'is_superuser', False) else ''

    role_label = profile.get_role_display()
    if profile.role == AccountProfile.ROLE_STAFF:
        position = StaffMember.objects.filter(user=user).values_list('position', flat=True).first()
        if position:
            return f'{role_label} - {position}'[:40]
    return role_label


def record_audit_log(request, action, module, details='', record_id='', status=AuditLog.STATUS_SUCCESS):
    AuditLog.objects.create(
        user=request.user if request.user.is_authenticated else None,
        user_role=audit_role_label(request.user),
        action=action,
        module=module,
        record_id=record_id,
        ip_address=request.META.get('REMOTE_ADDR') or None,
        user_agent=request.META.get('HTTP_USER_AGENT', '')[:255],
        status=status,
        details=details,
    )
