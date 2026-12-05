import logging

import requests
from django.conf import settings
from django.utils import timezone


logger = logging.getLogger(__name__)


def _anonymous_alias(index):
    letters = ''
    number = index + 1
    while number:
        number, remainder = divmod(number - 1, 26)
        letters = chr(ord('A') + remainder) + letters
    return f'Student {letters}'


def build_anonymous_students(children, window_start, today):
    students = []
    aliases = {}
    for index, child in enumerate(children):
        alias = _anonymous_alias(index)
        aliases[alias] = child
        scores = []
        for result in child.progress_results:
            if result.score is None:
                continue
            recorded_date = timezone.localtime(result.created_at).date()
            if window_start <= recorded_date <= today:
                scores.append({
                    'date': recorded_date.isoformat(),
                    'score': float(result.score),
                })
        attendance_by_date = {}
        for record in child.progress_attendance:
            if window_start <= record.date <= today:
                attendance_by_date[record.date] = record.status
        attendance = [
            {'date': record_date.isoformat(), 'status': status}
            for record_date, status in sorted(attendance_by_date.items())
        ]
        students.append({
            'alias': alias,
            'scores': scores,
            'attendance': attendance,
        })
    return students, aliases


def request_progress_analysis(students, today):
    api_key = getattr(settings, 'AI_SERVICE_API_KEY', '').strip()
    service_url = getattr(settings, 'AI_SERVICE_URL', '').rstrip('/')
    if not api_key or not service_url:
        return {'error': 'Progress ML analysis is not configured.'}

    try:
        response = requests.post(
            f'{service_url}/progress-analysis',
            headers={'X-API-Key': api_key},
            json={'as_of': today.isoformat(), 'students': students},
            timeout=12,
        )
        response.raise_for_status()
        result = response.json()
    except requests.HTTPError as error:
        status_code = error.response.status_code if error.response is not None else None
        logger.warning(
            'Progress AI service returned HTTP status %s', status_code
        )
        if status_code == 404:
            return {
                'error': (
                    'The progress AI endpoint is missing. Restart the AI service '
                    'to load the latest routes.'
                ),
            }
        if status_code == 401:
            return {
                'error': (
                    'The progress AI service rejected its API key. Verify that '
                    'Django and the AI service use the same AI_SERVICE_API_KEY.'
                ),
            }
        return {
            'error': f'The progress AI service returned HTTP {status_code}.'
        }
    except requests.RequestException as error:
        logger.warning(
            'Progress AI service request failed (%s)', type(error).__name__
        )
        return {'error': 'The progress AI service is unavailable.'}
    except ValueError:
        logger.warning('Progress AI service returned invalid JSON')
        return {'error': 'The progress AI service returned an invalid response.'}

    if not isinstance(result, dict):
        return {'error': 'The progress AI service returned an invalid response.'}
    findings = result.get('student_findings')
    expected_aliases = {student['alias'] for student in students}
    if (
        not isinstance(findings, list)
        or any(
            not isinstance(item, dict)
            or item.get('alias') not in expected_aliases
            or not isinstance(item.get('findings'), list)
            for item in findings
        )
        or {item['alias'] for item in findings} != expected_aliases
        or not isinstance(result.get('summary'), dict)
        or not isinstance(result.get('unusual_detection'), dict)
    ):
        return {'error': 'The progress AI service returned an invalid response.'}
    return result
