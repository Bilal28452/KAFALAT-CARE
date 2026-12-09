from io import BytesIO

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, HttpResponseBadRequest, HttpResponseForbidden
from django.contrib.auth import get_user_model
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font

from .auth_views import is_admin_user
from .nav_views import (
    DASHBOARD_MANAGEMENT_SECTION_IDS,
    get_dashboard_management_section,
    get_dashboard_nav_items,
)
from .. import dashboard as accounts_dashboard
from children import dashboard as children_dashboard
from donations import dashboard as donations_dashboard
from payments import dashboard as payments_dashboard
from sponsorships import dashboard as sponsorships_dashboard
from sponsorships.communication_context import communication_activity
from staff_management import dashboard as staff_dashboard
from staff_management.access import get_active_staff_member, is_caretaker, is_doctor, is_teacher
from children.models import ChildRiskReview
from ..models import AccountProfile, AuditLog
from reports.catalog import REPORT_DEFINITIONS
from donations.forecast_notifications import notify_admins_of_forecast
from forecasting.django_adapter import get_forecast


def determine_active_section(request):
    path = request.path

    if path.startswith('/support/admin/'):
        return 'support'

    if path.startswith('/reports/'):
        return 'reports'
    
    # Staff paths FIRST (to avoid conflicts with children)
    if path.startswith('/staff/attendance') or path.startswith('/staff_management/attendance'):
        return 'staff'
    if path.startswith('/staff/payroll') or path.startswith('/staff_management/payroll'):
        return 'staff'
    if path.startswith('/staff/leaves') or path.startswith('/staff_management/leaves'):
        return 'staff'
    if path.startswith('/staff/') or path.startswith('/staff_management/'):
        return 'staff'
    
    # Meals section
    if path.startswith('/meals/'):
        return 'meals'
    
    # Education paths
    if path.startswith('/children/education'):
        return 'education'
    if path.startswith('/children/courses/'):
        return 'education'
    if path.startswith('/children/teachers/'):
        return 'education'
    if path.startswith('/children/attendance/'):
        return 'education'
    if path.startswith('/children/results/'):
        return 'education'
    
    # Children paths
    if path.startswith('/children/health'):
        return 'health'
    if path.startswith('/children/'):
        return 'children'
    
    # Other sections
    if path.startswith('/donations/'):
        return 'donations'
    if path.startswith('/sponsorships/'):
        return 'sponsorships'
    if path.startswith('/accounts/users/'):
        return 'users'

    # Default fallback
    valid_sections = {'overview', 'reports', 'ai'} | DASHBOARD_MANAGEMENT_SECTION_IDS
    active_section = request.GET.get('section', 'overview')
    
    return active_section if active_section in valid_sections else 'overview'


def dashboard_context(request, active_section=None, load_management_section=True):
    admin_name = request.user.get_full_name() or request.user.username or 'Admin'
    initials = ''.join(part[0] for part in admin_name.split()[:2]).upper() or 'AD'

    if active_section is None:
        active_section = determine_active_section(request)
    nav_items = get_dashboard_nav_items(request)
    active_nav_item = next((item for item in nav_items if item['id'] == active_section), nav_items[0])
    active_management_section = (
        get_dashboard_management_section(request, active_section)
        if load_management_section else None
    )
    stats = []
    activity_context = {}

    if active_section == 'overview':
        child_stats = children_dashboard.stats()
        staff_stats = staff_dashboard.stats()
        sponsorship_stats = sponsorships_dashboard.stats()
        donation_stats = donations_dashboard.stats()
        payment_stats = payments_dashboard.stats()
        forecast_result = get_forecast('auto')
        notify_admins_of_forecast(forecast_result)
        activity_context = communication_activity(request.user)
        stats = [
            {'label': 'Total Children', 'value': child_stats['total_children'], 'change': f"{child_stats['sponsored_children']} sponsored", 'change_icon': 'bi bi-heart', 'icon': 'bi bi-people-fill', 'icon_class': 'icon-emerald'},
            {'label': 'Active Staff', 'value': staff_stats['active_staff'], 'change': 'From staff database', 'change_icon': 'bi bi-check-circle', 'icon': 'bi bi-person-badge', 'icon_class': 'icon-blue'},
            {'label': 'Donations (Last 30 Days)', 'value': f"PKR {donation_stats['last_30_days_donations']:,.0f}", 'change': 'Completed donations', 'change_icon': 'bi bi-cash-coin', 'icon': 'bi bi-gift', 'icon_class': 'icon-gold'},
            {'label': 'Sponsor Payments (Last 30 Days)', 'value': f"PKR {payment_stats['last_30_days_sponsorship_payments']:,.0f}", 'change': 'Verified payments', 'change_icon': 'bi bi-shield-check', 'icon': 'bi bi-credit-card', 'icon_class': 'icon-blue'},
            {'label': 'Active Sponsors', 'value': sponsorship_stats['active_sponsors'], 'change': 'Active sponsorships', 'change_icon': 'bi bi-check-circle', 'icon': 'bi bi-heart', 'icon_class': 'icon-green'},
            {'label': 'Health Alerts', 'value': child_stats['health_alerts'], 'change': 'Require attention', 'change_icon': 'bi bi-exclamation-triangle', 'icon': 'bi bi-heart-pulse', 'icon_class': 'icon-danger'},
        ]

    return {
        'page_title': active_nav_item['label'],
        'admin_name': admin_name,
        'admin_role': 'Administrator',
        'user_initials': initials[:2],
        'active_section': active_section,
        'active_nav_item': active_nav_item,
        'active_management_section': active_management_section,
        'nav_items': nav_items,
        **activity_context,
        'stats': stats,
        'quick_actions': [
            {'label': 'Add Child', 'icon': 'bi bi-plus-circle', 'url': reverse('child_create')},
            {'label': 'Add Health Record', 'icon': 'bi bi-heart-pulse', 'url': reverse('health_record_create')},
            {'label': 'Add Education Record', 'icon': 'bi bi-book', 'url': reverse('education_record_create')},
            {'label': 'Add Staff', 'icon': 'bi bi-person-plus', 'url': reverse('staff_create')},
            {'label': 'Match Sponsor', 'icon': 'bi bi-heart-fill', 'url': reverse('sponsorship_create')},
            {'label': 'Record Donation', 'icon': 'bi bi-gift', 'url': reverse('donation_create')},
            {'label': 'Generate Reports', 'icon': 'bi bi-file-earmark-bar-graph', 'url': '?section=reports'},
            {'label': 'AI & Monitoring Tools', 'icon': 'bi bi-shield-check', 'url': '?section=ai'},
        ],
        'reports': [
            {
                'label': report.title,
                'icon': report.icon,
                'url': reverse('reports:report_detail', kwargs={'report_slug': report.slug}),
            }
            for report in REPORT_DEFINITIONS
        ],
        'ai_tools': [
            {'label': 'Child Risk Scoring', 'icon': 'bi bi-shield-exclamation', 'url': reverse('child_risk_scoring_list')},
            {
                'label': 'Pending Child Risk Reviews',
                'icon': 'bi bi-clipboard2-check',
                'url': reverse('child_risk_pending_reviews'),
                'badge': ChildRiskReview.objects.filter(
                    approval_status=ChildRiskReview.APPROVAL_STATUS_PENDING,
                ).count(),
            },
            {'label': 'AI Sponsor Matching', 'icon': 'bi bi-heart-handshake', 'url': reverse('sponsor_matching_dashboard')},
            {'label': 'Health Pattern Analysis', 'icon': 'bi bi-activity', 'url': reverse('health_pattern_child_list')},
            {'label': 'Education Progress Monitoring', 'icon': 'bi bi-graph-up', 'url': reverse('education_progress_monitoring')},
            {'label': 'Donation Forecasting', 'icon': 'bi bi-cash-stack', 'url': reverse('donation_forecast')},
            {'label': 'AI Monthly Sponsor Reports', 'icon': 'bi bi-file-earmark-text', 'url': reverse('sponsor_reports:manage_monthly_sponsor_reports')},
        ],
    }


@login_required(login_url='admin_login')
def dashboard(request):
    role = AccountProfile.objects.filter(user=request.user).values_list('role', flat=True).first()
    if role == AccountProfile.ROLE_STAFF:
        staff_member = get_active_staff_member(request.user)
        if is_teacher(staff_member):
            return redirect('teacher_dashboard')
        if is_doctor(staff_member):
            return redirect('doctor_dashboard')
        if is_caretaker(staff_member):
            return redirect('caretaker_dashboard')
        messages.info(request, 'A dashboard for this staff position is not available yet.')
        return redirect('index')

    if not is_admin_user(request.user):
        messages.error(request, 'Only admin accounts can access the admin dashboard.')
        return redirect('index')

    from staff_management.leave_alerts import sync_uncovered_leave_notifications

    leave_alert_state = sync_uncovered_leave_notifications(request.user)

    if request.GET.get('section') == 'sponsorships':
        return redirect('sponsorship_list')
    
    context = dashboard_context(request)
    context['uncovered_leave_alerts'] = leave_alert_state['gaps']
    return render(request, 'accounts/admin_dashboard.html', context)


@login_required(login_url='admin_login')
def audit_log_detail(request, pk):
    if not is_admin_user(request.user):
        return HttpResponseForbidden('Only admin accounts can view audit logs.')

    audit_log = get_object_or_404(
        AuditLog.objects.select_related('user'),
        pk=pk,
    )
    accounts_dashboard.record_audit_log(
        request,
        action='VIEW',
        module='Audit Logs',
        record_id=str(audit_log.pk),
        details=f'Viewed audit log #{audit_log.pk}',
    )

    context = dashboard_context(
        request,
        active_section='audit',
        load_management_section=False,
    )
    context.update({
        'page_title': 'Audit Log Details',
        'active_section': 'audit',
        'active_nav_item': next(
            item for item in context['nav_items'] if item['id'] == 'audit'
        ),
        'active_management_section': {'id': 'audit'},
        'audit_log': audit_log,
    })
    return render(request, 'accounts/audit_log_detail.html', context)


@login_required(login_url='admin_login')
def audit_log_export(request):
    if not is_admin_user(request.user):
        return HttpResponseForbidden('Only admin accounts can export audit logs.')

    logs, period, filter_error = accounts_dashboard.audit_log_queryset(request.GET)
    if filter_error:
        return HttpResponseBadRequest(filter_error)

    workbook = Workbook(write_only=True)
    worksheet = workbook.create_sheet('Audit Logs')
    worksheet.freeze_panes = 'A2'
    header_cells = [
        WriteOnlyCell(worksheet, value=heading)
        for heading in (
            'Timestamp', 'User', 'Username', 'User Role', 'Action', 'Module',
            'Record ID', 'IP Address', 'User Agent', 'Status', 'Details',
        )
    ]
    for cell in header_cells:
        cell.font = Font(bold=True)
    worksheet.append(header_cells)

    for log in logs.iterator(chunk_size=1000):
        user = log.user
        full_name = user.get_full_name().strip() if user else ''
        username = user.get_username() if user else 'System'
        created_at = (
            timezone.localtime(log.created_at)
            if timezone.is_aware(log.created_at) else log.created_at
        )
        timestamp = created_at.strftime('%Y-%m-%d %H:%M:%S')
        values = (
            timestamp,
            full_name or username,
            username,
            log.user_role,
            log.action,
            log.module,
            log.record_id,
            log.ip_address or '',
            log.user_agent,
            log.get_status_display(),
            log.details,
        )
        cells = []
        for value in values:
            cell = WriteOnlyCell(worksheet, value='' if value is None else str(value))
            # Keep logged user input as text so spreadsheet formulas cannot run on open.
            cell.data_type = 's'
            cells.append(cell)
        worksheet.append(cells)

    output = BytesIO()
    workbook.save(output)
    output.seek(0)

    date_range = ''
    if period == 'custom':
        date_range = f" ({request.GET.get('start_date')} to {request.GET.get('end_date')})"
    accounts_dashboard.record_audit_log(
        request,
        action='DOWNLOAD',
        module='Audit Logs',
        details=f'Exported audit logs for {period.replace("_", " ")}{date_range}.',
    )

    filename = f'audit_logs_{timezone.localdate():%Y%m%d}.xlsx'
    response = HttpResponse(
        output.getvalue(),
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response


@login_required(login_url='admin_login')
@require_POST
def audit_account_toggle(request, user_id):
    if not is_admin_user(request.user):
        return HttpResponseForbidden('Only admin accounts can change account access.')

    User = get_user_model()
    target_user = get_object_or_404(User.objects.select_related('account_profile'), pk=user_id)
    if target_user.pk == request.user.pk:
        messages.error(request, 'You cannot block your own account from the audit log.')
        return redirect(f"{reverse('dashboard')}?section=audit")

    was_active = target_user.is_active
    target_is_admin = (
        target_user.is_superuser
        or getattr(getattr(target_user, 'account_profile', None), 'role', None)
        == AccountProfile.ROLE_ADMIN
    )
    if was_active and target_is_admin:
        active_admin_count = User.objects.filter(is_active=True).filter(
            Q(is_superuser=True) | Q(account_profile__role=AccountProfile.ROLE_ADMIN),
        ).distinct().count()
        if active_admin_count <= 1:
            messages.error(request, 'You cannot block the last active administrator account.')
            return redirect(f"{reverse('dashboard')}?section=audit")

    target_user.is_active = not was_active
    target_user.save(update_fields=['is_active'])
    action = 'BLOCK' if was_active else 'REACTIVATE'
    action_description = 'blocked' if was_active else 'reactivated'
    accounts_dashboard.record_audit_log(
        request,
        action=action,
        module='Account Access',
        record_id=str(target_user.pk),
        details=f'Admin {action_description} account {target_user.get_username()} from the audit section.',
    )
    messages.success(
        request,
        f"Account {target_user.get_username()} has been {'blocked' if was_active else 'reactivated'}.",
    )
    return redirect(f"{reverse('dashboard')}?section=audit")
