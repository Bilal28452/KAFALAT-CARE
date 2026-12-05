import hashlib
import json

import requests
from django.conf import settings
from django.core.cache import cache
from django.db.models import Sum
from django.utils import timezone

from donations.models import Donation


FORECAST_CACHE_KEY = 'donation_forecast:v2'
FORECAST_CACHE_SECONDS = 60 * 60 * 6


def load_real_donations():
    """Return completed donation totals by day, without donor information."""
    daily_totals = (
        Donation.objects.filter(status='completed')
        .values('donated_at')
        .annotate(amount=Sum('amount'))
        .order_by('donated_at')
    )
    return [
        {'date': row['donated_at'].isoformat(), 'amount': float(row['amount'])}
        for row in daily_totals
    ]


def _chart_data(result):
    history = result.get('history', [])
    forecast = result.get('forecast', [])
    labels = [row['date'] for row in history]
    labels.extend(row['date'] for row in forecast)
    actual = [row['amount'] for row in history] + [None] * len(forecast)

    predicted = [None] * len(history)
    if history and forecast:
        predicted[-1] = history[-1]['amount']
    predicted.extend(row['amount'] for row in forecast)
    return {'labels': labels, 'actual': actual, 'forecast': predicted}


def get_forecast(source='auto'):
    """Fetch the cached forecast from the separately running AI service."""
    if source not in {'auto', 'demo', 'real'}:
        source = 'auto'

    donations = load_real_donations()
    data_signature = hashlib.sha256(
        json.dumps(donations, sort_keys=True, separators=(',', ':')).encode('utf-8')
    ).hexdigest()[:16]
    cache_key = f'{FORECAST_CACHE_KEY}:{source}:{data_signature}'
    cached_result = cache.get(cache_key)
    if cached_result is not None:
        return cached_result

    api_key = getattr(settings, 'AI_SERVICE_API_KEY', '')
    if not api_key:
        return {
            'error': True,
            'message': 'Donation forecasting is unavailable because the AI service key is not configured.',
        }

    base_url = getattr(settings, 'AI_SERVICE_URL', '').rstrip('/')
    if not base_url:
        return {'error': True, 'message': 'The AI service URL is not configured.'}

    try:
        response = requests.post(
            f'{base_url}/donation-forecast',
            headers={'X-API-Key': api_key},
            json={
                'donations': donations,
                'horizon': 30,
                'as_of': timezone.localdate().isoformat(),
                'source': source,
            },
            timeout=(2, 30),
        )
        response.raise_for_status()
        result = response.json()
    except requests.HTTPError as exc:
        status_code = exc.response.status_code if exc.response is not None else 'unknown'
        return {
            'error': True,
            'message': f'The AI service returned an error (HTTP {status_code}). Check its startup log.',
        }
    except requests.ConnectionError:
        return {
            'error': True,
            'message': 'The AI service could not be reached. Start it and try again.',
        }
    except requests.Timeout:
        return {
            'error': True,
            'message': 'The AI service did not respond in time. Check its startup log and try again.',
        }
    except ValueError:
        return {
            'error': True,
            'message': 'The AI service returned an unreadable forecast response.',
        }

    if not isinstance(result, dict) or not isinstance(result.get('history'), list) or not isinstance(result.get('forecast'), list):
        return {
            'error': True,
            'message': 'The AI service returned an incomplete forecast response.',
        }

    result['chart_data'] = _chart_data(result)
    cache.set(cache_key, result, FORECAST_CACHE_SECONDS)
    return result
