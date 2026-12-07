"""Build child risk-model inputs and request an AI-service prediction."""

from datetime import timedelta
import logging
import re

import requests
from django.conf import settings
from django.utils import timezone

from staff_management.models import CareIncident, DailyCareLog

from .models import Attendance, Child, EducationResult, HealthRecord


logger = logging.getLogger(__name__)

FEATURES = (
    'age',
    'attendance',
    'avg_marks',
    'marks_trend',
    'illness_count',
    'weight_change',
    'bmi',
    'incidents',
    'behaviour_rating',
    'sleep_issues',
    'chronic_condition',
    'months_in_orphanage',
)
CLASS_LEVELS = {
    'Low': ('low', 'Routine review'),
    'Medium': ('moderate', 'Review suggested'),
    'High': ('high', 'Priority review'),
}
MOOD_RATINGS = {
    'happy': 5,
    'calm': 4,
    'upset': 2,
}
WEIGHT_PATTERN = re.compile(
    r'^\s*(\d+(?:[.,]\d+)?)\s*(?:kg|kgs|kilograms?)?\s*$',
    re.IGNORECASE,
)
HEIGHT_PATTERN = re.compile(
    r'^\s*(\d+(?:[.,]\d+)?)\s*(cm|centimeters?|m|meters?)?\s*$',
    re.IGNORECASE,
)

FEATURE_LABELS = {
    'age': ('Age', 'Date of birth'),
    'attendance': ('Attendance', 'Attendance records from the last 30 days'),
    'avg_marks': ('Average marks', 'Valid education results from the last 365 days'),
    'marks_trend': ('Marks trend', 'Latest two scores for the same course'),
    'illness_count': ('Recent illness records', 'Illness and emergency records from the last 90 days'),
    'weight_change': ('Weight change', 'Earliest and latest valid weights from the last 365 days'),
    'bmi': ('BMI', 'Most recent health record with valid weight and height'),
    'incidents': ('Behavior and safety incidents', 'Open or reviewed incidents from the last 30 days'),
    'behaviour_rating': ('Mood-derived behavior input', 'Latest mapped mood from a daily-care log in the last 30 days'),
    'sleep_issues': ('Sleep issue indicator', 'Daily-care rest records from the last 30 days'),
    'chronic_condition': ('Chronic-condition indicator', 'No structured chronic-condition field is available'),
    'months_in_orphanage': ('Months in care', 'Admission date'),
}


def _weight_kg(value):
    if not value:
        return None
    match = WEIGHT_PATTERN.fullmatch(value)
    if not match:
        return None
    try:
        result = float(match.group(1).replace(',', '.'))
    except ValueError:
        return None
    return result if result > 0 else None


def _height_m(value):
    if not value:
        return None
    match = HEIGHT_PATTERN.fullmatch(value)
    if not match:
        return None
    try:
        height = float(match.group(1).replace(',', '.'))
    except ValueError:
        return None
    unit = (match.group(2) or 'cm').lower()
    if unit in {'m', 'meter', 'meters'}:
        return height if height > 0 else None
    return height / 100 if height > 0 else None


def _age_on(date_of_birth, today):
    age = today.year - date_of_birth.year
    if (today.month, today.day) < (date_of_birth.month, date_of_birth.day):
        age -= 1
    return age


def _months_between(start, end):
    months = (end.year - start.year) * 12 + end.month - start.month
    if end.day < start.day:
        months -= 1
    return max(0, months)


def _display_value(value):
    if value is None:
        return 'Not available; model will impute'
    if isinstance(value, float):
        return f'{value:.1f}'
    return str(value)


def build_child_risk_inputs(child: Child, today=None):
    """Derive anonymous numeric inputs without sending child identifiers."""
    today = today or timezone.localdate()
    activity_start = today - timedelta(days=29)
    health_start = today - timedelta(days=89)
    academic_start = today - timedelta(days=364)

    values = {name: None for name in FEATURES}
    source_notes = []

    if child.date_of_birth:
        age = _age_on(child.date_of_birth, today)
        if 5 <= age <= 17:
            values['age'] = age
        else:
            source_notes.append('Age is outside the model training range (5–17) and was omitted.')
    if child.admission_date:
        months_in_care = _months_between(child.admission_date, today)
        if months_in_care <= 240:
            values['months_in_orphanage'] = months_in_care
        else:
            source_notes.append('Time in care is outside the model training range (0–240 months) and was omitted.')

    attendance_records = list(Attendance.objects.filter(
        child=child,
        date__range=(activity_start, today),
        status__in=('present', 'late', 'absent'),
    ).order_by('date', 'pk'))
    if attendance_records:
        attended = sum(record.status in {'present', 'late'} for record in attendance_records)
        attendance_percent = attended / len(attendance_records) * 100
        if 30 <= attendance_percent <= 100:
            values['attendance'] = round(attendance_percent, 2)
        else:
            source_notes.append('Attendance percentage is outside the model training range (30–100) and was omitted.')

    education_results = list(EducationResult.objects.filter(
        child=child,
        created_at__date__range=(academic_start, today),
        score__isnull=False,
    ).select_related('course').order_by('created_at', 'pk'))
    valid_results = [
        result for result in education_results
        if 0 <= float(result.score) <= 100
    ]
    if valid_results:
        average_marks = sum(float(result.score) for result in valid_results) / len(valid_results)
        if 10 <= average_marks <= 100:
            values['avg_marks'] = round(average_marks, 2)
        else:
            source_notes.append('Average marks are outside the model training range (10–100) and were omitted.')

    results_by_course = {}
    for result in valid_results:
        if result.course_id is not None:
            results_by_course.setdefault(result.course_id, []).append(result)
    comparable_courses = [
        results for results in results_by_course.values() if len(results) >= 2
    ]
    if comparable_courses:
        latest_course_results = max(
            comparable_courses,
            key=lambda results: (results[-1].created_at, results[-1].pk),
        )
        previous, latest = latest_course_results[-2:]
        values['marks_trend'] = max(
            -15.0,
            min(15.0, float(latest.score) - float(previous.score)),
        )

    health_records = list(HealthRecord.objects.filter(
        child=child,
        last_checkup__range=(academic_start, today),
    ).order_by('last_checkup', 'pk'))
    values['illness_count'] = HealthRecord.objects.filter(
        child=child,
        last_checkup__range=(health_start, today),
        record_type__in=('illness', 'emergency'),
    ).count()

    weight_records = [
        (record.last_checkup, _weight_kg(record.weight))
        for record in health_records
        if _weight_kg(record.weight) is not None
    ]
    if len(weight_records) >= 2:
        first_weight = weight_records[0][1]
        latest_weight = weight_records[-1][1]
        change_percent = (latest_weight - first_weight) / first_weight * 100
        if -30 <= change_percent <= 30:
            values['weight_change'] = round(change_percent, 2)
        else:
            source_notes.append('Weight change is outside the model training range (-30–30%) and was omitted.')

    for record in reversed(health_records):
        weight = _weight_kg(record.weight)
        height = _height_m(record.height)
        if weight is not None and height is not None:
            bmi = weight / (height * height)
            if 10 <= bmi <= 40:
                values['bmi'] = round(bmi, 2)
            else:
                source_notes.append('BMI is outside the model training range (10–40) and was omitted.')
            break

    incidents = CareIncident.objects.filter(
        child=child,
        created_at__date__range=(activity_start, today),
        status__in=('open', 'reviewed'),
        category__in=('behavior', 'safety'),
    )
    values['incidents'] = incidents.count()

    care_logs = list(DailyCareLog.objects.filter(
        child=child,
        date__range=(activity_start, today),
    ).order_by('date', 'pk'))
    if care_logs:
        for log in reversed(care_logs):
            if log.mood in MOOD_RATINGS:
                values['behaviour_rating'] = MOOD_RATINGS[log.mood]
                source_notes.append(
                    'The behavior input is an ordinal proxy from the latest '
                    'recorded mood (happy 5, calm 4, upset 2), not a staff-rated '
                    'behavior score.'
                )
                break
        values['sleep_issues'] = int(any(
            log.rest_status in {'restless', 'no_rest'} for log in care_logs
        ))

    # There is no structured chronic-condition field; never infer one from free text.
    values['chronic_condition'] = None

    inputs = []
    for name in FEATURES:
        label, source = FEATURE_LABELS[name]
        inputs.append({
            'name': name,
            'label': label,
            'value': values[name],
            'display_value': _display_value(values[name]),
            'source': source,
            'available': values[name] is not None,
        })
    available_count = sum(value is not None for value in values.values())
    return {
        'features': values,
        'inputs': inputs,
        'available_count': available_count,
        'total_count': len(FEATURES),
        'missing_inputs': [item['label'] for item in inputs if not item['available']],
        'source_notes': source_notes,
    }


def request_child_risk_prediction(features):
    api_key = getattr(settings, 'AI_SERVICE_API_KEY', '').strip()
    service_url = getattr(settings, 'AI_SERVICE_URL', '').rstrip('/')
    if not api_key or not service_url:
        return {'error': 'The child risk AI service is not configured.'}

    try:
        response = requests.post(
            f'{service_url}/predict-risk',
            headers={'X-API-Key': api_key},
            json=features,
            timeout=(3, 12),
        )
        response.raise_for_status()
        result = response.json()
    except requests.HTTPError as error:
        status_code = error.response.status_code if error.response is not None else None
        logger.warning('Child risk AI service returned HTTP status %s', status_code)
        if status_code == 503:
            return {'error': 'The child risk model is not trained or is unavailable.'}
        if status_code == 401:
            return {'error': 'The child risk AI service rejected its API key.'}
        if status_code == 404:
            return {'error': 'The AI service is running without the child risk endpoint. Restart it.'}
        return {'error': f'The child risk AI service returned HTTP {status_code}.'}
    except requests.RequestException as error:
        logger.warning('Child risk AI request failed (%s)', type(error).__name__)
        return {'error': 'The child risk AI service is unavailable.'}
    except ValueError:
        logger.warning('Child risk AI service returned invalid JSON')
        return {'error': 'The child risk AI service returned an invalid response.'}

    if not isinstance(result, dict):
        return {'error': 'The child risk AI service returned an invalid response.'}
    if (
        result.get('risk_level') not in CLASS_LEVELS
        or not isinstance(result.get('probabilities'), dict)
        or not isinstance(result.get('reasons'), list)
        or not isinstance(result.get('model_version'), str)
    ):
        return {'error': 'The child risk AI service returned an invalid response.'}
    try:
        risk_score = float(result['risk_score'])
        confidence = float(result['confidence'])
        probabilities = {
            level: float(result['probabilities'][level])
            for level in CLASS_LEVELS
        }
    except (KeyError, TypeError, ValueError):
        return {'error': 'The child risk AI service returned an invalid response.'}
    if (
        not 0 <= risk_score <= 1
        or not 0 <= confidence <= 1
        or any(not 0 <= probability <= 1 for probability in probabilities.values())
        or any(not isinstance(reason, str) for reason in result['reasons'])
    ):
        return {'error': 'The child risk AI service returned an invalid response.'}

    result['risk_score'] = risk_score
    result['confidence'] = confidence
    result['probabilities'] = probabilities
    return result


def build_child_risk_assessment(child: Child, today=None):
    today = today or timezone.localdate()
    input_data = build_child_risk_inputs(child, today=today)
    prediction = request_child_risk_prediction(input_data['features'])
    if prediction.get('error'):
        return {
            'can_score': False,
            'score': None,
            'risk_level': None,
            'risk_label': 'AI prediction unavailable',
            'method': 'Random Forest AI service',
            'assessment_note': prediction['error'],
            'input_coverage': (
                f"{input_data['available_count']} of {input_data['total_count']} "
                'model inputs are available.'
            ),
            'inputs': input_data['inputs'],
            'missing_inputs': input_data['missing_inputs'],
            'source_notes': input_data['source_notes'],
            'error': prediction['error'],
        }

    risk_level, risk_label = CLASS_LEVELS[prediction['risk_level']]
    score = round(prediction['risk_score'] * 100)
    class_scores = [
        {
            'label': label,
            'percent': round(probability * 100, 1),
            'predicted': label == prediction['risk_level'],
        }
        for label, probability in prediction['probabilities'].items()
    ]
    missing_features = [
        item['name'] for item in input_data['inputs'] if not item['available']
    ]
    assessment_note = (
        'Experimental Random Forest suggestion. This model was trained on '
        'synthetic records, not staff-reviewed child outcomes. Class scores are '
        'not calibrated probabilities of harm. Verify the source records and '
        'make all care decisions through staff review.'
    )
    evidence_snapshot = {
        'method': prediction['model_version'],
        'algorithm': 'RandomForestClassifier',
        'training_data': 'synthetic demonstration records',
        'assessed_on': today.isoformat(),
        'features': input_data['features'],
        'inputs': input_data['inputs'],
        'input_coverage': (
            f"{input_data['available_count']} of {input_data['total_count']} "
            'model inputs were available; the remaining inputs were median-imputed.'
        ),
        'source_notes': input_data['source_notes'],
        'missing_features': missing_features,
        'risk_level': risk_level,
        'risk_score': score,
        'confidence': prediction['confidence'],
        'class_scores': prediction['probabilities'],
        'reasons': prediction['reasons'],
    }
    return {
        'can_score': True,
        'score': score,
        'risk_level': risk_level,
        'risk_label': risk_label,
        'method': 'Random Forest AI suggestion (synthetic training data; experimental)',
        'assessment_note': assessment_note,
        'input_coverage': (
            f"{input_data['available_count']} of {input_data['total_count']} "
            'model inputs are available; the remaining inputs were median-imputed.'
        ),
        'inputs': input_data['inputs'],
        'missing_inputs': input_data['missing_inputs'],
        'source_notes': input_data['source_notes'],
        'class_scores': class_scores,
        'confidence_percent': round(prediction['confidence'] * 100, 1),
        'reasons': prediction['reasons'],
        'evidence_snapshot': evidence_snapshot,
        'model_version': prediction['model_version'],
    }
