from datetime import datetime

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.dashboard import record_audit_log
from core.pagination import paginate_queryset
from accounts.models import AccountProfile
from accounts.views.auth_views import is_admin_user
from sponsorships.care_contacts import notify_sponsors_of_caretaker_coverage
from sponsorships.notifications import notify_users

from ..access import get_active_staff_member
from ..forms import AdminLeaveRequestForm, LeaveRequestDecisionForm, LeaveRequestForm
from ..coverage import (
    ROLE_LABELS,
    assignments_for_staff,
    eligible_cover_staff,
    staff_is_eligible,
    sync_emergency_coverage,
)
from ..leave_alerts import sync_uncovered_leave_notifications
from ..models import LeaveRequest, StaffCoverage, StaffMember
from .staff_portal import staff_workspace_context


def _admin_users():
    User = get_user_model()
    return User.objects.filter(is_active=True).filter(
        Q(is_superuser=True) | Q(account_profile__role=AccountProfile.ROLE_ADMIN),
    ).distinct()


def _leave_context(request, staff_member, active_section):
    if staff_member:
        return staff_workspace_context(request, staff_member, active_section)
    from accounts.views.dashboard_views import dashboard_context

    context = dashboard_context(request)
    context.update({
        'is_staff_portal': False,
        'section': 'staff',
        'page_title': 'Leave Requests',
    })
    return context


def _notify_leave_decision(leave):
    if not leave.staff.user_id:
        return
    status_label = leave.get_status_display()
    body = f'Your {leave.get_leave_type_display().lower()} leave request for {leave.start_date:%b %d, %Y} to {leave.end_date:%b %d, %Y} was {status_label.lower()}.'
    if leave.remarks:
        body += f' Administrator note: {leave.remarks}'
    notify_users(
        [leave.staff.user],
        f'Leave request {status_label.lower()}',
        body,
        reverse('staff_leaves'),
    )


def _has_leave_overlap(staff, start_date, end_date, exclude_pk=None):
    overlaps = LeaveRequest.objects.filter(
        staff=staff,
        status__in=['pending', 'approved'],
        start_date__lte=end_date,
        end_date__gte=start_date,
    )
    if exclude_pk:
        overlaps = overlaps.exclude(pk=exclude_pk)
    return overlaps.exists()


def _coverage_portal_url(role):
    route_by_role = {
        StaffCoverage.ROLE_CARETAKER: 'caretaker_dashboard',
        StaffCoverage.ROLE_DOCTOR: 'doctor_dashboard',
        StaffCoverage.ROLE_TEACHER: 'teacher_dashboard',
    }
    return reverse(route_by_role[role])


@login_required(login_url='admin_login')
def staff_leaves(request):
    is_admin = is_admin_user(request.user)
    staff_member = None if is_admin else get_active_staff_member(request.user)
    if not is_admin and staff_member is None:
        messages.error(request, 'Only active staff accounts can access leave requests.')
        return redirect('index')

    status_filter = request.GET.get('status', '')
    leave_type_filter = request.GET.get('leave_type', '')
    staff_search = request.GET.get('staff_search', '')
    date_from = request.GET.get('date_from', '')
    date_to = request.GET.get('date_to', '')

    leaves = LeaveRequest.objects.select_related('staff__user', 'approved_by')
    if not is_admin:
        leaves = leaves.filter(staff=staff_member)
    if status_filter:
        leaves = leaves.filter(status=status_filter)
    if leave_type_filter:
        leaves = leaves.filter(leave_type=leave_type_filter)
    if is_admin and staff_search:
        leaves = leaves.filter(
            Q(staff__staff_id__icontains=staff_search)
            | Q(staff__user__first_name__icontains=staff_search)
            | Q(staff__user__last_name__icontains=staff_search)
            | Q(staff__user__username__icontains=staff_search)
        )
    if date_from:
        try:
            leaves = leaves.filter(start_date__gte=datetime.strptime(date_from, '%Y-%m-%d').date())
        except (TypeError, ValueError):
            date_from = ''
    if date_to:
        try:
            leaves = leaves.filter(end_date__lte=datetime.strptime(date_to, '%Y-%m-%d').date())
        except (TypeError, ValueError):
            date_to = ''

    if is_admin:
        all_leaves = LeaveRequest.objects.all()
        staff_members = StaffMember.objects.filter(employment_status='active').select_related('user')
    else:
        all_leaves = LeaveRequest.objects.filter(staff=staff_member)
        staff_members = StaffMember.objects.none()

    leaves = leaves.order_by('-created_at', '-pk')
    page_obj, filter_query = paginate_queryset(request, leaves)
    leaves = list(page_obj.object_list)
    if is_admin:
        for leave in leaves:
            leave.coverage_assignment_count = len(assignments_for_staff(
                leave.staff,
                leave.start_date,
                leave.end_date,
            ))

    context = _leave_context(request, staff_member, 'staff_leaves')
    context.update({
        'leaves': leaves,
        'page_obj': page_obj,
        'filter_query': filter_query,
        'status_filter': status_filter,
        'leave_type_filter': leave_type_filter,
        'staff_search': staff_search,
        'date_from': date_from,
        'date_to': date_to,
        'staff_members': staff_members,
        'leave_types': LeaveRequest.LEAVE_TYPES,
        'leave_statuses': LeaveRequest.STATUS_CHOICES,
        'total_leaves': all_leaves.count(),
        'pending_count': all_leaves.filter(status='pending').count(),
        'approved_count': all_leaves.filter(status='approved').count(),
        'rejected_count': all_leaves.filter(status='rejected').count(),
        'withdrawn_count': all_leaves.filter(status='cancelled').count(),
        'unresolved_coverage_count': (
            StaffCoverage.objects.filter(status=StaffCoverage.STATUS_OPEN).count()
            if is_admin else 0
        ),
    })
    return render(request, 'staff_management/staff_leaves.html', context)


@login_required(login_url='admin_login')
def staff_leave_review(request, pk):
    if not is_admin_user(request.user):
        messages.error(request, 'Only administrators can review leave coverage.')
        return redirect('index')

    leave = get_object_or_404(
        LeaveRequest.objects.select_related('staff__user'),
        pk=pk,
        status='pending',
    )
    coverage_items = assignments_for_staff(
        leave.staff,
        leave.start_date,
        leave.end_date,
    )
    for item in coverage_items:
        item['cover_choices'] = eligible_cover_staff(
            item['role'],
            leave.start_date,
            leave.end_date,
            leave.staff,
        )

    from accounts.views.dashboard_views import dashboard_context

    context = dashboard_context(request)
    context.update({
        'page_title': 'Review Leave Coverage',
        'active_nav_item': {'label': 'Leave Requests'},
        'active_section': 'staff',
        'leave': leave,
        'coverage_items': coverage_items,
        'decision_form': LeaveRequestDecisionForm(),
    })
    return render(request, 'staff_management/staff_leave_review.html', context)


@login_required(login_url='admin_login')
def staff_leave_create(request):
    is_admin = is_admin_user(request.user)
    staff_member = None if is_admin else get_active_staff_member(request.user)
    if not is_admin and staff_member is None:
        messages.error(request, 'Only active staff accounts can apply for leave.')
        return redirect('index')

    form_class = AdminLeaveRequestForm if is_admin else LeaveRequestForm
    if request.method == 'POST':
        form = form_class(request.POST)
        if form.is_valid():
            leave = form.save(commit=False)
            leave.staff = form.cleaned_data['staff'] if is_admin else staff_member
            leave.status = 'pending'
            if _has_leave_overlap(leave.staff, leave.start_date, leave.end_date):
                form.add_error('start_date', 'You already have a pending or approved request overlapping these dates.')
            else:
                leave.save()
                record_audit_log(
                    request,
                    'CREATE',
                    'Leave Requests',
                    record_id=str(leave.pk),
                    details=f'{leave.staff.staff_id} requested {leave.get_leave_type_display()} from {leave.start_date} to {leave.end_date}.',
                )
                if not is_admin:
                    notify_users(
                        _admin_users(),
                        'New staff leave request',
                        f'{request.user.get_full_name() or request.user.username} requested {leave.get_leave_type_display().lower()} leave from {leave.start_date:%b %d, %Y} to {leave.end_date:%b %d, %Y}.',
                        reverse('staff_leaves'),
                    )
                messages.success(request, 'Leave request submitted for administrator review.')
                return redirect('staff_leaves')
    else:
        form = form_class()

    context = _leave_context(request, staff_member, 'staff_leave_create')
    context.update({
        'form': form,
        'staff_members': form.fields['staff'].queryset if is_admin else StaffMember.objects.none(),
        'leave_types': LeaveRequest.LEAVE_TYPES,
        'action': 'Apply' if not is_admin else 'Create',
    })
    return render(request, 'staff_management/staff_leave_form.html', context)


@login_required(login_url='admin_login')
@require_POST
def staff_leave_approve(request, pk):
    if not is_admin_user(request.user):
        messages.error(request, 'Only administrators can approve leave requests.')
        return redirect('index')

    leave = get_object_or_404(LeaveRequest.objects.select_related('staff__user'), pk=pk)
    form = LeaveRequestDecisionForm(request.POST)
    if not form.is_valid():
        messages.error(request, 'Please check the leave decision details and try again.')
        return redirect('staff_leave_review', pk=leave.pk)
    if leave.status != 'pending':
        messages.warning(request, 'Only pending leave requests can be approved.')
        return redirect('staff_leaves')

    coverage_items = assignments_for_staff(
        leave.staff,
        leave.start_date,
        leave.end_date,
    )
    selected_covers = {}
    uncovered_items = []
    for item in coverage_items:
        field_name = f"cover_{item['role']}_{item['child'].pk}"
        cover_id = request.POST.get(field_name, '').strip()
        if not cover_id:
            uncovered_items.append(item)
            continue
        try:
            cover_id = int(cover_id)
        except ValueError:
            messages.error(request, 'Select a valid cover for each assigned child.')
            return redirect('staff_leave_review', pk=leave.pk)
        cover = next(
            (
                candidate
                for candidate in eligible_cover_staff(
                    item['role'],
                    leave.start_date,
                    leave.end_date,
                    leave.staff,
                )
                if candidate.pk == cover_id
            ),
            None,
        )
        if cover is None:
            messages.error(
                request,
                'A selected cover is no longer eligible. Review the available staff and try again.',
            )
            return redirect('staff_leave_review', pk=leave.pk)
        selected_covers[(item['role'], item['child'].pk)] = cover

    override_reason = form.cleaned_data['override_reason'].strip()
    if uncovered_items and (
        not form.cleaned_data['uncovered_acknowledged']
        or not override_reason
    ):
        messages.error(
            request,
            'Assign a cover for every child, or acknowledge the coverage gap and provide an override reason.',
        )
        return redirect('staff_leave_review', pk=leave.pk)

    sponsor_coverage_updates = []
    with transaction.atomic():
        leave = LeaveRequest.objects.select_for_update().get(pk=leave.pk)
        if leave.status != 'pending':
            messages.warning(request, 'This leave request has already been processed.')
            return redirect('staff_leaves')
        if any(
            not staff_is_eligible(
                cover,
                role,
                leave.start_date,
                leave.end_date,
                leave.staff,
            )
            for (role, _), cover in selected_covers.items()
        ):
            messages.error(
                request,
                'A selected cover is no longer available. Review the request and try again.',
            )
            return redirect('staff_leave_review', pk=leave.pk)
        for item in coverage_items:
            cover = selected_covers.get((item['role'], item['child'].pk))
            coverage, _ = StaffCoverage.objects.update_or_create(
                leave_request=leave,
                child=item['child'],
                role=item['role'],
                defaults={
                    'absent_staff': leave.staff,
                    'cover_staff': cover,
                    'start_date': leave.start_date,
                    'end_date': leave.end_date,
                    'status': (
                        StaffCoverage.STATUS_ASSIGNED
                        if cover else StaffCoverage.STATUS_OPEN
                    ),
                    'override_reason': override_reason if not cover else '',
                    'assigned_by': request.user,
                },
            )
            if item['role'] == StaffCoverage.ROLE_CARETAKER:
                sponsor_coverage_updates.append(coverage)
        leave.status = 'approved'
        leave.approved_by = request.user
        leave.approved_at = timezone.now()
        leave.remarks = form.cleaned_data['remarks'].strip()
        leave.save(update_fields=['status', 'approved_by', 'approved_at', 'remarks'])

    _notify_leave_decision(leave)
    sync_uncovered_leave_notifications()
    for coverage in sponsor_coverage_updates:
        notify_sponsors_of_caretaker_coverage(coverage, 'leave_approved')
    child_by_assignment = {
        (item['role'], item['child'].pk): item['child']
        for item in coverage_items
    }
    for (role, child_id), cover in selected_covers.items():
        if cover.user_id:
            notify_users(
                [cover.user],
                'Temporary child coverage assigned',
                (
                    f'You are covering {ROLE_LABELS[role].lower()} responsibilities for '
                    f'{child_by_assignment[(role, child_id)].full_name} from '
                    f'{leave.start_date:%b %d, %Y} to {leave.end_date:%b %d, %Y}.'
                ),
                _coverage_portal_url(role),
            )
    record_audit_log(
        request,
        'UPDATE',
        'Leave Requests',
        record_id=str(leave.pk),
        details=(
            f'Leave request approved with {len(selected_covers)} temporary cover assignments '
            f'and {len(uncovered_items)} uncovered responsibilities.'
        ),
    )
    if uncovered_items:
        messages.warning(
            request,
            f'Leave approved with {len(uncovered_items)} unresolved coverage gap(s). Follow up in Staff Coverage.',
        )
    else:
        messages.success(
            request,
            f'Leave request approved for {leave.staff.user.get_full_name() or leave.staff.staff_id}; coverage is assigned.',
        )
    return redirect('staff_leaves')


@login_required(login_url='admin_login')
@require_POST
def staff_leave_reject(request, pk):
    if not is_admin_user(request.user):
        messages.error(request, 'Only administrators can reject leave requests.')
        return redirect('index')

    leave = get_object_or_404(LeaveRequest.objects.select_related('staff__user'), pk=pk)
    form = LeaveRequestDecisionForm(request.POST)
    if not form.is_valid() or not form.cleaned_data['remarks'].strip():
        messages.error(request, 'Enter a brief reason when rejecting a leave request.')
        return redirect('staff_leaves')
    if leave.status != 'pending':
        messages.warning(request, 'Only pending leave requests can be rejected.')
        return redirect('staff_leaves')
    leave.status = 'rejected'
    leave.approved_by = request.user
    leave.approved_at = timezone.now()
    leave.remarks = form.cleaned_data['remarks'].strip()
    leave.save(update_fields=['status', 'approved_by', 'approved_at', 'remarks'])
    _notify_leave_decision(leave)
    record_audit_log(request, 'UPDATE', 'Leave Requests', record_id=str(leave.pk), details='Leave request rejected.')
    messages.success(request, f'Leave request rejected for {leave.staff.user.get_full_name() or leave.staff.staff_id}.')
    return redirect('staff_leaves')


@login_required(login_url='admin_login')
def staff_leave_update(request, pk):
    if not is_admin_user(request.user):
        messages.error(request, 'Only administrators can edit leave requests.')
        return redirect('index')
    leave = get_object_or_404(LeaveRequest, pk=pk)
    if leave.status != 'pending':
        messages.error(request, 'Only pending leave requests can be edited.')
        return redirect('staff_leaves')

    if request.method == 'POST':
        form = AdminLeaveRequestForm(request.POST, instance=leave)
        if form.is_valid():
            updated_leave = form.save(commit=False)
            if _has_leave_overlap(
                updated_leave.staff,
                updated_leave.start_date,
                updated_leave.end_date,
                exclude_pk=leave.pk,
            ):
                form.add_error('start_date', 'This staff member already has a pending or approved request overlapping these dates.')
            else:
                updated_leave.save()
                record_audit_log(request, 'UPDATE', 'Leave Requests', record_id=str(leave.pk), details='Pending leave request details updated.')
                messages.success(request, 'Leave request updated.')
                return redirect('staff_leaves')
    else:
        form = AdminLeaveRequestForm(instance=leave)

    context = _leave_context(request, None, 'staff_leaves')
    context.update({'form': form, 'staff_members': form.fields['staff'].queryset, 'leave': leave, 'action': 'Edit'})
    return render(request, 'staff_management/staff_leave_form.html', context)


@login_required(login_url='admin_login')
@require_POST
def staff_leave_cancel(request, pk):
    staff_member = get_active_staff_member(request.user)
    if is_admin_user(request.user) or staff_member is None:
        messages.error(request, 'Only the staff member who submitted a pending request can withdraw it.')
        return redirect('index')
    leave = get_object_or_404(LeaveRequest, pk=pk, staff=staff_member)
    if leave.status != 'pending':
        messages.error(request, 'Only pending leave requests can be withdrawn.')
        return redirect('staff_leaves')
    leave.status = 'cancelled'
    leave.save(update_fields=['status'])
    record_audit_log(request, 'UPDATE', 'Leave Requests', record_id=str(leave.pk), details='Staff member withdrew a pending leave request.')
    notify_users(
        _admin_users(),
        'Staff leave request withdrawn',
        f'{request.user.get_full_name() or request.user.username} withdrew a pending leave request.',
        reverse('staff_leaves'),
    )
    messages.success(request, 'Your pending leave request was withdrawn.')
    return redirect('staff_leaves')


@login_required(login_url='admin_login')
def staff_leave_delete(request, pk):
    if not is_admin_user(request.user):
        messages.error(request, 'Only administrators can delete leave records.')
        return redirect('index')
    leave = get_object_or_404(LeaveRequest.objects.select_related('staff__user'), pk=pk)
    if request.method == 'POST':
        staff_name = leave.staff.user.get_full_name() if leave.staff.user_id else leave.staff.staff_id
        leave_id = leave.pk
        leave.delete()
        record_audit_log(request, 'DELETE', 'Leave Requests', record_id=str(leave_id), details='Admin deleted a leave request.')
        messages.success(request, f'Leave request for {staff_name} was deleted.')
        return redirect('staff_leaves')
    context = _leave_context(request, None, 'staff_leaves')
    context.update({'leave': leave})
    return render(request, 'staff_management/staff_leave_confirm_delete.html', context)


@login_required(login_url='admin_login')
@require_POST
def staff_leave_bulk_action(request):
    if not is_admin_user(request.user):
        messages.error(request, 'Only administrators can perform bulk leave actions.')
        return redirect('index')

    leave_ids = request.POST.getlist('leave_ids')
    action = request.POST.get('action')
    if not leave_ids:
        messages.warning(request, 'Select at least one pending request.')
        return redirect('staff_leaves')

    leaves = list(
        LeaveRequest.objects.select_related('staff__user')
        .filter(pk__in=leave_ids, status='pending')
    )
    if action == 'approve' and any(
        assignments_for_staff(leave.staff, leave.start_date, leave.end_date)
        for leave in leaves
    ):
        messages.error(
            request,
            'Requests affecting assigned children must be reviewed individually so coverage can be arranged.',
        )
        return redirect('staff_leaves')

    with transaction.atomic():
        leaves = list(
            LeaveRequest.objects.select_for_update()
            .select_related('staff__user')
            .filter(pk__in=leave_ids, status='pending')
        )
        if action == 'delete':
            for leave in leaves:
                leave.delete()
        elif action in {'approve', 'reject'}:
            remarks = request.POST.get('remarks', '').strip()
            if action == 'reject' and not remarks:
                messages.error(request, 'Enter a reason when rejecting selected requests.')
                return redirect('staff_leaves')
            for leave in leaves:
                leave.status = 'approved' if action == 'approve' else 'rejected'
                leave.approved_by = request.user
                leave.approved_at = timezone.now()
                leave.remarks = remarks
                leave.save(update_fields=['status', 'approved_by', 'approved_at', 'remarks'])
                _notify_leave_decision(leave)
        else:
            messages.error(request, 'Choose a valid bulk action.')
            return redirect('staff_leaves')

    record_audit_log(
        request,
        'UPDATE' if action != 'delete' else 'DELETE',
        'Leave Requests',
        details=f'Bulk {action} action applied to {len(leaves)} pending leave requests.',
    )
    messages.success(request, f'{len(leaves)} pending leave request(s) processed.')
    return redirect('staff_leaves')


@login_required(login_url='admin_login')
def staff_coverage(request):
    if not is_admin_user(request.user):
        messages.error(request, 'Only administrators can manage staff coverage.')
        return redirect('index')

    if request.method == 'POST':
        coverage = get_object_or_404(
            StaffCoverage.objects.select_related('absent_staff', 'child'),
            pk=request.POST.get('coverage_id'),
        )
        if coverage.status == StaffCoverage.STATUS_CANCELLED:
            messages.error(request, 'This coverage request is no longer active.')
            return redirect('staff_coverage')
        cover_id = request.POST.get('cover_staff', '').strip()
        try:
            cover_id = int(cover_id)
        except ValueError:
            messages.error(request, 'Choose an eligible cover staff member.')
            return redirect('staff_coverage')
        cover = next(
            (
                candidate
                for candidate in eligible_cover_staff(
                    coverage.role,
                    coverage.start_date,
                    coverage.end_date,
                    coverage.absent_staff,
                )
                if candidate.pk == cover_id
            ),
            None,
        )
        if cover is None:
            messages.error(request, 'That staff member is not eligible for these dates and duties.')
            return redirect('staff_coverage')

        previous_cover_id = coverage.cover_staff_id
        previous_status = coverage.status
        coverage.cover_staff = cover
        coverage.status = StaffCoverage.STATUS_ASSIGNED
        coverage.assigned_by = request.user
        coverage.save(update_fields=['cover_staff', 'status', 'assigned_by', 'updated_at'])
        if (
            coverage.role == StaffCoverage.ROLE_CARETAKER
            and (
                previous_status != StaffCoverage.STATUS_ASSIGNED
                or previous_cover_id != cover.pk
            )
        ):
            event = 'cover_updated' if previous_cover_id else 'cover_assigned'
            notify_sponsors_of_caretaker_coverage(coverage, event)
        if cover.user_id:
            notify_users(
                [cover.user],
                'Temporary child coverage assigned',
                f'You are covering {coverage.get_role_display().lower()} responsibilities for {coverage.child.full_name} from {coverage.start_date:%b %d, %Y} to {coverage.end_date:%b %d, %Y}.',
                _coverage_portal_url(coverage.role),
            )
        leave_alert_state = sync_uncovered_leave_notifications()
        record_audit_log(
            request,
            'UPDATE',
            'Staff Coverage',
            record_id=str(coverage.pk),
            details=f'Assigned {cover.staff_id} to cover {coverage.child.full_name}.',
        )
        if coverage.leave_request_id:
            remaining_gap = next(
                (
                    item for item in leave_alert_state['gaps']
                    if item['leave'].pk == coverage.leave_request_id
                ),
                None,
            )
            if remaining_gap:
                messages.success(
                    request,
                    f'Temporary coverage assigned. {remaining_gap["uncovered_count"]} responsibility task(s) remain for this leave, so its admin alert stays unread.',
                )
            else:
                messages.success(
                    request,
                    'Temporary coverage assigned. Every responsibility for this leave is covered, so any related admin alert was marked as read.',
                )
        else:
            messages.success(request, 'Temporary coverage assigned.')
        coverage_url = reverse('staff_coverage')
        if coverage.leave_request_id:
            coverage_url = f'{coverage_url}?leave_request={coverage.leave_request_id}'
        return redirect(coverage_url)

    today = timezone.localdate()
    sync_uncovered_leave_notifications()
    selected_leave_request_id = request.GET.get('leave_request', '').strip()
    coverages = StaffCoverage.objects.filter(
        Q(status=StaffCoverage.STATUS_OPEN)
        | Q(status=StaffCoverage.STATUS_ASSIGNED, end_date__gte=today)
    ).select_related(
        'leave_request',
        'staff_attendance',
        'absent_staff__user',
        'cover_staff__user',
        'child',
    )
    if selected_leave_request_id.isdigit():
        coverages = coverages.filter(leave_request_id=int(selected_leave_request_id))
    coverages = coverages.order_by('-created_at', '-pk')
    open_coverage_count = coverages.filter(status=StaffCoverage.STATUS_OPEN).count()
    page_obj, filter_query = paginate_queryset(request, coverages)
    coverage_rows = []
    for coverage in page_obj.object_list:
        coverage_rows.append({
            'coverage': coverage,
            'cover_choices': eligible_cover_staff(
                coverage.role,
                coverage.start_date,
                coverage.end_date,
                coverage.absent_staff,
            ),
        })

    from accounts.views.dashboard_views import dashboard_context

    context = dashboard_context(request)
    context.update({
        'page_title': 'Staff Coverage',
        'active_nav_item': {'label': 'Staff Coverage'},
        'active_section': 'staff',
        'coverage_rows': coverage_rows,
        'page_obj': page_obj,
        'filter_query': filter_query,
        'selected_leave_request_id': (
            int(selected_leave_request_id)
            if selected_leave_request_id.isdigit() else None
        ),
        'open_coverage_count': open_coverage_count,
    })
    return render(request, 'staff_management/staff_coverage.html', context)
