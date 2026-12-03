from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from calendar import monthrange

from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncMonth
from django.utils import timezone

from children.models import Attendance, Child, EducationResult, HealthRecord
from donations.models import Donation
from meals.models import MealRecord
from payments.models import Payment
from sponsorships.models import Sponsorship
from staff_management.models import LeaveRequest, SalaryRecord, StaffAttendance, StaffCoverage, StaffMember


@dataclass(frozen=True)
class ReportColumn:
    key: str
    label: str


@dataclass
class ReportData:
    title: str
    columns: tuple[ReportColumn, ...]
    rows: list[dict]
    summary: list[dict[str, str]]
    filter_description: str


def _columns(*items):
    return tuple(ReportColumn(key, label) for key, label in items)


def _range_filters(queryset, field, start, end):
    return queryset.filter(**{f'{field}__range': (start, end)})


def _count_by(queryset, field, **filters):
    grouped = queryset.filter(**filters).values(field).annotate(total=Count('pk'))
    return {row[field]: row['total'] for row in grouped}


def _status_counts(queryset, group_field, status_field, **filters):
    grouped = queryset.filter(**filters).values(group_field, status_field).annotate(total=Count('pk'))
    return {(row[group_field], row[status_field]): row['total'] for row in grouped}


def _currency_totals(rows, amount_key='amount', currency_key='currency'):
    totals = defaultdict(Decimal)
    for row in rows:
        totals[row[currency_key]] += row[amount_key] or Decimal('0')
    return dict(totals)


def _money_text(totals):
    if not totals:
        return 'PKR 0.00'
    return ' · '.join(f'{currency} {amount:,.2f}' for currency, amount in sorted(totals.items()))


def _month_bounds(year, month):
    return date(year, month, 1), date(year, month, monthrange(year, month)[1])


def _age_at(birth_date, as_of_date):
    if not birth_date:
        return None
    return as_of_date.year - birth_date.year - ((as_of_date.month, as_of_date.day) < (birth_date.month, birth_date.day))


def _filter_description(filters):
    parts = []
    if filters.get('month') and filters.get('year'):
        parts.append(date(filters['year'], filters['month'], 1).strftime('%B %Y'))
    elif filters.get('as_of_date'):
        parts.append(f"As of {filters['as_of_date'].isoformat()}")
    elif filters.get('year'):
        parts.append(str(filters['year']))
    elif filters.get('start_date') and filters.get('end_date'):
        parts.append(f"{filters['start_date'].isoformat()} to {filters['end_date'].isoformat()}")
    for key, label in (
        ('health_status', 'Health status'), ('priority', 'Priority'),
        ('academic_year', 'Academic year'), ('grade', 'Grade'),
        ('status', 'Status'), ('department', 'Department'), ('role', 'Position'),
    ):
        value = filters.get(key)
        if value:
            parts.append(f'{label}: {getattr(value, "name", value)}')
    for key, label in (('course', 'Course'), ('teacher', 'Teacher')):
        value = filters.get(key)
        if value:
            parts.append(f'{label}: {value}')
    return ' · '.join(parts) if parts else 'All available records'


def _report(title, columns, rows, summary, filters):
    return ReportData(title, columns, rows, summary, _filter_description(filters))


def monthly_progress(filters):
    start, end = _month_bounds(filters['year'], filters['month'])
    children = list(Child.objects.order_by('child_id'))
    attendance = _status_counts(Attendance.objects, 'child_id', 'status', date__range=(start, end))
    health = _count_by(HealthRecord.objects, 'child_id', last_checkup__range=(start, end))
    overdue = _count_by(
        HealthRecord.objects, 'child_id', follow_up_due__range=(start, end),
        follow_up_status__in=('pending', 'overdue'),
    )
    meals = _count_by(MealRecord.objects, 'child_id', date__range=(start, end))
    sponsorships = _count_by(Sponsorship.objects, 'child_id', start_date__range=(start, end))
    admissions = Child.objects.filter(admission_date__range=(start, end)).count()
    attendance_total = sum(attendance.values())
    health_total = sum(health.values())
    overdue_total = sum(overdue.values())
    meal_total = sum(meals.values())
    sponsorship_total = sum(sponsorships.values())
    rows = []
    for child in children:
        child_attendance = {status: attendance.get((child.pk, status), 0) for status, _ in Attendance.STATUS_CHOICES}
        rows.append({
            'child_id': child.child_id,
            'child': child.full_name,
            'admission_date': child.admission_date,
            'new_admission': 'Yes' if start <= child.admission_date <= end else 'No',
            'present': child_attendance['present'],
            'late': child_attendance['late'],
            'absent': child_attendance['absent'],
            'leave': child_attendance['leave'],
            'health_updates': health.get(child.pk, 0),
            'followups_due': overdue.get(child.pk, 0),
            'meal_logs': meals.get(child.pk, 0),
            'new_sponsorships': sponsorships.get(child.pk, 0),
        })
    return _report(
        'Monthly Progress Report',
        _columns(('child_id', 'Child ID'), ('child', 'Child'), ('admission_date', 'Admission date'),
                 ('new_admission', 'New admission'), ('present', 'Present days'), ('late', 'Late days'),
                 ('absent', 'Absent days'), ('leave', 'Leave days'), ('health_updates', 'Health updates'),
                 ('followups_due', 'Unresolved follow-ups due'), ('meal_logs', 'Meal logs'),
                 ('new_sponsorships', 'Sponsorships started')),
        rows,
        [
            {'label': 'Children', 'value': f'{len(children):,}'},
            {'label': 'New admissions', 'value': f'{admissions:,}'},
            {'label': 'Attendance records', 'value': f'{attendance_total:,}'},
            {'label': 'Health updates', 'value': f'{health_total:,}'},
            {'label': 'Unresolved follow-ups due', 'value': f'{overdue_total:,}'},
            {'label': 'Meal records', 'value': f'{meal_total:,}'},
            {'label': 'Sponsorships started', 'value': f'{sponsorship_total:,}'},
        ], filters,
    )


def children_demographics(filters):
    as_of = filters['as_of_date']
    children = list(Child.objects.order_by('child_id'))
    rows = []
    ages = []
    age_bands = defaultdict(int)
    breakdowns = {name: Counter() for name in ('gender', 'education', 'health', 'sponsorship')}
    for child in children:
        age = _age_at(child.date_of_birth, as_of)
        ages.append(age) if age is not None else None
        age_band = 'Unknown' if age is None else ('0–4' if age < 5 else '5–9' if age < 10 else '10–14' if age < 15 else '15–17' if age < 18 else '18+')
        age_bands[age_band] += 1
        education = getattr(child, 'education_record', None)
        gender_label = child.get_gender_display() or 'Not recorded'
        education_label = education.get_grade_level_display() if education and education.grade_level else (
            child.get_education_level_display() if child.education_level else 'Not recorded'
        )
        health_label = child.get_health_status_display()
        sponsorship_label = child.get_sponsor_status_display()
        breakdowns['gender'][gender_label] += 1
        breakdowns['education'][education_label] += 1
        breakdowns['health'][health_label] += 1
        breakdowns['sponsorship'][sponsorship_label] += 1
        rows.append({
            'child_id': child.child_id,
            'child': child.full_name,
            'age': age if age is not None else 'Not recorded',
            'age_band': age_band,
            'gender': gender_label,
            'education_level': education_label,
            'health_status': health_label,
            'sponsor_status': sponsorship_label,
        })
    average_age = f'{sum(ages) / len(ages):.1f}' if ages else 'Not available'
    sponsored = sum(1 for child in children if child.sponsor_status == 'sponsored')
    return _report(
        'Children Demographics',
        _columns(('child_id', 'Child ID'), ('child', 'Child'), ('age', 'Age'), ('age_band', 'Age band'),
                 ('gender', 'Gender'), ('education_level', 'Education'), ('health_status', 'Health status'),
                 ('sponsor_status', 'Sponsorship status')),
        rows,
        [
            {'label': 'Children', 'value': f'{len(children):,}'},
            {'label': 'Sponsored', 'value': f'{sponsored:,}'},
            {'label': 'Available', 'value': f'{len(children) - sponsored:,}'},
            {'label': 'Average age', 'value': average_age},
        ] + [{'label': f'Age {band}', 'value': f'{count:,}'} for band, count in sorted(age_bands.items())]
        + [{'label': f'By {name}', 'value': ' · '.join(f'{label}: {count:,}' for label, count in sorted(groups.items())) or 'No data'}
           for name, groups in breakdowns.items()],
        filters,
    )


def health_summary(filters):
    queryset = HealthRecord.objects.filter(last_checkup__range=(filters['start_date'], filters['end_date']))
    if filters.get('health_status'):
        queryset = queryset.filter(status=filters['health_status'])
    if filters.get('priority'):
        queryset = queryset.filter(priority_level=filters['priority'])
    records = list(queryset.select_related('child').order_by('-last_checkup', 'child__child_id'))
    rows = [{
        'child_id': record.child.child_id,
        'child': record.child.full_name,
        'date': record.last_checkup,
        'record_type': record.get_record_type_display(),
        'health_status': record.get_status_display(),
        'priority': record.get_priority_level_display(),
        'followup_due': record.follow_up_due or 'Not scheduled',
        'followup_status': record.get_follow_up_status_display(),
    } for record in records]
    today = timezone.localdate()
    due = sum(1 for record in records if record.follow_up_due and record.follow_up_due <= today and record.follow_up_status in {'pending', 'overdue'})
    urgent = sum(1 for record in records if record.priority_level in {'high', 'critical'})
    return _report(
        'Health Summary Report',
        _columns(('child_id', 'Child ID'), ('child', 'Child'), ('date', 'Record date'), ('record_type', 'Record type'),
                 ('health_status', 'Health status'), ('priority', 'Priority'), ('followup_due', 'Follow-up due'),
                 ('followup_status', 'Follow-up status')),
        rows,
        [
            {'label': 'Health records', 'value': f'{len(records):,}'},
            {'label': 'Children represented', 'value': f'{len({record.child_id for record in records}):,}'},
            {'label': 'High / critical priority', 'value': f'{urgent:,}'},
            {'label': 'Overdue follow-ups', 'value': f'{due:,}'},
        ], filters,
    )


def education_performance(filters):
    start, end = filters['start_date'], filters['end_date']
    queryset = EducationResult.objects.filter(created_at__date__range=(start, end)).select_related(
        'child', 'course', 'teacher', 'child__education_record', 'teacher__user',
    )
    if filters.get('academic_year'):
        queryset = queryset.filter(child__education_record__academic_year=filters['academic_year'])
    if filters.get('grade'):
        queryset = queryset.filter(child__education_record__grade_level=filters['grade'])
    if filters.get('course'):
        queryset = queryset.filter(course=filters['course'])
    if filters.get('teacher'):
        queryset = queryset.filter(teacher=filters['teacher'])
    results = list(queryset.order_by('child__child_id', 'created_at'))
    child_ids = {result.child_id for result in results}
    attendance = _status_counts(Attendance.objects, 'child_id', 'status', child_id__in=child_ids, date__range=(start, end)) if child_ids else {}
    by_child = {}
    for result in results:
        group = by_child.setdefault(result.child_id, {
            'child_id': result.child.child_id,
            'child': result.child.full_name,
            'academic_year': getattr(getattr(result.child, 'education_record', None), 'academic_year', 'Not recorded'),
            'grade': (result.child.education_record.get_grade_level_display() if getattr(result.child, 'education_record', None) and result.child.education_record.grade_level else 'Not recorded'),
            'scores': [], 'courses': set(), 'teachers': set(), 'results': 0,
        })
        if result.score is not None:
            group['scores'].append(result.score)
        if result.course:
            group['courses'].add(result.course.title)
        if result.teacher:
            group['teachers'].add(result.teacher.user.get_full_name() if result.teacher.user else result.teacher.staff_id)
        group['results'] += 1
    rows = []
    scores = [result.score for result in results if result.score is not None]
    attendance_records = 0
    attendance_present = 0
    for child_id, group in sorted(by_child.items(), key=lambda item: item[1]['child_id']):
        counts = {status: attendance.get((child_id, status), 0) for status, _ in Attendance.STATUS_CHOICES}
        count = sum(counts.values())
        attendance_records += count
        attendance_present += counts['present'] + counts['late']
        row_scores = group['scores']
        rows.append({
            'child_id': group['child_id'],
            'child': group['child'],
            'academic_year': group['academic_year'],
            'grade': group['grade'],
            'courses': ', '.join(sorted(group['courses'])) or 'Not recorded',
            'teachers': ', '.join(sorted(group['teachers'])) or 'Not recorded',
            'result_count': group['results'],
            'average_score': (sum(row_scores) / len(row_scores)).quantize(Decimal('0.01')) if row_scores else 'Not recorded',
            'attendance': f"{counts['present'] + counts['late']} / {count}" if count else 'No records',
        })
    avg_attendance = f'{attendance_present / attendance_records * 100:.1f}%' if attendance_records else 'Not available'
    avg_score = (sum(scores) / len(scores)).quantize(Decimal('0.01')) if scores else None
    return _report(
        'Education Performance',
        _columns(('child_id', 'Child ID'), ('child', 'Child'), ('academic_year', 'Academic year'), ('grade', 'Grade'),
                 ('courses', 'Courses'), ('teachers', 'Teachers'), ('result_count', 'Results'),
                 ('average_score', 'Average score (%)'), ('attendance', 'Present / recorded days')),
        rows,
        [
            {'label': 'Students with results', 'value': f'{len(rows):,}'},
            {'label': 'Results recorded', 'value': f'{len(results):,}'},
            {'label': 'Average score', 'value': f'{avg_score:.2f}%' if avg_score is not None else 'Not available'},
            {'label': 'Recorded attendance', 'value': f'{attendance_records:,}'},
            {'label': 'Present / late attendance', 'value': avg_attendance},
        ], filters,
    )


def financial_report(filters):
    start, end = filters['start_date'], filters['end_date']
    status_filter = filters.get('status')
    donations = Donation.objects.filter(donated_at__range=(start, end))
    if status_filter == 'settled':
        donations = donations.filter(status='completed')
    elif status_filter in {'pending', 'failed'}:
        donations = donations.filter(status=status_filter)
    records = []
    for donation in donations:
        records.append({
            'date': donation.donated_at,
            'reference': donation.receipt_number or f'DON-{donation.pk}',
            'source': 'Donation',
            'status': {'completed': 'Completed', 'pending': 'Pending', 'failed': 'Failed'}.get(donation.status, donation.status.title()),
            'amount': donation.amount,
            'currency': 'PKR',
            'purpose': donation.get_donation_type_display(),
        })
    payment_period = Q(status='paid', paid_at__date__range=(start, end)) | (~Q(status='paid') & Q(created_at__date__range=(start, end)))
    payments = Payment.objects.filter(
        purpose__in=(Payment.PURPOSE_SPONSORSHIP, Payment.PURPOSE_CHILD_NEEDS),
    ).filter(payment_period).select_related('sponsorship', 'child_contribution')
    if status_filter == 'settled':
        payments = payments.filter(status='paid')
    elif status_filter in {'pending', 'failed'}:
        payments = payments.filter(status=status_filter)
    for payment in payments:
        purpose = payment.get_purpose_display()
        linked = payment.sponsorship_id or (payment.child_contribution.sponsorship_id if payment.child_contribution_id else None)
        records.append({
            'date': payment.paid_at.date() if payment.status == 'paid' and payment.paid_at else payment.created_at.date(),
            'reference': str(payment.reference),
            'source': purpose,
            'status': {'paid': 'Paid', 'pending': 'Pending', 'failed': 'Failed'}.get(payment.status, payment.get_status_display()),
            'amount': payment.amount,
            'currency': payment.currency,
            'purpose': f'Sponsorship {linked}' if linked else purpose,
        })
    records.sort(key=lambda row: (row['date'], row['reference']), reverse=True)
    settled = _currency_totals([row for row in records if row['status'] in {'Completed', 'Paid'}])
    pending = _currency_totals([row for row in records if row['status'] == 'Pending'])
    failed = _currency_totals([row for row in records if row['status'] == 'Failed'])
    return _report(
        'Financial Report',
        _columns(('date', 'Date'), ('reference', 'Reference'), ('source', 'Source'), ('status', 'Status'),
                 ('amount', 'Amount'), ('currency', 'Currency'), ('purpose', 'Purpose')),
        records,
        [
            {'label': 'Transactions', 'value': f'{len(records):,}'},
            {'label': 'Received', 'value': _money_text(settled)},
            {'label': 'Pending', 'value': _money_text(pending)},
            {'label': 'Failed', 'value': _money_text(failed)},
        ], filters,
    )


def sponsorship_impact(filters):
    start, end = filters['start_date'], filters['end_date']
    queryset = Sponsorship.objects.filter(start_date__lte=end).filter(Q(ended_at__isnull=True) | Q(ended_at__gte=start))
    if filters.get('status'):
        queryset = queryset.filter(status=filters['status'])
    sponsorships = list(queryset.select_related('child').order_by('-start_date', 'sponsor_code'))
    sponsorship_ids = {item.pk for item in sponsorships}
    child_ids = {item.child_id for item in sponsorships if item.child_id}
    payments = Payment.objects.filter(
        status='paid', paid_at__date__range=(start, end),
    ).filter(
        Q(sponsorship_id__in=sponsorship_ids) | Q(child_contribution__sponsorship_id__in=sponsorship_ids),
    ).select_related('sponsorship', 'child_contribution') if sponsorship_ids else []
    contributions = defaultdict(lambda: defaultdict(Decimal))
    for payment in payments:
        sponsorship_id = payment.sponsorship_id or payment.child_contribution.sponsorship_id
        contributions[sponsorship_id][payment.currency] += payment.amount
    attendance = _count_by(Attendance.objects, 'child_id', child_id__in=child_ids, date__range=(start, end)) if child_ids else {}
    meals = _count_by(MealRecord.objects, 'child_id', child_id__in=child_ids, date__range=(start, end)) if child_ids else {}
    rows = []
    for item in sponsorships:
        rows.append({
            'sponsor_code': item.sponsor_code,
            'child_id': item.child.child_id if item.child else 'Unassigned',
            'child': item.child.full_name if item.child else 'Unassigned',
            'start_date': item.start_date,
            'end_date': item.ended_at or 'Ongoing',
            'status': item.get_status_display(),
            'monthly_amount': item.monthly_amount,
            'contributions': _money_text(contributions.get(item.pk, {})),
            'attendance_records': attendance.get(item.child_id, 0) if item.child_id else 0,
            'meal_records': meals.get(item.child_id, 0) if item.child_id else 0,
        })
    contribution_totals = defaultdict(Decimal)
    for totals in contributions.values():
        for currency, amount in totals.items():
            contribution_totals[currency] += amount
    return _report(
        'Sponsorship Impact',
        _columns(('sponsor_code', 'Sponsorship'), ('child_id', 'Child ID'), ('child', 'Child'), ('start_date', 'Started'),
                 ('end_date', 'Ended'), ('status', 'Status'), ('monthly_amount', 'Monthly commitment (PKR)'),
                 ('contributions', 'Payments received'), ('attendance_records', 'Attendance records'), ('meal_records', 'Meal records')),
        rows,
        [
            {'label': 'Sponsorships in period', 'value': f'{len(sponsorships):,}'},
            {'label': 'Active sponsorships', 'value': f'{sum(1 for item in sponsorships if item.status == "active"):,}'},
            {'label': 'Children supported', 'value': f'{len(child_ids):,}'},
            {'label': 'Verified contributions', 'value': _money_text(contribution_totals)},
            {'label': 'Attendance records', 'value': f'{sum(attendance.values()):,}'},
            {'label': 'Meal records', 'value': f'{sum(meals.values()):,}'},
        ], filters,
    )


def staff_performance(filters):
    start, end = filters['start_date'], filters['end_date']
    staff_query = StaffMember.objects.select_related('user').all()
    if filters.get('department'):
        staff_query = staff_query.filter(department=filters['department'])
    if filters.get('role'):
        staff_query = staff_query.filter(position=filters['role'])
    staff = list(staff_query.order_by('staff_id'))
    staff_ids = {item.pk for item in staff}
    attendance = _status_counts(StaffAttendance.objects, 'staff_id', 'status', staff_id__in=staff_ids, date__range=(start, end)) if staff_ids else {}
    leave_requests = LeaveRequest.objects.filter(staff_id__in=staff_ids, start_date__lte=end, end_date__gte=start) if staff_ids else []
    leaves = defaultdict(lambda: {'requests': 0, 'approved_days': 0})
    for leave in leave_requests:
        leaves[leave.staff_id]['requests'] += 1
        if leave.status == 'approved':
            leaves[leave.staff_id]['approved_days'] += (min(leave.end_date, end) - max(leave.start_date, start)).days + 1
    coverage = _count_by(
        StaffCoverage.objects,
        'absent_staff_id',
        absent_staff_id__in=staff_ids,
        start_date__lte=end,
        end_date__gte=start,
        status__in=(StaffCoverage.STATUS_OPEN, StaffCoverage.STATUS_ASSIGNED),
    ) if staff_ids else {}
    salaries = defaultdict(lambda: {'paid': Decimal('0.00'), 'records': 0})
    if staff_ids:
        salary_query = SalaryRecord.objects.filter(staff_id__in=staff_ids).filter(
            Q(year__gt=start.year) | Q(year=start.year, month__gte=start.month),
        ).filter(Q(year__lt=end.year) | Q(year=end.year, month__lte=end.month))
        for salary in salary_query:
            salaries[salary.staff_id]['records'] += 1
            salaries[salary.staff_id]['paid'] += salary.amount_paid or Decimal('0.00')
    rows = []
    totals = defaultdict(int)
    payroll_total = Decimal('0.00')
    for item in staff:
        counts = {status: attendance.get((item.pk, status), 0) for status, _ in StaffAttendance.STATUS_CHOICES}
        for status, count in counts.items():
            totals[status] += count
        payroll_total += salaries[item.pk]['paid']
        rows.append({
            'staff_id': item.staff_id,
            'staff': item.user.get_full_name() if item.user else 'No linked user',
            'position': item.position,
            'department': item.department,
            'employment_status': item.get_employment_status_display(),
            'present': counts['present'],
            'late': counts['late'],
            'absent': counts['absent'],
            'on_leave': counts['leave'],
            'half_day': counts['half_day'],
            'leave_requests': leaves[item.pk]['requests'],
            'approved_leave_days': leaves[item.pk]['approved_days'],
            'coverage_records': coverage.get(item.pk, 0),
            'payroll_paid': salaries[item.pk]['paid'],
        })
    return _report(
        'Staff Performance',
        _columns(('staff_id', 'Staff ID'), ('staff', 'Staff member'), ('position', 'Position'), ('department', 'Department'),
                 ('employment_status', 'Employment status'), ('present', 'Present'), ('late', 'Late'), ('absent', 'Absent'),
                 ('on_leave', 'On leave'), ('half_day', 'Half day'), ('leave_requests', 'Leave requests'),
                 ('approved_leave_days', 'Approved leave days'), ('coverage_records', 'Coverage assignments'),
                 ('payroll_paid', 'Payroll paid (PKR)')),
        rows,
        [
            {'label': 'Staff members', 'value': f'{len(staff):,}'},
            {'label': 'Attendance records', 'value': f'{sum(totals.values()):,}'},
            {'label': 'Absent days', 'value': f'{totals["absent"]:,}'},
            {'label': 'Coverage assignments', 'value': f'{sum(coverage.values()):,}'},
            {'label': 'Payroll paid (PKR)', 'value': f'PKR {payroll_total:,.2f}'},
        ], filters,
    )


def _monthly_counts(model, field, year, **filters):
    queryset = model.objects.filter(**{f'{field}__year': year}, **filters)
    grouped = queryset.annotate(month=TruncMonth(field)).values('month').annotate(total=Count('pk'))
    return {row['month'].month: row['total'] for row in grouped if row['month']}


def _monthly_amounts(queryset, date_field, year):
    grouped = queryset.annotate(month=TruncMonth(date_field)).values('month', 'currency').annotate(total=Sum('amount'))
    result = defaultdict(lambda: defaultdict(Decimal))
    for row in grouped:
        if row['month']:
            result[row['month'].month][row['currency']] += row['total'] or Decimal('0.00')
    return result


def annual_summary(filters):
    year = filters['year']
    admissions = _monthly_counts(Child, 'admission_date', year)
    health = _monthly_counts(HealthRecord, 'last_checkup', year)
    education = _monthly_counts(EducationResult, 'created_at', year)
    meals = _monthly_counts(MealRecord, 'date', year)
    sponsorships = _monthly_counts(Sponsorship, 'start_date', year)
    staff_days = _monthly_counts(StaffAttendance, 'date', year)
    donations = list(Donation.objects.filter(donated_at__year=year, status='completed').values('donated_at', 'amount'))
    donation_amounts = defaultdict(lambda: defaultdict(Decimal))
    for item in donations:
        donation_amounts[item['donated_at'].month]['PKR'] += item['amount']
    payments = Payment.objects.filter(
        purpose__in=(Payment.PURPOSE_SPONSORSHIP, Payment.PURPOSE_CHILD_NEEDS), status='paid', paid_at__year=year,
    )
    payment_amounts = _monthly_amounts(payments, 'paid_at', year)
    rows = []
    received_by_currency = defaultdict(Decimal)
    for month in range(1, 13):
        totals = defaultdict(Decimal, donation_amounts[month])
        for currency, amount in payment_amounts[month].items():
            totals[currency] += amount
        for currency, amount in totals.items():
            received_by_currency[currency] += amount
        rows.append({
            'month': date(year, month, 1).strftime('%B'),
            'admissions': admissions.get(month, 0),
            'health_updates': health.get(month, 0),
            'education_results': education.get(month, 0),
            'meal_records': meals.get(month, 0),
            'sponsorships_started': sponsorships.get(month, 0),
            'staff_attendance': staff_days.get(month, 0),
            'received': _money_text(totals),
        })
    totals = {
        'admissions': sum(admissions.values()),
        'health_updates': sum(health.values()),
        'education_results': sum(education.values()),
        'meal_records': sum(meals.values()),
        'sponsorships_started': sum(sponsorships.values()),
        'staff_attendance': sum(staff_days.values()),
    }
    return _report(
        'Annual Summary',
        _columns(('month', 'Month'), ('admissions', 'New admissions'), ('health_updates', 'Health updates'),
                 ('education_results', 'Education results'), ('meal_records', 'Meal records'),
                 ('sponsorships_started', 'Sponsorships started'), ('staff_attendance', 'Staff attendance records'),
                 ('received', 'Received')),
        rows,
        [
            {'label': 'New admissions', 'value': f'{totals["admissions"]:,}'},
            {'label': 'Health updates', 'value': f'{totals["health_updates"]:,}'},
            {'label': 'Education results', 'value': f'{totals["education_results"]:,}'},
            {'label': 'Meal records', 'value': f'{totals["meal_records"]:,}'},
            {'label': 'Sponsorships started', 'value': f'{totals["sponsorships_started"]:,}'},
            {'label': 'Staff attendance records', 'value': f'{totals["staff_attendance"]:,}'},
            {'label': 'Received', 'value': _money_text(received_by_currency)},
        ], filters,
    )


BUILDERS = {
    'monthly_progress': monthly_progress,
    'children_demographics': children_demographics,
    'health_summary': health_summary,
    'education_performance': education_performance,
    'financial': financial_report,
    'sponsorship_impact': sponsorship_impact,
    'staff_performance': staff_performance,
    'annual_summary': annual_summary,
}


def build_report(definition, filters):
    return BUILDERS[definition.builder](filters)
