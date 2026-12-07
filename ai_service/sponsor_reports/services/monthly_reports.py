import json
import logging
import re
from datetime import date, timedelta

import requests
from django.conf import settings
from django.db.models import Avg, Count, Q

from children.models import Attendance, EducationResult
from meals.models import MealRecord
from staff_management.models import DailyCareLog


logger = logging.getLogger(__name__)


def month_bounds(month):
    """Return the first day of this month and the first day of the next month."""
    first_day = date(month.year, month.month, 1)
    if month.month == 12:
        next_month = date(month.year + 1, 1, 1)
    else:
        next_month = date(month.year, month.month + 1, 1)
    previous_month = first_day - timedelta(days=1)
    previous_month = date(previous_month.year, previous_month.month, 1)
    return first_day, next_month, previous_month


def _score_statistics(child, start, end):
    return EducationResult.objects.filter(
        child=child,
        score__isnull=False,
        created_at__date__gte=start,
        created_at__date__lt=end,
    ).aggregate(average=Avg('score'), result_count=Count('pk'))


def collect_monthly_data(child, month):
    """Collect only aggregate fields that are safe for a sponsor report.

    Daily care and meal rows are counted without reading their notes, statuses,
    food details, mood, hygiene, rest, or other personal fields.
    """
    start, end, previous_start = month_bounds(month)

    attendance = Attendance.objects.filter(
        child=child,
        date__gte=start,
        date__lt=end,
    ).aggregate(
        recorded_days=Count('pk'),
        attended_days=Count('pk', filter=Q(status__in=('present', 'late'))),
    )
    recorded_days = attendance['recorded_days'] or 0
    attended_days = attendance['attended_days'] or 0
    attendance_rate = (
        round(attended_days * 100 / recorded_days, 1)
        if recorded_days else None
    )

    current_scores = _score_statistics(child, start, end)
    previous_scores = _score_statistics(child, previous_start, start)
    current_average = current_scores['average']
    previous_average = previous_scores['average']
    current_average = round(float(current_average), 1) if current_average is not None else None
    previous_average = round(float(previous_average), 1) if previous_average is not None else None

    return {
        'month': start.strftime('%Y-%m'),
        'attendance': {
            'recorded_days': recorded_days,
            'attended_days': attended_days,
            'rate_percent': attendance_rate,
        },
        'score_changes': {
            'previous_month_average': previous_average,
            'current_month_average': current_average,
            'change_points': (
                round(current_average - previous_average, 1)
                if current_average is not None and previous_average is not None
                else None
            ),
            'current_result_count': current_scores['result_count'] or 0,
        },
        'activities': {
            'logged_entries': DailyCareLog.objects.filter(
                child=child,
                date__gte=start,
                date__lt=end,
            ).count(),
        },
        'meals': {
            'logged_entries': MealRecord.objects.filter(
                child=child,
                date__gte=start,
                date__lt=end,
            ).count(),
        },
    }


def _available_source_count(data):
    return sum((
        data['attendance']['recorded_days'] > 0,
        data['score_changes']['current_result_count'] > 0,
        data['activities']['logged_entries'] > 0,
        data['meals']['logged_entries'] > 0,
    ))


def _fallback_summary(data):
    month = date.fromisoformat(f"{data['month']}-01")
    paragraphs = [
        f"Monthly progress overview — {month:%B %Y}",
        (
            'This update is based only on the aggregate records available for the month. '
            'It describes what was recorded and does not draw conclusions about information '
            'that was not provided.'
        ),
    ]
    attendance = data['attendance']
    if attendance['recorded_days']:
        paragraphs.append(
            'Attendance records were available for '
            f"{attendance['recorded_days']} day(s). Of those, "
            f"{attendance['attended_days']} were marked present or late, "
            f"giving a recorded attendance rate of {attendance['rate_percent']:.1f}%."
        )
    else:
        paragraphs.append(
            'Attendance: No attendance records were available for this month, so no monthly '
            'attendance rate can be reported.'
        )

    scores = data['score_changes']
    if scores['current_result_count']:
        if scores['change_points'] is not None:
            direction = 'increased' if scores['change_points'] > 0 else 'decreased'
            if scores['change_points'] == 0:
                direction = 'was unchanged'
            score_paragraph = (
                f"Learning records include {scores['current_result_count']} scored result(s). "
                f"The monthly average {direction} from "
                f"{scores['previous_month_average']:.1f}% to "
                f"{scores['current_month_average']:.1f}% "
                f"({scores['change_points']:+.1f} percentage points)."
            )
        else:
            score_paragraph = (
                f"Learning records include {scores['current_result_count']} scored result(s), "
                f"with a monthly average of {scores['current_month_average']:.1f}%. "
                'A previous-month average was not available, so a change cannot be calculated.'
            )
        paragraphs.append(score_paragraph)
    else:
        paragraphs.append('Learning: No scored education results were recorded this month.')

    activity_count = data['activities']['logged_entries']
    paragraphs.append(
        f"Routine activities: {activity_count} daily care entr{'y' if activity_count == 1 else 'ies'} "
        'were recorded. The report uses only the entry count and does not include personal notes.'
    )
    meal_count = data['meals']['logged_entries']
    paragraphs.append(
        f"Meal records: {meal_count} entr{'y' if meal_count == 1 else 'ies'} were logged. "
        'This count confirms record coverage only; meal details and individual meal outcomes are not included.'
    )
    if _available_source_count(data) < 2:
        paragraphs.append('There is limited recorded information for a broader monthly comparison.')
    return '\n\n'.join(paragraphs)


def _gemini_summary(data):
    api_key = getattr(settings, 'GEMINI_API_KEY', '').strip()
    model = getattr(
        settings,
        'MONTHLY_SPONSOR_REPORTS_GEMINI_MODEL',
        'gemini-3.5-flash-lite',
    ).strip()
    if (
        not getattr(settings, 'MONTHLY_SPONSOR_REPORTS_GEMINI_ENABLED', False)
        or not api_key
        or not re.fullmatch(r'[A-Za-z0-9._-]+', model)
    ):
        return None

    # This payload is deliberately constructed from the aggregate-only dict.
    model_input = {
        'child_alias': 'Child A',
        'month': data['month'],
        'attendance': data['attendance'],
        'score_changes': data['score_changes'],
        'activities': data['activities'],
        'meals': data['meals'],
    }
    prompt = (
        'Write a warm, clear monthly progress narrative for the sponsor using these four '
        'labeled sections: Monthly overview, Learning, Attendance and activities, and Meal records. '
        'Use about 100 to 150 words in complete, natural sentences. Do not make a list of raw statistics. '
        'Use the alias only as context and do not include it in the finished report. '
        'Use only the aggregate numbers in the supplied JSON. Never invent facts, '
        'infer causes, add names or IDs, or mention any '
        'information that is not present in the JSON. If a value is null or '
        'a record count is zero, say that the corresponding information was '
        'not recorded; do not estimate it. Describe score changes only when '
        'both monthly averages are present. Do not infer attendance, participation, '
        'effort, wellbeing, meal quality, or progress from meal/activity counts. '
        'State that counts show record coverage only. Put each metric and every number '
        'in one section only: Monthly overview gives scope without repeating figures; '
        'Learning gives score count, averages, and change once; Attendance and activities '
        'gives those counts and rate once; Meal records gives the meal count once. '
        'Never repeat the score comparison in the overview. Avoid filler and phrases like '
        '"utilizing result counts" or "which reflects". Use plain text.\n\n'
        f"DATA: {json.dumps(model_input, sort_keys=True)}"
    )
    endpoint = (
        'https://generativelanguage.googleapis.com/v1beta/models/'
        f'{model}:generateContent'
    )
    try:
        response = requests.post(
            endpoint,
            headers={
                'x-goog-api-key': api_key,
                'Content-Type': 'application/json',
            },
            json={
                'contents': [{'parts': [{'text': prompt}]}],
                'generationConfig': {
                    'temperature': 0.2,
                    'maxOutputTokens': 350,
                },
            },
            timeout=10,
        )
        response.raise_for_status()
        body = response.json()
        parts = body['candidates'][0]['content']['parts']
        generated = '\n'.join(
            part['text'].strip()
            for part in parts
            if isinstance(part.get('text'), str) and part['text'].strip()
        )
        word_count = len(generated.split())
        if not generated or word_count < 70 or word_count > 260:
            logger.warning('Gemini monthly sponsor report returned an unusable narrative length.')
            return None
        return generated[:8000]
    except (
        requests.RequestException,
        AttributeError,
        KeyError,
        IndexError,
        TypeError,
        ValueError,
    ) as error:
        logger.warning('Gemini monthly sponsor report failed (%s).', type(error).__name__)
        return None


def generate_monthly_summary(data):
    """Use Gemini only when enabled and there are multiple data sources."""
    return generate_monthly_summary_with_source(data)[0]


def generate_monthly_summary_with_source(data):
    """Return a sponsor-safe narrative and whether Gemini produced it."""
    if _available_source_count(data) >= 2:
        summary = _gemini_summary(data)
        if summary:
            return summary, 'gemini'
    return _fallback_summary(data), 'fallback'
