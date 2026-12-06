from datetime import timedelta

from django.utils import timezone


MIN_ATTENDANCE_DAYS = 5
MIN_RESULTS_FOR_AVERAGE = 3
MIN_SCORE_DROP_POINTS = 10
ATTENDANCE_REVIEW_THRESHOLD = 75
LOW_SCORE_THRESHOLD = 50


def analyze_education_progress(results, attendance_records, today=None):
    today = today or timezone.localdate()
    scored_results = sorted(
        (result for result in results if result.score is not None),
        key=lambda result: (result.created_at, result.pk),
    )
    window_start = today - timedelta(days=29)
    recorded_school_days = [
        record for record in attendance_records
        if window_start <= record.date <= today
        and record.status in {'present', 'late', 'absent'}
    ]

    findings = []
    data_notes = []

    def add_finding(finding, start, end):
        finding['method'] = 'Rule-based'
        finding['date_window'] = {
            'start': start.isoformat(),
            'end': end.isoformat(),
        }
        findings.append(finding)

    recent_school_days = sorted(
        recorded_school_days,
        key=lambda record: (record.date, record.pk),
    )
    if len(recent_school_days) >= 3 and all(
        record.status == 'absent' for record in recent_school_days[-3:]
    ):
        latest_absences = recent_school_days[-3:]
        add_finding({
            'code': 'ABSENCE_STREAK',
            'severity': 'high',
            'message': 'The three most recently recorded school days are marked absent.',
            'evidence': {
                'recorded_school_days': len(latest_absences),
                'dates': [record.date.isoformat() for record in latest_absences],
            },
        }, latest_absences[0].date, latest_absences[-1].date)

    if len(recorded_school_days) >= MIN_ATTENDANCE_DAYS:
        attended_days = sum(
            record.status in {'present', 'late'} for record in recorded_school_days
        )
        attendance_percent = attended_days / len(recorded_school_days) * 100
        if attendance_percent < ATTENDANCE_REVIEW_THRESHOLD:
            add_finding({
                'code': 'LOW_ATTENDANCE',
                'severity': 'medium',
                'message': (
                    f'Attendance is {attendance_percent:.1f}% across '
                    f'{len(recorded_school_days)} recorded school days in the last 30 days.'
                ),
                'evidence': {
                    'attendance_percent': round(attendance_percent, 1),
                    'attended_days': attended_days,
                    'recorded_school_days': len(recorded_school_days),
                    'window_days': 30,
                },
            }, window_start, today)
    else:
        data_notes.append(
            f'Attendance review needs at least {MIN_ATTENDANCE_DAYS} recorded school days '
            f'in the last 30 days ({len(recorded_school_days)} available).'
        )

    if len(scored_results) >= MIN_RESULTS_FOR_AVERAGE:
        average_score = sum(float(result.score) for result in scored_results) / len(scored_results)
        if average_score < LOW_SCORE_THRESHOLD:
            score_dates = [
                timezone.localtime(result.created_at).date()
                for result in scored_results
            ]
            add_finding({
                'code': 'LOW_RECORDED_AVERAGE',
                'severity': 'medium',
                'message': (
                    f'The average of {len(scored_results)} recorded scores is '
                    f'{average_score:.1f}%.'
                ),
                'evidence': {
                    'average_score': round(average_score, 1),
                    'scored_results': len(scored_results),
                    'review_threshold': LOW_SCORE_THRESHOLD,
                    'scores_used': [
                        {
                            'recorded_at': timezone.localtime(result.created_at).date().isoformat(),
                            'score': float(result.score),
                        }
                        for result in scored_results
                    ],
                },
            }, min(score_dates), max(score_dates))
    else:
        data_notes.append(
            f'Score-average review needs at least {MIN_RESULTS_FOR_AVERAGE} scored results '
            f'({len(scored_results)} available).'
        )

    results_by_course = {}
    for result in scored_results:
        if result.course_id is not None:
            results_by_course.setdefault(result.course_id, []).append(result)
    has_comparable_course_results = any(
        len(course_results) >= 2 for course_results in results_by_course.values()
    )
    if not has_comparable_course_results:
        data_notes.append('Subject trend review needs at least 2 scored results for the same course.')
    for course_results in results_by_course.values():
        if len(course_results) < 2:
            continue
        previous, latest = course_results[-2:]
        drop = float(previous.score) - float(latest.score)
        if drop >= MIN_SCORE_DROP_POINTS:
            course_name = latest.course.title if latest.course else 'Course'
            add_finding({
                'code': 'SCORE_DECLINE',
                'severity': 'medium',
                'message': (
                    f'{course_name} score decreased by {drop:.1f} percentage points '
                    'between the two latest recorded results.'
                ),
                'evidence': {
                    'course': course_name,
                    'previous_score': float(previous.score),
                    'latest_score': float(latest.score),
                    'previous_recorded_at': timezone.localtime(previous.created_at).date().isoformat(),
                    'latest_recorded_at': timezone.localtime(latest.created_at).date().isoformat(),
                    'drop_points': round(drop, 1),
                },
            }, timezone.localtime(previous.created_at).date(),
               timezone.localtime(latest.created_at).date())

    severity_order = {'high': 0, 'medium': 1, 'low': 2}
    findings.sort(key=lambda finding: severity_order[finding['severity']])
    return {
        'findings': findings,
        'data_notes': data_notes,
        'attendance_days': len(recorded_school_days),
        'scored_results': len(scored_results),
    }
