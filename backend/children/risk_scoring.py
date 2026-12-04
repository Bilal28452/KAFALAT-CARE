from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from staff_management.models import CareIncident

from .education_progress import (
    ATTENDANCE_REVIEW_THRESHOLD,
    LOW_SCORE_THRESHOLD,
    MIN_ATTENDANCE_DAYS,
    MIN_RESULTS_FOR_AVERAGE,
    MIN_SCORE_DROP_POINTS,
    analyze_education_progress,
)
from .models import Attendance, Child, EducationResult, HealthRecord

HEALTH_WINDOW_DAYS = 90
ACTIVITY_WINDOW_DAYS = 30
ACADEMIC_WINDOW_DAYS = 365
SCORING_METHOD = 'explainable_rules_v2'
MIN_SCORABLE_DOMAINS = 2
DOMAIN_WEIGHTS = {
    'health': 40,
    'education': 35,
    'wellbeing': 25,
}
HEALTH_PRIORITY_POINTS = {
    'routine': 0,
    'moderate': 8,
    'high': 18,
    'critical': 25,
}
ONGOING_CARE_POINTS = 5
OVERDUE_FOLLOWUP_POINTS = 5
OVERDUE_FOLLOWUP_CAP = 10
ILLNESS_PATTERN_MIN_COUNT = 2
ILLNESS_PATTERN_POINTS = 5
EDUCATION_SIGNAL_POINTS = {
    'ABSENCE_STREAK': 20,
    'LOW_ATTENDANCE': 15,
    'LOW_RECORDED_AVERAGE': 10,
    'SCORE_DECLINE': 10,
}
CONCERN_MOOD_MIN_COUNT = 3
CONCERN_MOOD_POINTS = 10
DISRUPTED_REST_MIN_COUNT = 3
DISRUPTED_REST_POINTS = 5
INCIDENT_SEVERITY_POINTS = {
    'low': 3,
    'moderate': 8,
    'high': 15,
    'urgent': 20,
}
RISK_LEVELS = (
    (60, 'high', 'Priority review'),
    (30, 'moderate', 'Review suggested'),
    (0, 'low', 'Routine review'),
)


def _scoring_guidance():
    return {
        'domains': [
            {
                'label': 'Health',
                'weight': DOMAIN_WEIGHTS['health'],
                'rules': [
                    (
                        'Highest recent health-record priority: '
                        f'routine {HEALTH_PRIORITY_POINTS["routine"]}, '
                        f'moderate {HEALTH_PRIORITY_POINTS["moderate"]}, '
                        f'high {HEALTH_PRIORITY_POINTS["high"]}, '
                        f'critical {HEALTH_PRIORITY_POINTS["critical"]} points.'
                    ),
                    f'Ongoing care or observation adds {ONGOING_CARE_POINTS} points.',
                    (
                        f'Each overdue follow-up adds {OVERDUE_FOLLOWUP_POINTS} points '
                        f'(maximum {OVERDUE_FOLLOWUP_CAP}).'
                    ),
                    (
                        f'{ILLNESS_PATTERN_MIN_COUNT} or more recent illness/emergency '
                        f'records add {ILLNESS_PATTERN_POINTS} points.'
                    ),
                ],
            },
            {
                'label': 'Education and attendance',
                'weight': DOMAIN_WEIGHTS['education'],
                'rules': [
                    f'The 3 latest recorded school days absent add {EDUCATION_SIGNAL_POINTS["ABSENCE_STREAK"]} points.',
                    (
                        f'Attendance below {ATTENDANCE_REVIEW_THRESHOLD}% across at '
                        f'least {MIN_ATTENDANCE_DAYS} recorded school days adds '
                        f'{EDUCATION_SIGNAL_POINTS["LOW_ATTENDANCE"]} points.'
                    ),
                    (
                        f'An average below {LOW_SCORE_THRESHOLD}% across at least '
                        f'{MIN_RESULTS_FOR_AVERAGE} valid results adds '
                        f'{EDUCATION_SIGNAL_POINTS["LOW_RECORDED_AVERAGE"]} points.'
                    ),
                    (
                        f'A drop of at least {MIN_SCORE_DROP_POINTS} percentage points '
                        f'between the 2 latest same-course results adds '
                        f'{EDUCATION_SIGNAL_POINTS["SCORE_DECLINE"]} points.'
                    ),
                ],
            },
            {
                'label': 'Daily care and incidents',
                'weight': DOMAIN_WEIGHTS['wellbeing'],
                'rules': [
                    (
                        f'{CONCERN_MOOD_MIN_COUNT} or more upset/unwell care entries '
                        f'add {CONCERN_MOOD_POINTS} points.'
                    ),
                    (
                        f'{DISRUPTED_REST_MIN_COUNT} or more restless/no-rest care '
                        f'entries add {DISRUPTED_REST_POINTS} points.'
                    ),
                    (
                        'Each open/reviewed behavior or safety incident adds points '
                        'by severity: '
                        f'low {INCIDENT_SEVERITY_POINTS["low"]}, '
                        f'moderate {INCIDENT_SEVERITY_POINTS["moderate"]}, '
                        f'high {INCIDENT_SEVERITY_POINTS["high"]}, '
                        f'urgent {INCIDENT_SEVERITY_POINTS["urgent"]}.'
                    ),
                ],
            },
        ],
        'minimum_domains': MIN_SCORABLE_DOMAINS,
        'normalization_note': (
            'Only domains with adequate recent records are included in the '
            'weighted calculation.'
        ),
        'risk_levels': [
            {
                'range': f'{RISK_LEVELS[0][0]}-100',
                'label': RISK_LEVELS[0][2],
            },
            {
                'range': f'{RISK_LEVELS[1][0]}-{RISK_LEVELS[0][0] - 1}',
                'label': RISK_LEVELS[1][2],
            },
            {
                'range': f'0-{RISK_LEVELS[1][0] - 1}',
                'label': RISK_LEVELS[2][2],
            },
        ],
    }


def _level_for_score(score):
    for threshold, level, label in RISK_LEVELS:
        if score >= threshold:
            return level, label
    return 'low', 'Routine review'


def score_child_wellbeing(child: Child, today=None):
    today = today or timezone.localdate()
    health_start = today - timedelta(days=HEALTH_WINDOW_DAYS - 1)
    activity_start = today - timedelta(days=ACTIVITY_WINDOW_DAYS - 1)
    academic_start = today - timedelta(days=ACADEMIC_WINDOW_DAYS - 1)

    health_records = list(
        HealthRecord.objects.filter(
            child=child,
            last_checkup__range=(health_start, today),
        ).order_by('last_checkup', 'pk')
    )
    attendance_records = list(
        Attendance.objects.filter(
            child=child,
            date__range=(activity_start, today),
        ).order_by('date', 'pk')
    )
    education_result_records = list(
        EducationResult.objects.filter(
            child=child,
            created_at__date__range=(academic_start, today),
            score__isnull=False,
        ).select_related('course').order_by('created_at', 'pk')
    )
    education_results = [
        result for result in education_result_records
        if Decimal('0') <= result.score <= Decimal('100')
    ]
    invalid_education_result_count = (
        len(education_result_records) - len(education_results)
    )
    care_logs = list(
        child.daily_care_logs.filter(date__range=(activity_start, today))
    )
    care_incidents = list(
        CareIncident.objects.filter(
            child=child,
            created_at__date__range=(activity_start, today),
            status__in=('open', 'reviewed'),
            category__in=('behavior', 'safety'),
        ).order_by('created_at', 'pk')
    )

    health_signals = []
    health_points = 0
    if health_records:
        highest_priority_record = max(
            health_records,
            key=lambda record: (
                HEALTH_PRIORITY_POINTS.get(record.priority_level, 0),
                record.last_checkup,
                record.pk,
            ),
        )
        health_points += HEALTH_PRIORITY_POINTS.get(
            highest_priority_record.priority_level,
            0,
        )
        if health_points:
            health_signals.append(
                f'A recent health record was marked '
                f'{highest_priority_record.get_priority_level_display().lower()} priority '
                f'on {highest_priority_record.last_checkup.isoformat()}.'
            )

        under_care_records = [
            record for record in health_records
            if record.status in {'under_care', 'medical_care', 'observation'}
        ]
        if under_care_records:
            health_points += ONGOING_CARE_POINTS
            health_signals.append(
                'A recent health record documents ongoing care or observation.'
            )

        overdue_followups = [
            record for record in health_records
            if record.follow_up_status == 'overdue'
            or (
                record.follow_up_status == 'pending'
                and record.follow_up_due is not None
                and record.follow_up_due < today
            )
        ]
        if overdue_followups:
            health_points += min(
                OVERDUE_FOLLOWUP_CAP,
                OVERDUE_FOLLOWUP_POINTS * len(overdue_followups),
            )
            health_signals.append(
                f'{len(overdue_followups)} health follow-up(s) are marked overdue '
                'or past their due date.'
            )

        illness_records = [
            record for record in health_records
            if record.record_type in {'illness', 'emergency'}
        ]
        if len(illness_records) >= ILLNESS_PATTERN_MIN_COUNT:
            health_points += ILLNESS_PATTERN_POINTS
            health_signals.append(
                f'{len(illness_records)} illness or emergency records were added '
                f'in the last {HEALTH_WINDOW_DAYS} days.'
            )
        health_points = min(health_points, DOMAIN_WEIGHTS['health'])
        if not health_signals:
            health_signals.append(
                'No predefined health-priority signals were found in recent records; '
                'this does not confirm the child is well.'
            )

    education = analyze_education_progress(
        education_results,
        attendance_records,
        today=today,
    )
    education_points = min(
        DOMAIN_WEIGHTS['education'],
        sum(
            EDUCATION_SIGNAL_POINTS.get(finding['code'], 0)
            for finding in education['findings']
        ),
    )
    education_signals = [
        finding['message'] for finding in education['findings']
    ]
    education_finding_codes = {
        finding['code'] for finding in education['findings']
    }
    results_by_course = {}
    for result in education_results:
        if result.course_id is not None:
            results_by_course[result.course_id] = (
                results_by_course.get(result.course_id, 0) + 1
            )
    has_comparable_course_results = any(
        result_count >= 2 for result_count in results_by_course.values()
    )
    education_available = (
        education['attendance_days'] >= MIN_ATTENDANCE_DAYS
        or education['scored_results'] >= MIN_RESULTS_FOR_AVERAGE
        or has_comparable_course_results
        or 'ABSENCE_STREAK' in education_finding_codes
    )
    education_data_notes = []
    if not education_available:
        education_data_notes.append(
            'Recent education review needs at least 5 attendance records, '
            '3 valid scored results, or 2 valid results in the same course.'
        )
    if invalid_education_result_count:
        education_data_notes.append(
            f'{invalid_education_result_count} out-of-range education score '
            f'record(s) were excluded; scores must be between 0 and 100.'
        )
    if education_available and not education_signals:
        education_signals.append(
            'No predefined attendance or academic decline signals were found; '
            'this does not confirm there are no support needs.'
        )

    wellbeing_signals = []
    wellbeing_points = 0
    concern_moods = sum(log.mood in {'upset', 'unwell'} for log in care_logs)
    disrupted_rest = sum(log.rest_status in {'restless', 'no_rest'} for log in care_logs)
    if concern_moods >= CONCERN_MOOD_MIN_COUNT:
        wellbeing_points += CONCERN_MOOD_POINTS
        wellbeing_signals.append(
            f'{concern_moods} daily-care entries recorded an upset or unwell mood '
            f'in the last {ACTIVITY_WINDOW_DAYS} days.'
        )
    if disrupted_rest >= DISRUPTED_REST_MIN_COUNT:
        wellbeing_points += DISRUPTED_REST_POINTS
        wellbeing_signals.append(
            f'{disrupted_rest} daily-care entries recorded restless or no rest '
            f'in the last {ACTIVITY_WINDOW_DAYS} days.'
        )

    if care_incidents:
        wellbeing_points += sum(
            INCIDENT_SEVERITY_POINTS.get(incident.severity, 0)
            for incident in care_incidents
        )
        wellbeing_signals.extend(
            f'An open/reviewed {incident.get_category_display().lower()} incident '
            f'was recorded with {incident.severity} severity on '
            f'{timezone.localdate(incident.created_at).isoformat()}.'
            for incident in care_incidents
        )
    wellbeing_points = min(wellbeing_points, DOMAIN_WEIGHTS['wellbeing'])
    wellbeing_available = (
        len(care_logs) >= CONCERN_MOOD_MIN_COUNT or bool(care_incidents)
    )
    if wellbeing_available and not wellbeing_signals:
        wellbeing_signals.append(
            f'{len(care_logs)} daily-care entries were available; no repeated '
            'mood or rest pattern was flagged.'
        )

    domains = [
        {
            'key': 'health',
            'label': 'Health',
            'available': bool(health_records),
            'record_count': len(health_records),
            'points': health_points,
            'weight': DOMAIN_WEIGHTS['health'],
            'signals': health_signals,
            'data_note': (
                '' if health_records else
                f'No health records were recorded in the last {HEALTH_WINDOW_DAYS} days.'
            ),
        },
        {
            'key': 'education',
            'label': 'Education and attendance',
            'available': education_available,
            'record_count': education['attendance_days'] + education['scored_results'],
            'points': education_points,
            'weight': DOMAIN_WEIGHTS['education'],
            'signals': education_signals,
            'data_note': ' '.join(education_data_notes),
        },
        {
            'key': 'wellbeing',
            'label': 'Daily care and incidents',
            'available': wellbeing_available,
            'record_count': len(care_logs) + len(care_incidents),
            'points': wellbeing_points,
            'weight': DOMAIN_WEIGHTS['wellbeing'],
            'signals': wellbeing_signals,
            'data_note': (
                '' if wellbeing_available else
                'Recent wellbeing review needs at least 3 daily-care entries '
                'or an open/reviewed behavior or safety incident.'
            ),
        },
    ]
    available_domains = [domain for domain in domains if domain['available']]
    missing_domains = [domain['label'] for domain in domains if not domain['available']]
    can_score = len(available_domains) >= MIN_SCORABLE_DOMAINS

    score = None
    risk_level = None
    risk_label = 'Insufficient data'
    if can_score:
        available_weight = sum(domain['weight'] for domain in available_domains)
        total_points = sum(domain['points'] for domain in available_domains)
        score = min(100, round(total_points / available_weight * 100))
        risk_level, risk_label = _level_for_score(score)

    if len(available_domains) == len(domains):
        data_coverage = 'Records available in all 3 domains'
    elif can_score:
        data_coverage = f'Partial coverage: {len(available_domains)} of 3 domains'
    else:
        data_coverage = (
            f'Insufficient coverage: {len(available_domains)} of 3 domains; '
            f'at least {MIN_SCORABLE_DOMAINS} are needed'
        )

    evidence_snapshot = {
        'method': SCORING_METHOD,
        'assessed_on': today.isoformat(),
        'domain_weights': dict(DOMAIN_WEIGHTS),
        'score': score,
        'risk_level': risk_level,
        'data_coverage': data_coverage,
        'missing_domains': missing_domains,
        'domains': [
            {
                'key': domain['key'],
                'available': domain['available'],
                'points': domain['points'],
                'weight': domain['weight'],
                'signals': domain['signals'],
            }
            for domain in domains
        ],
    }
    return {
        'can_score': can_score,
        'score': score,
        'risk_level': risk_level,
        'risk_label': risk_label,
        'domains': domains,
        'available_domain_count': len(available_domains),
        'missing_domains': missing_domains,
        'data_coverage': data_coverage,
        'method': 'Explainable rule-based baseline (not a trained Random Forest)',
        'assessment_note': (
            'This is an unvalidated review-priority score, not a diagnosis or a '
            'probability of harm. '
            'It uses recent recorded signals only; missing records are not evidence '
            'that a child is well. Staff must review the evidence and make all decisions.'
        ),
        'scoring_guidance': _scoring_guidance(),
        'evidence_snapshot': evidence_snapshot,
    }
