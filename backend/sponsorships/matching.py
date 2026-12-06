import math
from decimal import Decimal

import requests
from django.conf import settings
from django.db.models import Q

from children.models import Child


class SponsorMatchingError(Exception):
    pass


class SponsorMatchingTimeout(SponsorMatchingError):
    pass


def eligible_child_candidates():
    return Child.objects.filter(
        sponsor_status='available',
        has_been_sponsored=False,
    ).exclude(
        sponsorships__status__in=['active', 'paused', 'ended'],
    ).distinct().order_by('pk')


def eligible_children_for_sponsorship(sponsorship, candidates=None):
    budget = Decimal(str(sponsorship.monthly_amount))
    children = candidates
    if children is None:
        children = eligible_child_candidates().exclude(needs_summary='').filter(
            Q(monthly_support_need__isnull=True)
            | Q(monthly_support_need__lte=budget)
        )
    return [
        child for child in children
        if child.needs_summary.strip()
        and (
            child.monthly_support_need is None
            or child.monthly_support_need <= budget
        )
    ]


def request_sponsor_recommendations(sponsorship, children, limit=5):
    if not children:
        raise SponsorMatchingError(
            'No available child has a staff-reviewed needs summary within this sponsor budget. Complete child matching profiles first.'
        )

    payload = {
        'sponsor': {
            'monthly_budget': str(sponsorship.monthly_amount),
            'support_interests': sponsorship.support_interests or [],
            'support_notes': sponsorship.support_notes or '',
        },
        'children': [
            {
                'child_id': child.pk,
                'priority_level': child.priority_level,
                'support_needs': child.support_needs or [],
                'needs_summary': child.needs_summary.strip(),
                'monthly_support_need': (
                    str(child.monthly_support_need)
                    if child.monthly_support_need is not None else None
                ),
            }
            for child in children
        ],
        'limit': limit,
    }
    headers = {}
    if settings.AI_SERVICE_API_KEY:
        headers['X-API-Key'] = settings.AI_SERVICE_API_KEY

    try:
        response = requests.post(
            f"{settings.AI_SERVICE_URL.rstrip('/')}/match",
            json=payload,
            headers=headers,
            timeout=(5, 60),
        )
        response.raise_for_status()
        result = response.json()
    except requests.Timeout as exc:
        raise SponsorMatchingTimeout(
            'The matching model did not respond within 60 seconds. Restart the AI service and try again.'
        ) from exc
    except requests.ConnectionError as exc:
        raise SponsorMatchingError('The AI service is not reachable. Start the AI service and try again.') from exc
    except requests.RequestException as exc:
        detail = ''
        if exc.response is not None:
            try:
                detail = exc.response.json().get('message', '')
            except ValueError:
                detail = ''
        raise SponsorMatchingError(detail or 'The AI service could not generate recommendations.') from exc
    except ValueError as exc:
        raise SponsorMatchingError('The AI service returned an invalid response.') from exc

    if not isinstance(result, dict):
        raise SponsorMatchingError('The AI service returned an invalid response.')

    model_name = result.get('model')
    recommendations = result.get('recommendations')
    children_by_id = {child.pk: child for child in children}
    valid_child_ids = set(children_by_id)
    if not isinstance(model_name, str) or not isinstance(recommendations, list):
        raise SponsorMatchingError('The AI service returned an incomplete matching result.')

    normalized = []
    seen_ids = set()
    for item in recommendations:
        if not isinstance(item, dict):
            continue
        child_id = item.get('child_id')
        similarity = item.get('semantic_similarity')
        if (
            isinstance(child_id, bool)
            or not isinstance(child_id, int)
            or child_id not in valid_child_ids
            or child_id in seen_ids
        ):
            continue
        if isinstance(similarity, bool) or not isinstance(similarity, (int, float)) or not math.isfinite(similarity):
            continue
        child = children_by_id[child_id]
        seen_ids.add(child_id)
        normalized.append({
            'child_id': child.pk,
            'rank': len(normalized) + 1,
            'semantic_similarity': round(float(similarity), 6),
            'priority_level': child.priority_level,
            'support_needs': child.support_needs or [],
            'needs_summary': child.needs_summary.strip(),
            'monthly_support_need': (
                str(child.monthly_support_need)
                if child.monthly_support_need is not None else None
            ),
        })

    if not normalized:
        raise SponsorMatchingError('The AI service did not return any eligible child recommendations.')
    return model_name, normalized
