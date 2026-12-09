from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import render, redirect, get_object_or_404
from django.db.models import Count, Avg
from django.db.models import Prefetch
from django.core.paginator import Paginator
from django.utils import timezone
from datetime import datetime, timedelta

from accounts.views import is_admin_user
from accounts.dashboard import record_audit_log
from core.pagination import paginate_queryset
from staff_management.models import StaffMember
from ..models import Attendance, Child, EducationRecord, Course, EducationResult
from ..education_progress import analyze_education_progress
from ..progress_ai_client import build_anonymous_students, request_progress_analysis


@login_required(login_url='admin_login')
def education_dashboard(request):
    if not is_admin_user(request.user):
        messages.error(request, 'Access denied.')
        return redirect('index')

    education_records = EducationRecord.objects.select_related('child', 'class_teacher')
    
    # Get child scores
    child_scores = {}
    results = EducationResult.objects.select_related('child', 'course').all()
    for result in results:
        if result.score is None:
            continue
        if result.child_id not in child_scores:
            child_scores[result.child_id] = []
        child_scores[result.child_id].append(result.score)
    
    child_avg_scores = {}
    for child_id, scores in child_scores.items():
        child_avg_scores[child_id] = sum(scores) / len(scores) if scores else 0

    course_count = Course.objects.count()
    teacher_count = StaffMember.objects.filter(position__icontains='Teacher').count()
    result_count = results.count()
    record_count = education_records.count()
    total_children = Child.objects.count()
    students_tracked = education_records.values('child').distinct().count()
    missing_record_count = max(total_children - students_tracked, 0)

    low_performance_count = sum(1 for score in child_avg_scores.values() if score < 50)
    
    # Attention children
    attention_children = []
    for child_id, avg_score in child_avg_scores.items():
        if avg_score < 50:
            child = Child.objects.get(id=child_id)
            attention_children.append(child)
    attention_records = attention_children[:6]
    
    # Top performers
    top_performer_children = []
    for child_id, avg_score in child_avg_scores.items():
        if avg_score >= 80:
            child = Child.objects.get(id=child_id)
            top_performer_children.append(child)
    top_performers = top_performer_children[:5]
    
    recent_results = results.order_by('-created_at')[:5]
    children_without_records = Child.objects.filter(education_record__isnull=True).order_by('child_id')[:5]
    
    # Grade overview
    grade_overview = []
    for grade, grade_label in EducationRecord.GRADE_LEVEL_CHOICES:
        records = education_records.filter(grade_level=grade)
        if records.exists():
            total_score = 0
            score_count = 0
            low_perf_count = 0
            for record in records:
                avg_score = child_avg_scores.get(record.child.id, 0)
                total_score += avg_score
                score_count += 1
                if avg_score < 50:
                    low_perf_count += 1
            
            avg_score = total_score / score_count if score_count > 0 else 0
            
            grade_overview.append({
                'grade_level': grade_label,
                'student_count': records.count(),
                'record_count': records.count(),
                'avg_score': avg_score,
                'low_performance_count': low_perf_count,
            })

    context = {
        'course_count': course_count,
        'teacher_count': teacher_count,
        'result_count': result_count,
        'record_count': record_count,
        'total_children': total_children,
        'students_tracked': students_tracked,
        'missing_record_count': missing_record_count,
        'avg_score': sum(child_avg_scores.values()) / len(child_avg_scores) if child_avg_scores else 0,
        'low_performance_count': low_performance_count,
        'attention_records': attention_records,
        'top_performers': top_performers,
        'recent_results': recent_results,
        'children_without_records': children_without_records,
        'grade_overview': grade_overview,
    }
    return render(request, 'children/education_dashboard.html', context)


@login_required(login_url='admin_login')
def education_class_overview(request):
    if not is_admin_user(request.user):
        messages.error(request, 'Access denied.')
        return redirect('index')

    education_records = EducationRecord.objects.select_related('child')
    
    # Get child scores
    child_scores = {}
    results = EducationResult.objects.all()
    for result in results:
        if result.score is None:
            continue
        if result.child_id not in child_scores:
            child_scores[result.child_id] = []
        child_scores[result.child_id].append(result.score)
    
    child_avg_scores = {}
    for child_id, scores in child_scores.items():
        child_avg_scores[child_id] = sum(scores) / len(scores) if scores else 0

    class_summary = []
    for grade, grade_label in EducationRecord.GRADE_LEVEL_CHOICES:
        records = education_records.filter(grade_level=grade)
        if records.exists():
            total_score = 0
            score_count = 0
            for record in records:
                avg_score = child_avg_scores.get(record.child.id, 0)
                total_score += avg_score
                score_count += 1
            
            avg_score = total_score / score_count if score_count > 0 else 0
            
            class_summary.append({
                'grade': grade_label,
                'student_count': records.count(),
                'record_count': records.count(),
                'avg_score': avg_score,
            })

    totals = education_records.aggregate(
        record_count=Count('pk'),
        student_count=Count('child', distinct=True),
    )
    
    all_scores = list(child_avg_scores.values())
    avg_score = sum(all_scores) / len(all_scores) if all_scores else 0

    record_audit_log(request, 'VIEW', 'Education Class Overview', details='Viewed education class overview')
    return render(request, 'children/education_class_overview.html', {
        'class_summary': class_summary,
        'total_records': totals['record_count'] or 0,
        'total_students': totals['student_count'] or 0,
        'avg_score': avg_score,
    })


@login_required(login_url='admin_login')
def education_progress_monitoring(request):
    if not is_admin_user(request.user):
        messages.error(request, 'Access denied.')
        return redirect('index')

    student_filter = request.GET.get('student', '').strip()
    today = timezone.localdate()
    attendance_start = today - timedelta(days=29)
    ml_window_start = today - timedelta(days=179)
    children = list(Child.objects.select_related('education_record').prefetch_related(
        Prefetch(
            'education_results',
            queryset=EducationResult.objects.select_related('course').order_by('created_at', 'pk'),
            to_attr='progress_results',
        ),
        Prefetch(
            'attendances',
            queryset=Attendance.objects.filter(
                date__gte=ml_window_start,
                date__lte=today,
            ).order_by('date', 'pk'),
            to_attr='progress_attendance',
        ),
    ).order_by('child_id'))

    anonymous_students, child_aliases = build_anonymous_students(
        children,
        ml_window_start,
        today,
    )
    alias_by_child_pk = {
        child.pk: alias for alias, child in child_aliases.items()
    }
    ml_result = (
        request_progress_analysis(anonymous_students, today)
        if children else None
    )
    ml_error = ml_result.get('error') if ml_result else ''
    findings_by_alias = {}
    ml_notes_by_alias = {}
    if ml_result and not ml_error:
        findings_by_alias = {
            student['alias']: student['findings']
            for student in ml_result['student_findings']
        }
        ml_notes_by_alias = {
            student['alias']: student['data_notes']
            for student in ml_result['student_findings']
        }

    student_rows = []
    students_with_findings = 0
    students_with_limited_data = 0
    visible_children = [
        child for child in children
        if (
            not student_filter
            or student_filter.casefold() in child.full_name.casefold()
            or student_filter.casefold() in child.child_id.casefold()
        )
    ]
    for child in visible_children:
        analysis = analyze_education_progress(
            child.progress_results,
            child.progress_attendance,
            today=today,
        )
        ml_findings = findings_by_alias.get(alias_by_child_pk[child.pk], [])
        ml_data_notes = ml_notes_by_alias.get(alias_by_child_pk[child.pk], [])
        ml_needs_staff_review = any(
            finding['method'] == 'Unusual pattern' for finding in ml_findings
        )
        if analysis['findings'] or ml_findings:
            students_with_findings += 1
        if analysis['data_notes'] or ml_data_notes:
            students_with_limited_data += 1
        student_rows.append({
            'child': child,
            'is_demo_data': child.child_id.startswith('DEMO-CH-'),
            'grade': child.education_record.get_grade_level_display()
            if hasattr(child, 'education_record') else '',
            'ml_findings': ml_findings,
            'ml_data_notes': ml_data_notes,
            'ml_needs_staff_review': ml_needs_staff_review,
            **analysis,
        })

    student_rows.sort(
        key=lambda row: (row['child'].created_at, row['child'].pk),
        reverse=True,
    )
    page_obj, filter_query = paginate_queryset(request, student_rows)
    record_audit_log(
        request,
        'VIEW',
        'Education Progress Monitoring',
        details='Viewed evidence-based education progress findings',
    )
    return render(request, 'children/education_progress_monitoring.html', {
        'student_rows': page_obj.object_list,
        'page_obj': page_obj,
        'filter_query': filter_query,
        'student_filter': student_filter,
        'student_count': len(student_rows),
        'students_with_findings': students_with_findings,
        'students_with_limited_data': students_with_limited_data,
        'attendance_start': attendance_start,
        'ml_window_start': ml_window_start,
        'today': today,
        'ml_error': ml_error,
        'ml_summary': ml_result.get('summary') if ml_result and not ml_error else None,
        'unusual_detection': (
            ml_result.get('unusual_detection') if ml_result and not ml_error else None
        ),
        'has_demo_data': any(
            child.child_id.startswith('DEMO-CH-') for child in children
        ),
    })


def education_attendance(request):
    from accounts.views import is_admin_user
    from django.contrib import messages
    from django.shortcuts import redirect, render
    from django.db import models
    from ..models import EducationRecord
    
    if not is_admin_user(request.user):
        messages.error(request, 'Access denied.')
        return redirect('index')
    
    education_records = EducationRecord.objects.select_related('child').order_by(
        '-created_at', '-pk',
    )
    
    date_from = request.GET.get('date_from')
    date_to = request.GET.get('date_to')
    grade_filter = request.GET.get('grade')
    attendance_filter = request.GET.get('attendance_status')
    search_query = request.GET.get('search')
    today = timezone.localdate()
    
    if date_from:
        try:
            date_from_obj = datetime.strptime(date_from, '%Y-%m-%d').date()
            education_records = education_records.filter(created_at__date__gte=date_from_obj)
        except:
            pass
    
    if date_to:
        try:
            date_to_obj = datetime.strptime(date_to, '%Y-%m-%d').date()
            education_records = education_records.filter(created_at__date__lte=date_to_obj)
        except:
            pass
    
    if grade_filter and grade_filter != 'all':
        education_records = education_records.filter(grade_level=grade_filter)
    
    if attendance_filter == 'excellent':
        education_records = education_records.filter(attendance_percent__gte=90)
    elif attendance_filter == 'good':
        education_records = education_records.filter(attendance_percent__gte=75, attendance_percent__lt=90)
    elif attendance_filter == 'average':
        education_records = education_records.filter(attendance_percent__gte=60, attendance_percent__lt=75)
    elif attendance_filter == 'low':
        education_records = education_records.filter(attendance_percent__lt=60)
    
    if search_query:
        education_records = education_records.filter(child__full_name__icontains=search_query)
    
    grades = EducationRecord.objects.values_list('grade_level', flat=True).distinct()
    
    total_students = education_records.count()
    excellent_count = education_records.filter(attendance_percent__gte=90).count()
    good_count = education_records.filter(attendance_percent__gte=75, attendance_percent__lt=90).count()
    average_count = education_records.filter(attendance_percent__gte=60, attendance_percent__lt=75).count()
    low_count = education_records.filter(attendance_percent__lt=60).count()
    avg_attendance = education_records.aggregate(avg=models.Avg('attendance_percent'))['avg'] or 0
    
    if not date_from:
        date_from = (today - timedelta(days=30)).strftime('%Y-%m-%d')
    if not date_to:
        date_to = today.strftime('%Y-%m-%d')
    
    context = {
        'education_records': education_records,
        'today': today,
        'date_from': date_from,
        'date_to': date_to,
        'grade_filter': grade_filter,
        'attendance_filter': attendance_filter,
        'search_query': search_query,
        'grades': grades,
        'total_students': total_students,
        'excellent_count': excellent_count,
        'good_count': good_count,
        'average_count': average_count,
        'low_count': low_count,
        'avg_attendance': round(avg_attendance, 1),
        'section': 'education'
    }
    
    if request.GET.get('download') == 'excel':
        return generate_attendance_report_excel(request, context)

    page_obj, filter_query = paginate_queryset(request, education_records)
    context.update({
        'education_records': page_obj.object_list,
        'page_obj': page_obj,
        'filter_query': filter_query,
    })
    
    return render(request, 'children/education_attendance.html', context)


@login_required(login_url='admin_login')
def child_attendance_history(request, child_id):
    if not is_admin_user(request.user):
        messages.error(request, 'Access denied.')
        return redirect('index')

    child = get_object_or_404(Child, pk=child_id)
    attendance_records = Attendance.objects.filter(child=child).order_by('-date', '-pk')

    date_from = request.GET.get('date_from', '').strip()
    date_to = request.GET.get('date_to', '').strip()
    status_filter = request.GET.get('status', '').strip()
    per_page_options = (10, 30, 50)
    try:
        per_page = int(request.GET.get('per_page', 50))
    except (TypeError, ValueError):
        per_page = 50
    if per_page not in per_page_options:
        per_page = 50

    date_from_obj = None
    date_to_obj = None
    for value, key in ((date_from, 'from'), (date_to, 'to')):
        if not value:
            continue
        try:
            parsed_date = datetime.strptime(value, '%Y-%m-%d').date()
        except ValueError:
            continue
        if key == 'from':
            date_from_obj = parsed_date
        else:
            date_to_obj = parsed_date

    if date_from_obj:
        attendance_records = attendance_records.filter(date__gte=date_from_obj)
    if date_to_obj:
        attendance_records = attendance_records.filter(date__lte=date_to_obj)

    valid_statuses = {choice[0] for choice in Attendance.STATUS_CHOICES}
    if status_filter not in valid_statuses:
        status_filter = ''
    if status_filter:
        attendance_records = attendance_records.filter(status=status_filter)

    total_records = attendance_records.count()
    page_obj = Paginator(attendance_records, per_page).get_page(request.GET.get('page'))

    record_audit_log(
        request,
        'VIEW',
        'Attendance History',
        record_id=child.child_id,
        details=f'Viewed attendance history for: {child.full_name}',
    )

    return render(request, 'children/child_attendance_history.html', {
        'child': child,
        'attendance_records': page_obj.object_list,
        'page_obj': page_obj,
        'total_records': total_records,
        'date_from': date_from,
        'date_to': date_to,
        'status_filter': status_filter,
        'status_choices': Attendance.STATUS_CHOICES,
        'per_page': per_page,
        'per_page_options': per_page_options,
        'filters_active': bool(date_from_obj or date_to_obj or status_filter),
    })


def generate_attendance_report_excel(request, context):
    import openpyxl
    from django.http import HttpResponse
    
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Attendance Report"
    
    headers = ['Child ID', 'Child Name', 'Grade Level', 'School', 'Roll Number', 'Attendance %', 'Status', 'Academic Year']
    for col, header in enumerate(headers, 1):
        ws.cell(row=1, column=col, value=header)
        ws.cell(row=1, column=col).font = openpyxl.styles.Font(bold=True)
    
    for row, record in enumerate(context['education_records'], 2):
        ws.cell(row=row, column=1, value=record.child.child_id)
        ws.cell(row=row, column=2, value=record.child.full_name)
        ws.cell(row=row, column=3, value=record.grade_level)
        ws.cell(row=row, column=4, value=record.school_name)
        ws.cell(row=row, column=5, value=record.roll_number)
        ws.cell(row=row, column=6, value=float(record.attendance_percent))
        
        attendance = record.attendance_percent
        if attendance >= 90:
            status = 'Excellent'
        elif attendance >= 75:
            status = 'Good'
        elif attendance >= 60:
            status = 'Average'
        else:
            status = 'Low - Needs Attention'
        ws.cell(row=row, column=7, value=status)
        ws.cell(row=row, column=8, value=record.academic_year)
    
    for col in range(1, 9):
        ws.column_dimensions[openpyxl.utils.get_column_letter(col)].width = 20
    
    response = HttpResponse(content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    response['Content-Disposition'] = 'attachment; filename="attendance_report.xlsx"'
    wb.save(response)
    return response
