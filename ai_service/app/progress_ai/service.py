import json
import math
import re
from collections import defaultdict
from datetime import date, timedelta
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

import numpy as np
from flask import current_app
from sklearn.ensemble import IsolationForest
from sklearn.linear_model import LinearRegression


MIN_TREND_MONTHS = 3
MIN_ATTENDANCE_DAYS_PER_MONTH = 5
MIN_CHILDREN_FOR_ISOLATION_FOREST = 15
TREND_WINDOW_DAYS = 180
ALLOWED_ATTENDANCE_STATUSES = frozenset({'present', 'late', 'absent', 'leave'})
ALIAS_PATTERN = re.compile(r'^Student [A-Z]{1,3}$')
GEMINI_API_BASE = 'https://generativelanguage.googleapis.com/v1beta/models'
NUMBER_WORD_PATTERN = re.compile(
    r'\b(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|'
    r'eleven|twelve|first|second|third|fourth|fifth|sixth|seventh|'
    r'eighth|ninth|tenth|hundred|thousand|million|billion|half|quarter|'
    r'twice|double|triple|couple|pair|dozen|few|several|many|most|'
    r'majority|minority|all|none)\b',
    re.IGNORECASE,
)


class ProgressAnalysisError(ValueError):
    pass


class GeminiSummaryError(Exception):
    pass


def _parse_date(value, field_name):
    if not isinstance(value, str):
        raise ProgressAnalysisError(f'{field_name} must be an ISO date.')
    try:
        parsed = date.fromisoformat(value)
    except ValueError as error:
        raise ProgressAnalysisError(f'{field_name} must be an ISO date.') from error
    if parsed.isoformat() != value:
        raise ProgressAnalysisError(f'{field_name} must be an ISO date.')
    return parsed


def _validate_payload(payload):
    if not isinstance(payload, dict) or set(payload) - {'as_of', 'students'}:
        raise ProgressAnalysisError('A JSON object with only as_of and students is required.')

    as_of_value = payload.get('as_of', date.today().isoformat())
    as_of = _parse_date(as_of_value, 'as_of')
    students = payload.get('students')
    if not isinstance(students, list) or len(students) > 5000:
        raise ProgressAnalysisError('students must be a list of no more than 5000 records.')

    normalized_students = []
    aliases = set()
    for student in students:
        if not isinstance(student, dict) or set(student) != {'alias', 'scores', 'attendance'}:
            raise ProgressAnalysisError(
                'Each student record must contain only alias, scores, and attendance.'
            )
        alias = student['alias']
        if not isinstance(alias, str) or not ALIAS_PATTERN.fullmatch(alias) or alias in aliases:
            raise ProgressAnalysisError('Each student must have a unique anonymous alias.')
        aliases.add(alias)

        scores = student['scores']
        if not isinstance(scores, list) or len(scores) > 2000:
            raise ProgressAnalysisError('scores must be a list of no more than 2000 records.')
        normalized_scores = []
        for score in scores:
            if not isinstance(score, dict) or set(score) != {'date', 'score'}:
                raise ProgressAnalysisError('Each score must contain only date and score.')
            score_date = _parse_date(score['date'], 'score date')
            value = score['score']
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or not 0 <= value <= 100
            ):
                raise ProgressAnalysisError('Scores must be finite numbers from 0 to 100.')
            normalized_scores.append({'date': score_date, 'score': float(value)})

        attendance = student['attendance']
        if not isinstance(attendance, list) or len(attendance) > 2000:
            raise ProgressAnalysisError(
                'attendance must be a list of no more than 2000 records.'
            )
        normalized_attendance = []
        attendance_dates = set()
        for record in attendance:
            if not isinstance(record, dict) or set(record) != {'date', 'status'}:
                raise ProgressAnalysisError(
                    'Each attendance record must contain only date and status.'
                )
            attendance_date = _parse_date(record['date'], 'attendance date')
            if attendance_date in attendance_dates:
                raise ProgressAnalysisError(
                    'Attendance may contain only one record per date.'
                )
            attendance_dates.add(attendance_date)
            status = record['status']
            if not isinstance(status, str) or status not in ALLOWED_ATTENDANCE_STATUSES:
                raise ProgressAnalysisError('An attendance status is invalid.')
            normalized_attendance.append({'date': attendance_date, 'status': status})

        normalized_students.append({
            'alias': alias,
            'scores': normalized_scores,
            'attendance': normalized_attendance,
        })
    return as_of, normalized_students


def _month_index(value):
    return value.year * 12 + value.month - 1


def _fit_monthly_trend(points, value_key, metric, record_count):
    if len(points) < MIN_TREND_MONTHS:
        return None

    first_month = _month_index(date.fromisoformat(points[0]['month'] + '-01'))
    x_values = np.array([
        _month_index(date.fromisoformat(point['month'] + '-01')) - first_month
        for point in points
    ]).reshape(-1, 1)
    y_values = np.array([point[value_key] for point in points], dtype=float)
    model = LinearRegression().fit(x_values, y_values)
    slope = float(model.coef_[0])
    start_value = float(y_values[0])
    end_value = float(y_values[-1])

    if metric == 'Score':
        numbers = {
            'monthly_values': points,
            'start_month': points[0].get('month_label', points[0]['month']),
            'end_month': points[-1].get('month_label', points[-1]['month']),
            'source_records': record_count,
            'observations': len(points),
            'mean_score': round(float(y_values.mean()), 2),
            'start_score': round(start_value, 2),
            'end_score': round(end_value, 2),
            'change_points': round(end_value - start_value, 2),
            'slope_points_per_month': round(slope, 2),
        }
    else:
        numbers = {
            'monthly_values': points,
            'start_month': points[0].get('month_label', points[0]['month']),
            'end_month': points[-1].get('month_label', points[-1]['month']),
            'source_records': record_count,
            'observations': len(points),
            'mean_attendance_percent': round(float(y_values.mean()), 2),
            'start_attendance_percent': round(start_value, 2),
            'end_attendance_percent': round(end_value, 2),
            'change_percentage_points': round(end_value - start_value, 2),
            'slope_percentage_points_per_month': round(slope, 2),
        }

    overall_change = end_value - start_value
    if overall_change > 0.5:
        overall_direction = 'increased'
    elif overall_change < -0.5:
        overall_direction = 'decreased'
    else:
        overall_direction = 'stayed about the same'

    start_month = points[0].get('month_label', points[0]['month'])
    end_month = points[-1].get('month_label', points[-1]['month'])
    if metric == 'Score':
        message = (
            f'Monthly average scores {overall_direction} from {start_value:.1f}% '
            f'in {start_month} to {end_value:.1f}% in {end_month}.'
        )
        if max(y_values) - min(y_values) > 10:
            message += ' The monthly averages varied considerably.'
        action = (
            'Check the original score records, especially months with large changes. '
            'If they are accurate, this trend alone does not call for a specific action.'
        )
    else:
        message = (
            f'Monthly attendance averaged {float(y_values.mean()):.1f}%. '
            f'It {overall_direction} from {start_value:.1f}% in {start_month} '
            f'to {end_value:.1f}% in {end_month}.'
        )
        action = (
            'Check that the attendance register is complete and accurate for the '
            'months shown. If it is, discuss whether follow-up is needed with the '
            'assigned education staff.'
        )

    return {
        'method': 'ML trend',
        'metric': metric,
        'message': message,
        'action': action,
        'date_window': {},
        'numbers': numbers,
    }


def _score_trend(scores, window_start, as_of):
    monthly_scores = defaultdict(list)
    for record in scores:
        if window_start <= record['date'] <= as_of:
            monthly_scores[record['date'].strftime('%Y-%m')].append(record['score'])
    points = [
        {
            'month': month,
            'month_label': date.fromisoformat(month + '-01').strftime('%B %Y'),
            'score_count': len(values),
            'mean_score': round(sum(values) / len(values), 2),
        }
        for month, values in sorted(monthly_scores.items())
    ]
    finding = _fit_monthly_trend(points, 'mean_score', 'Score', sum(map(len, monthly_scores.values())))
    if finding:
        finding['date_window'] = {
            'start': window_start.isoformat(),
            'end': as_of.isoformat(),
        }
    return finding, len(points)


def _attendance_trend(attendance, window_start, as_of):
    monthly_records = defaultdict(list)
    for record in attendance:
        if (
            window_start <= record['date'] <= as_of
            and record['status'] in {'present', 'late', 'absent'}
        ):
            monthly_records[record['date'].strftime('%Y-%m')].append(record['status'])

    eligible_months = {
        month: statuses
        for month, statuses in monthly_records.items()
        if len(statuses) >= MIN_ATTENDANCE_DAYS_PER_MONTH
    }
    points = [
        {
            'month': month,
            'month_label': date.fromisoformat(month + '-01').strftime('%B %Y'),
            'recorded_school_days': len(statuses),
            'attended_days': sum(status in {'present', 'late'} for status in statuses),
            'attendance_percent': round(
                sum(status in {'present', 'late'} for status in statuses)
                / len(statuses) * 100,
                2,
            ),
        }
        for month, statuses in sorted(eligible_months.items())
    ]
    finding = _fit_monthly_trend(
        points,
        'attendance_percent',
        'Attendance',
        sum(map(len, eligible_months.values())),
    )
    if finding:
        finding['date_window'] = {
            'start': window_start.isoformat(),
            'end': as_of.isoformat(),
        }
    return finding, len(points), sum(map(len, eligible_months.values()))


def _analyze_students(as_of, students):
    window_start = as_of - timedelta(days=TREND_WINDOW_DAYS - 1)
    student_findings = []
    eligible_students = []

    for student in students:
        score_finding, score_months = _score_trend(
            student['scores'], window_start, as_of
        )
        attendance_finding, attendance_months, attendance_days = _attendance_trend(
            student['attendance'], window_start, as_of
        )
        findings = [
            finding for finding in (score_finding, attendance_finding) if finding
        ]
        data_notes = []
        if not score_finding:
            data_notes.append(
                f'Score trend needs at least {MIN_TREND_MONTHS} months with scored results; '
                f'{score_months} available.'
            )
        if not attendance_finding:
            data_notes.append(
                f'Attendance trend needs at least {MIN_TREND_MONTHS} months with at least '
                f'{MIN_ATTENDANCE_DAYS_PER_MONTH} recorded school days; '
                f'{attendance_months} eligible months available.'
            )
        student_result = {
            'alias': student['alias'],
            'findings': findings,
            'data_notes': data_notes,
            'eligible_for_unusual_detection': bool(score_finding and attendance_finding),
        }
        student_findings.append(student_result)
        if score_finding and attendance_finding:
            eligible_students.append({
                'result': student_result,
                'score': score_finding,
                'attendance': attendance_finding,
                'attendance_days': attendance_days,
            })

    unusual_detection = {
        'ran': False,
        'eligible_children': len(eligible_students),
        'minimum_children': MIN_CHILDREN_FOR_ISOLATION_FOREST,
        'message': (
            f'The comparison needs at least {MIN_CHILDREN_FOR_ISOLATION_FOREST} children '
            'with enough score and attendance history.'
        ),
    }
    if len(eligible_students) >= MIN_CHILDREN_FOR_ISOLATION_FOREST:
        features = np.array([
            [
                row['score']['numbers']['mean_score'],
                row['score']['numbers']['slope_points_per_month'],
                row['attendance']['numbers']['mean_attendance_percent'],
                row['attendance']['numbers']['slope_percentage_points_per_month'],
            ]
            for row in eligible_students
        ], dtype=float)
        model = IsolationForest(
            n_estimators=200,
            contamination='auto',
            random_state=42,
        )
        labels = model.fit_predict(features)
        anomaly_scores = model.decision_function(features)
        unusual_detection['ran'] = True
        unusual_detection['message'] = (
            f'The comparison used records from {len(eligible_students)} children. '
            'Any unusual pattern needs staff review.'
        )
        for index, label in enumerate(labels):
            if label != -1:
                continue
            row = eligible_students[index]
            row['result']['findings'].append({
                'method': 'Unusual pattern',
                'metric': 'Combined score and attendance',
                'message': (
                    'This student’s score-and-attendance pattern differs from the '
                    'comparison group. The result shows a difference, not its cause.'
                ),
                'action': (
                    'Check the original scores and attendance first. If they are '
                    'accurate, ask the assigned education staff to review and record '
                    'any follow-up or support needed. This finding needs staff review.'
                ),
                'date_window': {
                    'start': window_start.isoformat(),
                    'end': as_of.isoformat(),
                },
                'numbers': {
                    'isolation_forest_score': round(float(anomaly_scores[index]), 5),
                    'eligible_cohort_size': len(eligible_students),
                    'score_months': row['score']['numbers']['observations'],
                    'attendance_months': row['attendance']['numbers']['observations'],
                    'attendance_days_in_eligible_months': row['attendance_days'],
                    'score_mean': row['score']['numbers']['mean_score'],
                    'score_slope_points_per_month':
                        row['score']['numbers']['slope_points_per_month'],
                    'attendance_mean_percent':
                        row['attendance']['numbers']['mean_attendance_percent'],
                    'attendance_slope_percentage_points_per_month':
                        row['attendance']['numbers']['slope_percentage_points_per_month'],
                },
            })

    return {
        'window': {
            'start': window_start.isoformat(),
            'end': as_of.isoformat(),
            'days': TREND_WINDOW_DAYS,
        },
        'student_findings': student_findings,
        'unusual_detection': unusual_detection,
    }


def _summary_evidence(analysis):
    score_changes = []
    attendance_changes = []
    unusual_aliases = []
    for student in analysis['student_findings']:
        for finding in student['findings']:
            if finding['method'] == 'Unusual pattern':
                unusual_aliases.append(student['alias'])
            elif finding['metric'] == 'Score':
                score_changes.append(finding['numbers']['change_points'])
            elif finding['metric'] == 'Attendance':
                attendance_changes.append(
                    finding['numbers']['change_percentage_points']
                )

    def average(values):
        return round(sum(values) / len(values), 2) if values else None

    return {
        'date_window': analysis['window'],
        'children_reviewed': len(analysis['student_findings']),
        'score_trend_children': len(score_changes),
        'attendance_trend_children': len(attendance_changes),
        'eligible_for_unusual_detection':
            analysis['unusual_detection']['eligible_children'],
        'unusual_pattern_children': len(unusual_aliases),
        'unusual_detection_ran': analysis['unusual_detection']['ran'],
        'minimum_children_for_unusual_detection':
            analysis['unusual_detection']['minimum_children'],
        'average_score_change_points': average(score_changes),
        'average_attendance_change_percentage_points': average(attendance_changes),
        'unusual_aliases': unusual_aliases,
    }


def _fallback_summary(evidence):
    score_count = evidence['score_trend_children']
    attendance_count = evidence['attendance_trend_children']
    comparison_count = evidence['eligible_for_unusual_detection']
    unusual_count = evidence['unusual_pattern_children']
    score_label = 'student' if score_count == 1 else 'students'
    attendance_label = 'student' if attendance_count == 1 else 'students'
    comparison_label = 'student' if comparison_count == 1 else 'students'
    pattern_label = 'pattern' if unusual_count == 1 else 'patterns'
    if not evidence['unusual_detection_ran']:
        review_note = (
            'The group comparison did not run because it needs at least '
            f"{evidence['minimum_children_for_unusual_detection']} students "
            'with enough records.'
        )
    elif unusual_count:
        review_note = f'{unusual_count} unusual {pattern_label} need staff review.'
    else:
        review_note = 'The comparison did not identify an unusual pattern.'
    return (
        f"Monthly score summaries are available for {score_count} {score_label}; "
        f"attendance summaries for {attendance_count} {attendance_label}. "
        f"The comparison included {comparison_count} {comparison_label}. "
        f"{review_note} Check original records before deciding whether follow-up is needed."
    )


def _call_gemini_summary(evidence, api_key, model):
    summary_input = {
        'aggregate_numbers': {
            key: value
            for key, value in evidence.items()
            if key not in {'date_window', 'unusual_aliases'}
        },
        'date_window': evidence['date_window'],
        'anonymous_aliases': evidence['unusual_aliases'],
    }
    prompt = (
        "Summarize these progress-monitoring aggregates in one or two cautious "
        "sentences. Do not include any digits, numeric words, dates, child names, "
        "or identifiers. Do not diagnose, predict outcomes, infer causes, or make "
        "claims beyond the supplied aggregates. Use the exact phrase 'needs staff "
        "review' when referring to unusual patterns. Return only the summary.\n\n"
        f"Aggregate evidence: {json.dumps(summary_input, sort_keys=True)}"
    )
    body = {
        'systemInstruction': {
            'parts': [{
                'text': (
                    'You summarize anonymous aggregate education-monitoring evidence. '
                    'Never invent evidence or output numbers, dates, names, or IDs.'
                ),
            }],
        },
        'contents': [{'role': 'user', 'parts': [{'text': prompt}]}],
        'generationConfig': {'temperature': 0.1, 'maxOutputTokens': 160},
    }
    url = (
        f'{GEMINI_API_BASE}/{quote(model, safe="")}:generateContent?'
        f'{urlencode({"key": api_key})}'
    )
    request = Request(
        url,
        data=json.dumps(body).encode('utf-8'),
        headers={'Content-Type': 'application/json'},
        method='POST',
    )
    try:
        with urlopen(request, timeout=20) as response:
            result = json.loads(response.read(1_000_000).decode('utf-8'))
    except HTTPError as error:
        current_app.logger.warning(
            'Progress Gemini summary returned HTTP status %s', error.code
        )
        raise GeminiSummaryError('Gemini provider returned an HTTP error.') from None
    except (URLError, TimeoutError):
        current_app.logger.warning('Progress Gemini summary could not connect')
        raise GeminiSummaryError('Gemini provider is unavailable.') from None
    except (UnicodeDecodeError, json.JSONDecodeError):
        current_app.logger.warning('Progress Gemini summary returned invalid JSON')
        raise GeminiSummaryError('Gemini provider returned invalid JSON.') from None

    candidates = result.get('candidates', []) if isinstance(result, dict) else []
    if (
        not isinstance(candidates, list)
        or not candidates
        or not isinstance(candidates[0], dict)
    ):
        raise GeminiSummaryError('Gemini provider returned no summary.')
    content = candidates[0].get('content', {})
    parts = content.get('parts', []) if isinstance(content, dict) else []
    summary = ''.join(
        part.get('text', '')
        for part in parts
        if isinstance(part, dict) and isinstance(part.get('text'), str)
    ).strip()
    if (
        not summary
        or re.search(r'\d', summary)
        or NUMBER_WORD_PATTERN.search(summary)
        or re.search(r'\b(?:at risk|failing)\b', summary, re.IGNORECASE)
    ):
        raise GeminiSummaryError('Gemini summary contained unsupported numeric claims.')
    return summary


def _build_summary(analysis):
    evidence = _summary_evidence(analysis)
    fallback = _fallback_summary(evidence)
    summary = {'text': fallback, 'source': 'template', 'evidence': evidence}

    if not current_app.config.get('PROGRESS_GEMINI_ENABLED', False):
        return summary
    api_key = current_app.config.get('PROGRESS_GEMINI_API_KEY', '').strip()
    model = current_app.config.get('PROGRESS_GEMINI_MODEL', '').strip()
    if not api_key or not model or not re.fullmatch(r'[A-Za-z0-9._-]+', model):
        current_app.logger.warning(
            'Progress Gemini summary is enabled but not fully configured'
        )
        summary['source'] = 'template_fallback'
        return summary
    try:
        generated_text = _call_gemini_summary(evidence, api_key, model)
        if (
            evidence['unusual_pattern_children']
            and 'needs staff review' not in generated_text.lower()
        ):
            raise GeminiSummaryError('Gemini summary omitted required staff-review wording.')
        summary['text'] = generated_text
        summary['source'] = 'gemini'
    except GeminiSummaryError:
        current_app.logger.warning('Using template progress summary after Gemini failure')
        summary['source'] = 'template_fallback'
    return summary


def analyze_progress(payload):
    as_of, students = _validate_payload(payload)
    result = _analyze_students(as_of, students)
    result['summary'] = _build_summary(result)
    return result
