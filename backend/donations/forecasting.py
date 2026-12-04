import csv
from datetime import date
from decimal import Decimal
from math import sqrt
from pathlib import Path

from django.db.models import Sum
from django.db.models.functions import TruncMonth
from django.utils import timezone

from .models import Donation

HISTORY_MONTHS = 24
MIN_HISTORY_MONTHS = 12
MIN_ACTIVE_MONTHS = 6
RECENT_BASELINE_MONTHS = 3
DROP_WARNING_THRESHOLD_PERCENT = -10.0
HOLT_ALPHA = 0.5
HOLT_BETA = 0.2
ZERO = Decimal('0.00')
DEMO_DATA_PATH = Path(__file__).with_name('data') / 'kaggle_donation_demo_monthly.csv'


def _month_start(value):
    return date(value.year, value.month, 1)


def _shift_month(value, offset):
    month_index = value.year * 12 + value.month - 1 + offset
    year, month_index = divmod(month_index, 12)
    return date(year, month_index + 1, 1)


def build_demo_history(today=None):
    current_month = _month_start(today or timezone.localdate())
    with DEMO_DATA_PATH.open(newline='', encoding='utf-8') as demo_file:
        reader = csv.DictReader(demo_file)
        if reader.fieldnames != ['month', 'total_amount']:
            raise ValueError('The donation forecast demo dataset has an invalid schema.')
        source_history = [
            {
                'source_month': date.fromisoformat(f"{row['month']}-01"),
                'amount': Decimal(row['total_amount']),
            }
            for row in reader
        ]

    if len(source_history) < MIN_HISTORY_MONTHS:
        raise ValueError('The donation forecast demo dataset does not contain enough months.')
    if any(
        current['source_month'] != _shift_month(previous['source_month'], 1)
        for previous, current in zip(source_history, source_history[1:])
    ):
        raise ValueError('The donation forecast demo dataset has missing or unordered months.')

    first_month = _shift_month(current_month, -len(source_history))
    history = [
        {
            'month': _shift_month(first_month, index),
            'source_month': item['source_month'],
            'amount': item['amount'],
        }
        for index, item in enumerate(source_history)
    ]

    return history


def get_actual_history(today=None):
    current_month = _month_start(today or timezone.localdate())
    window_start = _shift_month(current_month, -HISTORY_MONTHS)
    grouped_totals = list(
        Donation.objects.filter(
            status='completed',
            donated_at__gte=window_start,
            donated_at__lt=current_month,
        )
        .annotate(month=TruncMonth('donated_at'))
        .values('month')
        .annotate(total=Sum('amount'))
        .order_by('month')
    )
    if not grouped_totals:
        return [], 0, 0

    totals_by_month = {
        _month_start(row['month']): row['total'] or ZERO
        for row in grouped_totals
    }
    first_month = min(totals_by_month)
    last_month = _shift_month(current_month, -1)
    first_month = max(first_month, window_start)
    history = []
    month = first_month
    while month <= last_month:
        history.append({
            'month': month,
            'amount': totals_by_month.get(month, ZERO),
        })
        month = _shift_month(month, 1)

    active_months = sum(1 for item in history if item['amount'] > ZERO)
    return history, len(history), active_months


def calculate_forecast(history, history_months=None, active_months=None):
    history_months = len(history) if history_months is None else history_months
    active_months = (
        sum(1 for item in history if item['amount'] > ZERO)
        if active_months is None else active_months
    )
    result = {
        'can_forecast': False,
        'forecast_amount': None,
        'lower_bound': None,
        'upper_bound': None,
        'confidence': 'Insufficient data',
        'confidence_detail': (
            f'At least {MIN_HISTORY_MONTHS} complete months and donations in '
            f'{MIN_ACTIVE_MONTHS} different months are needed for an actual-data forecast.'
        ),
        'trend': 'unavailable',
        'history_months': history_months,
        'active_months': active_months,
    }
    if (
        history_months < MIN_HISTORY_MONTHS
        or len(history) < MIN_HISTORY_MONTHS
        or active_months < MIN_ACTIVE_MONTHS
    ):
        return result

    values = [float(item['amount']) for item in history]
    count = len(values)
    level = values[0]
    smoothed_trend = values[1] - values[0]
    one_step_errors = []
    for value in values[2:]:
        one_step_errors.append(value - (level + smoothed_trend))
        previous_level = level
        level = HOLT_ALPHA * value + (1 - HOLT_ALPHA) * (level + smoothed_trend)
        smoothed_trend = (
            HOLT_BETA * (level - previous_level)
            + (1 - HOLT_BETA) * smoothed_trend
        )

    prediction = max(0.0, level + smoothed_trend)
    residual_error = sqrt(sum(error ** 2 for error in one_step_errors) / len(one_step_errors))
    interval = max(residual_error * 1.28, prediction * 0.05)
    recent_average = sum(values[-RECENT_BASELINE_MONTHS:]) / RECENT_BASELINE_MONTHS
    change_from_recent = (
        (prediction / recent_average - 1) * 100
        if recent_average > 0 else 0.0
    )
    relative_error = residual_error / max(sum(values) / count, 1)
    if history_months >= HISTORY_MONTHS and active_months >= 18 and relative_error <= 0.25:
        confidence = 'Higher'
    elif history_months >= 18 and active_months >= 12 and relative_error <= 0.50:
        confidence = 'Moderate'
    else:
        confidence = 'Low'

    if abs(smoothed_trend) <= max((sum(values) / count) * 0.005, 1):
        trend_direction = 'stable'
    else:
        trend_direction = 'increasing' if smoothed_trend > 0 else 'decreasing'

    result.update({
        'can_forecast': True,
        'forecast_amount': Decimal(str(round(prediction, 2))),
        'lower_bound': Decimal(str(round(max(0.0, prediction - interval), 2))),
        'upper_bound': Decimal(str(round(prediction + interval, 2))),
        'confidence': confidence,
        'confidence_detail': (
            'An indicative label based on history coverage and one-step model errors; '
            'it is not a probability or a guarantee.'
        ),
        'trend': trend_direction,
        'recent_average': Decimal(str(round(recent_average, 2))),
        'change_from_recent_percent': round(change_from_recent, 1),
        'drop_warning': change_from_recent <= DROP_WARNING_THRESHOLD_PERCENT,
        'drop_warning_threshold_percent': abs(DROP_WARNING_THRESHOLD_PERCENT),
    })
    return result


def make_forecast(source='demo', today=None):
    today = today or timezone.localdate()
    current_month = _month_start(today)

    if source == 'demo':
        history = build_demo_history(today)
        history_months = len(history)
        active_months = sum(1 for item in history if item['amount'] > ZERO)
    else:
        history, history_months, active_months = get_actual_history(today)

    forecast = calculate_forecast(history, history_months, active_months)
    forecast.update({
        'source': source,
        'is_demo': source == 'demo',
        'history': history,
        'current_month': current_month,
        'forecast_month': _shift_month(current_month, 1),
    })
    return forecast
