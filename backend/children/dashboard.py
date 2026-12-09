from django.db.models import Count, Max, Min, OuterRef, Prefetch, Q, Subquery
from django.urls import reverse
from django.utils import timezone

from core.dashboard import badge, initials
from core.pagination import paginate_queryset

from .models import Child, EducationRecord, HealthRecord
from sponsorships.models import Sponsorship


HEALTH_BADGES = {
    'healthy': 'success',
    'under_care': 'warning',
    'medical_care': 'danger',
    'observation': 'warning',
}


def children_section(request):
    rows = []
    active_sponsorships = Prefetch(
        'sponsorships',
        queryset=Sponsorship.objects.filter(status='active').order_by('pk'),
        to_attr='active_sponsorships',
    )
    children = Child.objects.order_by('-created_at', '-pk').prefetch_related(active_sponsorships)
    page_obj, filter_query = paginate_queryset(request, children)
    for child in page_obj.object_list:
        sponsorship = child.active_sponsorships[0] if child.active_sponsorships else None
        photo_cell = ''
        if child.photo:
            photo_cell = (
                '<div class="avatar-sm overflow-hidden rounded-circle" style="width:38px;height:38px;">'
                f'<img src="{child.photo.url}" alt="{child.full_name}" '
                'style="width:100%;height:100%;object-fit:cover;">'
                '</div>'
            )
        else:
            photo_cell = f'<div class="avatar-sm bg-primary text-white">{initials(child.full_name)}</div>'

        rows.append({
            'view_url': reverse('child_detail', args=[child.pk]),
            'edit_url': reverse('child_update', args=[child.pk]),
            'delete_url': reverse('child_delete', args=[child.pk]),
            'delete_label': child.full_name,
            'cells': [
                child.child_id,
                photo_cell,
                child.full_name,
                child.age,
                child.date_of_birth or '',
                child.get_gender_display() if child.gender else '',
                badge(child.get_health_status_display(), HEALTH_BADGES.get(child.health_status, 'success')),
                child.get_education_level_display() if child.education_level else '',
                badge(child.get_sponsor_status_display(), 'success' if child.sponsor_status == 'sponsored' else 'warning'),
                sponsorship.sponsor_name if sponsorship else 'Unassigned',
                child.admission_date,
                child.emergency_contact,
            ],
        })

    return {
        'id': 'children',
        'title': 'Children Management',
        'icon': 'bi bi-people-fill',
        'action_label': 'Add Child',
        'action_url': reverse('child_create'),
        'empty_message': 'No children records found. Add a child from the Children module.',
        'headings': ['ID', 'Photo', 'Full Name', 'Age', 'DOB', 'Gender', 'Health Status', 'Education Level', 'Sponsor Status', 'Sponsor Name', 'Admission Date', 'Emergency Contact'],
        'rows': rows,
        'page_obj': page_obj,
        'filter_query': filter_query,
    }


def health_section(request):
    rows = []
    today = timezone.localdate()

    latest_records = HealthRecord.objects.filter(
        child_id=OuterRef('pk'),
    ).order_by('-last_checkup', '-pk')
    children_with_records = Child.objects.filter(health_records__isnull=False).annotate(
        record_count=Count('health_records', distinct=True),
        pending_followups=Count(
            'health_records',
            filter=Q(
                health_records__follow_up_status='pending',
                health_records__follow_up_due__isnull=False,
            ),
            distinct=True,
        ),
        overdue_followups=Count(
            'health_records',
            filter=Q(
                health_records__follow_up_status='pending',
                health_records__follow_up_due__lt=today,
            ),
            distinct=True,
        ),
        next_followup=Min(
            'health_records__follow_up_due',
            filter=Q(
                health_records__follow_up_status='pending',
                health_records__follow_up_due__gte=today,
            ),
        ),
        latest_checkup=Max('health_records__last_checkup'),
        latest_record_id=Subquery(latest_records.values('pk')[:1]),
        latest_record_type=Subquery(latest_records.values('record_type')[:1]),
        latest_doctor_name=Subquery(latest_records.values('doctor_name')[:1]),
    ).order_by('-latest_checkup', '-pk')
    page_obj, filter_query = paginate_queryset(request, children_with_records)

    record_type_labels = dict(HealthRecord.RECORD_TYPE_CHOICES)
    for child in page_obj.object_list:
        overdue_followups = child.overdue_followups
        pending_followups = child.pending_followups
        next_followup = child.next_followup

        status_badge = badge(child.get_health_status_display(), HEALTH_BADGES.get(child.health_status, 'success'))

        record_type_colors = {
            'checkup': 'info',
            'vaccination': 'success',
            'illness': 'warning',
            'emergency': 'danger',
            'followup': 'secondary',
            'lab': 'primary',
        }
        latest_type_badge = badge(
            record_type_labels.get(child.latest_record_type, child.latest_record_type),
            record_type_colors.get(child.latest_record_type, 'info'),
        )

        followup_status = ''
        if overdue_followups > 0:
            followup_status = f'<span class="badge bg-danger"><i class="bi bi-exclamation-triangle me-1"></i>{overdue_followups} Overdue</span>'
        elif pending_followups > 0:
            followup_status = f'<span class="badge bg-warning text-dark">{pending_followups} Pending</span>'
        else:
            followup_status = '<span class="badge bg-success">All Clear</span>'

        rows.append({
            'view_url': reverse('child_health_timeline', args=[child.pk]),
            'edit_url': reverse('health_record_update', args=[child.latest_record_id]),
            'delete_url': reverse('health_record_delete', args=[child.latest_record_id]),
            'delete_label': f'{child.full_name} - {record_type_labels.get(child.latest_record_type, child.latest_record_type)} on {child.latest_checkup}',
            'cells': [
                child.child_id,
                child.full_name,
                child.age,
                f'<span title="{child.latest_checkup}">{child.latest_checkup.strftime("%b %d, %Y")}</span>',
                latest_type_badge,
                child.latest_doctor_name or '-',
                f'<span class="badge bg-primary">{child.record_count}</span>',
                f'<span class="badge bg-secondary">{pending_followups}</span>',
                next_followup.strftime('%b %d') if next_followup else '-',
                status_badge,
                followup_status,
            ],
        })

    return {
        'id': 'health',
        'title': 'Health & Medical Records',
        'icon': 'bi bi-heart-pulse',
        'action_label': 'Add Health Record',
        'action_url': reverse('health_record_create'),
        'empty_message': 'No health records found. Add a health record from the Health module.',
        'headings': ['Child ID', 'Name', 'Age', 'Latest Checkup', 'Type', 'Doctor', 'Total Records', 'Pending Follow-ups', 'Next Follow-up', 'Health Status', 'Follow-up Status'],
        'rows': rows,
        'page_obj': page_obj,
        'filter_query': filter_query,
    }


def education_section(request):
    rows = []
    records = EducationRecord.objects.select_related(
        'child',
        'class_teacher__user',
    ).order_by('-created_at', '-pk')
    page_obj, filter_query = paginate_queryset(request, records)
    for record in page_obj.object_list:
        attendance_kind = 'danger' if record.attendance_percent < 75 else 'success'

        # Get teacher name
        teacher_name = '-'
        if record.class_teacher:
            if record.class_teacher.user:
                teacher_name = record.class_teacher.user.get_full_name() or record.class_teacher.user.username
            else:
                teacher_name = record.class_teacher.staff_id

        rows.append({
            'view_url': reverse('education_record_detail', args=[record.pk]),
            'edit_url': reverse('education_record_update', args=[record.pk]),
            'delete_url': reverse('education_record_delete', args=[record.pk]),
            'delete_label': f'{record.child.full_name} education record',
            'cells': [
                f'<strong>{record.child.full_name}</strong><br><span class="text-muted small">{record.child.child_id}</span>',
                record.get_grade_level_display() or '-',
                record.roll_number or '-',
                teacher_name,
                badge(f'{record.attendance_percent:.1f}%', attendance_kind),
                record.academic_year or '-',
            ],
        })

    return {
        'id': 'education',
        'title': 'Education Tracking',
        'icon': 'bi bi-book',
        'action_label': 'Add Education Record',
        'action_url': reverse('education_record_create'),
        'empty_message': 'No education records found.',
        'headings': ['Child', 'Grade Level', 'Roll Number', 'Class Teacher', 'Attendance', 'Academic Year', 'Actions'],
        'rows': rows,
        'page_obj': page_obj,
        'filter_query': filter_query,
    }


def stats():
    total = Child.objects.count()
    sponsored = Child.objects.filter(sponsor_status='sponsored').count()
    health_alerts = Child.objects.exclude(health_status='healthy').count()
    return {
        'total_children': total,
        'sponsored_children': sponsored,
        'health_alerts': health_alerts,
    }
