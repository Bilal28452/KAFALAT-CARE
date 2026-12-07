import json
from datetime import datetime, timedelta
from io import BytesIO

import qrcode
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.signing import BadSignature
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.http import HttpResponse, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST
from qrcode.image.svg import SvgPathImage

from accounts.views.auth_views import is_admin_user
from accounts.dashboard import record_audit_log
from sponsorships.notifications import notify_users
from ..access import get_active_staff_member
from ..attendance_qr import create_staff_qr_token, load_staff_qr_token, staff_qr_name
from ..coverage import sync_emergency_coverage
from ..forms import StaffPhotoForm
from ..models import StaffCoverage, StaffMember, StaffAttendance


def _attendance_status_counts(attendances):
    counts = {status: 0 for status, _ in StaffAttendance.STATUS_CHOICES}
    for row in attendances.values('status').annotate(total=Count('pk')):
        counts[row['status']] = row['total']
    return counts


def _staff_attendance_summary(start_date, end_date):
    counts_by_staff = {}
    rows = StaffAttendance.objects.filter(
        date__range=(start_date, end_date),
    ).values('staff_id', 'status').annotate(total=Count('pk'))
    for row in rows:
        counts_by_staff.setdefault(row['staff_id'], {})[row['status']] = row['total']

    summary = []
    for staff_member in StaffMember.objects.select_related('user').all():
        counts = {
            status: counts_by_staff.get(staff_member.pk, {}).get(status, 0)
            for status, _ in StaffAttendance.STATUS_CHOICES
        }
        summary.append({
            'pk': staff_member.pk,
            'staff_id': staff_member.staff_id,
            'name': staff_qr_name(staff_member),
            'counts': counts,
            'total': sum(counts.values()),
        })
    return summary


def _notify_attendance_marked(staff_member, attendance, action=None):
    if not staff_member.user_id:
        return

    if action:
        body = (
            f'Your {action.replace("_", "-")} for {attendance.date:%b %d, %Y} '
            f'was recorded at {getattr(attendance, action + "_time").strftime("%H:%M")}.'
        )
    else:
        body = (
            f'Your attendance for {attendance.date:%b %d, %Y} was marked '
            f'{attendance.get_status_display()}.'
        )
    notify_users(
        [staff_member.user],
        'Attendance marked',
        body,
        reverse('staff_my_attendance'),
        send_email=False,
    )


@login_required(login_url='admin_login')
def staff_attendance(request):
    if not is_admin_user(request.user):
        messages.error(request, 'Access denied.')
        return redirect('index')
    
    today = timezone.localdate()
    selected_date = request.GET.get('date', today.strftime('%Y-%m-%d'))
    
    # Get filter parameters
    search_query = request.GET.get('search', '')
    department_filter = request.GET.get('department', '')
    status_filter = request.GET.get('attendance_status', '')
    
    try:
        date_obj = datetime.strptime(selected_date, '%Y-%m-%d').date()
    except:
        date_obj = today
    
    # Get staff members with filters
    staff_members = StaffMember.objects.filter(employment_status='active')
    
    if search_query:
        staff_members = staff_members.filter(
            Q(staff_id__icontains=search_query) |
            Q(user__first_name__icontains=search_query) |
            Q(user__last_name__icontains=search_query) |
            Q(user__username__icontains=search_query)
        )
    
    if department_filter:
        staff_members = staff_members.filter(department__icontains=department_filter)
    
    # Get existing attendance for this date
    attendance_dict = {}
    for att in StaffAttendance.objects.filter(date=date_obj):
        attendance_dict[att.staff_id] = att
    
    # Create staff_list with attendance data
    staff_list = []
    for staff in staff_members:
        att = attendance_dict.get(staff.id)
        staff_list.append({
            'staff': staff,
            'attendance': att,
            'status': att.status if att else '',
            'remarks': att.remarks if att else '',
        })
    
    # Apply attendance status filter after getting records
    if status_filter:
        if status_filter == 'not_marked':
            staff_list = [s for s in staff_list if not s['attendance']]
        else:
            staff_list = [s for s in staff_list if s['status'] == status_filter]
    
    # Calculate summary counts
    present_count = 0
    absent_count = 0
    late_count = 0
    leave_count = 0
    half_day_count = 0
    
    for item in staff_list:
        if item['status'] == 'present':
            present_count += 1
        elif item['status'] == 'absent':
            absent_count += 1
        elif item['status'] == 'late':
            late_count += 1
        elif item['status'] == 'leave':
            leave_count += 1
        elif item['status'] == 'half_day':
            half_day_count += 1
    
    total_staff = len(staff_list)
    marked_count = present_count + absent_count + late_count + leave_count + half_day_count
    
    if request.method == 'POST':
        # For POST, we need to save for ALL active staff, not just filtered
        all_staff = StaffMember.objects.filter(employment_status='active')
        if search_query:
            all_staff = all_staff.filter(
                Q(staff_id__icontains=search_query) |
                Q(user__first_name__icontains=search_query) |
                Q(user__last_name__icontains=search_query) |
                Q(user__username__icontains=search_query)
            )
        if department_filter:
            all_staff = all_staff.filter(department__icontains=department_filter)
            
        unresolved_coverage_count = 0
        for staff in all_staff:
            status = request.POST.get(f'status_{staff.pk}')
            if status:
                previous_attendance = StaffAttendance.objects.filter(
                    staff=staff,
                    date=date_obj,
                ).only('status').first()
                attendance, _ = StaffAttendance.objects.update_or_create(
                    staff=staff,
                    date=date_obj,
                    defaults={
                        'status': status,
                        'marked_by': request.user,
                        'remarks': request.POST.get(f'remarks_{staff.pk}', '')
                    }
                )
                if (
                    previous_attendance is None
                    or previous_attendance.status != attendance.status
                ):
                    _notify_attendance_marked(staff, attendance)
                if date_obj == today:
                    open_count = sync_emergency_coverage(attendance, request.user)
                    if status == 'leave':
                        unresolved_coverage_count += open_count
        if unresolved_coverage_count:
            messages.warning(
                request,
                f'Attendance saved. {unresolved_coverage_count} child responsibility(ies) need cover. '
                f'Review them in Staff Coverage.',
            )
        else:
            messages.success(request, f'Attendance for {date_obj} saved successfully.')
        # Preserve filters after save
        return redirect(f'{request.path}?date={selected_date}&search={search_query}&department={department_filter}&attendance_status={status_filter}')
    
    # Get unique departments for filter
    departments = StaffMember.objects.values_list('department', flat=True).distinct()
    week_start = today - timedelta(days=today.weekday())
    month_start = today.replace(day=1)
    
    context = {
        'staff_list': staff_list,
        'unresolved_coverage_count': StaffCoverage.objects.filter(
            staff_attendance__date=date_obj,
            status=StaffCoverage.STATUS_OPEN,
        ).count(),
        'selected_date': selected_date,
        'search_query': search_query,
        'department_filter': department_filter,
        'status_filter': status_filter,
        'departments': departments,
        'present_count': present_count,
        'absent_count': absent_count,
        'late_count': late_count,
        'leave_count': leave_count,
        'half_day_count': half_day_count,
        'total_staff': total_staff,
        'marked_count': marked_count,
        'section': 'staff',
        'weekly_summary': _staff_attendance_summary(week_start, today),
        'monthly_summary': _staff_attendance_summary(month_start, today),
        'week_start': week_start,
        'month_start': month_start,
        'summary_end': today,
    }
    return render(request, 'staff_management/staff_attendance.html', context)


@login_required(login_url='admin_login')
def staff_my_attendance(request):
    staff_member = get_object_or_404(
        StaffMember.objects.select_related('user'),
        user=request.user,
    )
    today = timezone.localdate()
    week_start = today - timedelta(days=today.weekday())
    month_start = today.replace(day=1)
    attendance_page = Paginator(
        StaffAttendance.objects.filter(staff=staff_member).order_by('-date'),
        25,
    ).get_page(request.GET.get('page'))

    weekly_counts = _attendance_status_counts(
        StaffAttendance.objects.filter(
            staff=staff_member,
            date__range=(week_start, today),
        )
    )
    monthly_counts = _attendance_status_counts(
        StaffAttendance.objects.filter(
            staff=staff_member,
            date__range=(month_start, today),
        )
    )

    from .staff_portal import staff_workspace_context

    context = staff_workspace_context(request, staff_member, 'staff_my_attendance')
    context.update({
        'staff_member': staff_member,
        'attendance_page': attendance_page,
        'attendance_summaries': [
            {
                'title': 'This Week',
                'start': week_start,
                'end': today,
                'counts': weekly_counts,
            },
            {
                'title': 'This Month',
                'start': month_start,
                'end': today,
                'counts': monthly_counts,
            },
        ],
    })
    return render(request, 'staff_management/staff_my_attendance.html', context)


@login_required(login_url='admin_login')
def staff_card(request, pk):
    staff_member = get_object_or_404(
        StaffMember.objects.select_related('user'),
        pk=pk,
    )
    is_admin = is_admin_user(request.user)
    is_staff_owner = False
    if not is_admin:
        active_staff_member = get_active_staff_member(request.user)
        if active_staff_member is None or active_staff_member.pk != staff_member.pk:
            return HttpResponseForbidden('Access denied.')
        is_staff_owner = True

    context = {
        'staff_member': staff_member,
        'staff_name': staff_qr_name(staff_member),
        'is_staff_owner': is_staff_owner,
        'is_staff_card_owner': is_staff_owner,
        'photo_form': StaffPhotoForm() if is_staff_owner else None,
    }
    if is_staff_owner:
        from .staff_portal import staff_workspace_context

        context.update(staff_workspace_context(request, staff_member, 'staff_my_card'))
    return render(request, 'staff_management/staff_card.html', context)


@login_required(login_url='admin_login')
def staff_my_card(request):
    staff_member = get_active_staff_member(request.user)
    if staff_member is None:
        return HttpResponseForbidden('Access denied.')

    photo_form = StaffPhotoForm()
    if request.method == 'POST':
        photo_form = StaffPhotoForm(
            request.POST,
            request.FILES,
        )
        if photo_form.is_valid():
            staff_member.photo = photo_form.cleaned_data['photo']
            staff_member.save(update_fields=['photo'])
            messages.success(request, 'Your employee-card picture was updated.')
            return redirect('staff_my_card')

    from .staff_portal import staff_workspace_context

    context = staff_workspace_context(request, staff_member, 'staff_my_card')
    context.update({
        'staff_member': staff_member,
        'staff_name': staff_qr_name(staff_member),
        'is_staff_owner': True,
        'photo_form': photo_form,
    })
    return render(request, 'staff_management/staff_card.html', context)


@login_required(login_url='admin_login')
def staff_attendance_qr(request, pk):
    staff_member = get_object_or_404(
        StaffMember.objects.select_related('user'),
        pk=pk,
    )
    if not is_admin_user(request.user):
        active_staff_member = get_active_staff_member(request.user)
        if active_staff_member is None or active_staff_member.pk != staff_member.pk:
            return HttpResponseForbidden('Access denied.')

    qr_code = qrcode.QRCode(
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=4,
    )
    qr_code.add_data(create_staff_qr_token(staff_member))
    qr_code.make(fit=True)
    image = qr_code.make_image(image_factory=SvgPathImage)
    output = BytesIO()
    image.save(output)

    response = HttpResponse(output.getvalue(), content_type='image/svg+xml')
    response['Cache-Control'] = 'private, no-store'
    return response


@login_required(login_url='admin_login')
@require_POST
def staff_attendance_scan(request):
    if not is_admin_user(request.user):
        return JsonResponse({'error': 'Access denied.'}, status=403)
    if len(request.body) > 4096:
        return JsonResponse({'error': 'QR data is too large.'}, status=400)

    try:
        data = json.loads(request.body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({'error': 'Invalid scan request.'}, status=400)
    if not isinstance(data, dict):
        return JsonResponse({'error': 'Invalid scan request.'}, status=400)

    token = data.get('code')
    if not isinstance(token, str) or not token or len(token) > 2048:
        return JsonResponse({'error': 'Invalid staff QR code.'}, status=400)

    try:
        identity = load_staff_qr_token(token)
    except (BadSignature, TypeError, ValueError):
        return JsonResponse({'error': 'This QR code is invalid.'}, status=400)
    if (
        not isinstance(identity, dict)
        or type(identity.get('version')) is not int
        or identity.get('version') != 1
        or type(identity.get('staff_pk')) is not int
        or not isinstance(identity.get('staff_id'), str)
        or not isinstance(identity.get('name'), str)
    ):
        return JsonResponse({'error': 'This QR code is invalid.'}, status=400)

    staff_member = StaffMember.objects.select_related('user').filter(
        pk=identity['staff_pk'],
        staff_id=identity['staff_id'],
        employment_status='active',
    ).first()
    if staff_member is None:
        return JsonResponse({'error': 'This QR code does not match an active staff member.'}, status=400)
    if identity['name'] != staff_qr_name(staff_member):
        return JsonResponse({'error': 'Staff details changed. Print a new QR code.'}, status=400)

    local_now = timezone.localtime()
    attendance_date = local_now.date()
    scan_time = local_now.time().replace(tzinfo=None, microsecond=0)

    with transaction.atomic():
        attendance, created = StaffAttendance.objects.select_for_update().get_or_create(
            staff=staff_member,
            date=attendance_date,
            defaults={
                'status': 'present',
                'check_in_time': scan_time,
                'marked_by': request.user,
            },
        )
        previous_status = '' if created else attendance.status

        if created:
            action = 'check_in'
        elif attendance.status == 'leave':
            return JsonResponse({
                'error': 'Attendance is marked as leave. Update it manually before scanning.',
            }, status=409)
        elif attendance.check_in_time is None:
            if attendance.status == 'absent':
                attendance.status = 'present'
            attendance.check_in_time = scan_time
            attendance.marked_by = request.user
            attendance.save(update_fields=[
                'status',
                'check_in_time',
                'marked_by',
                'updated_at',
            ])
            action = 'check_in'
        elif attendance.check_out_time is None:
            attendance.check_out_time = scan_time
            attendance.marked_by = request.user
            attendance.save(update_fields=['check_out_time', 'marked_by', 'updated_at'])
            action = 'check_out'
        else:
            return JsonResponse({
                'error': f'{staff_member.staff_id} already has both check-in and check-out recorded today.',
            }, status=409)

        if action == 'check_in':
            sync_emergency_coverage(attendance, request.user)

    _notify_attendance_marked(staff_member, attendance, action)
    action_label = 'Check-in' if action == 'check_in' else 'Check-out'
    return JsonResponse({
        'ok': True,
        'action': action,
        'message': (
            f'{action_label} recorded for {staff_qr_name(staff_member)} '
            f'({staff_member.staff_id}) at {scan_time.strftime("%H:%M")}.'
        ),
        'staff': {
            'pk': staff_member.pk,
            'staff_id': staff_member.staff_id,
            'name': staff_qr_name(staff_member),
        },
        'status': attendance.status,
        'attendance_created': created,
        'previous_status': previous_status,
        'check_in_time': (
            attendance.check_in_time.strftime('%H:%M')
            if attendance.check_in_time else ''
        ),
        'check_out_time': (
            attendance.check_out_time.strftime('%H:%M')
            if attendance.check_out_time else ''
        ),
        'date': attendance_date.isoformat(),
    })
