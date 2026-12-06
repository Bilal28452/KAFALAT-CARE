from functools import lru_cache

from flask import current_app


PRIORITY_LEVELS = {'routine', 'standard', 'high', 'urgent'}


class ValidationError(ValueError):
    pass


class MatchingModelUnavailable(RuntimeError):
    pass


def preload_sponsor_matching_model(model_name=None):
    if model_name is None:
        model_name = current_app.config.get(
            'SPONSOR_MATCH_MODEL_NAME',
            'sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2',
        )
    return _load_model(model_name)


def _clean_text(value, field_name, max_length, required=False):
    if value is None:
        value = ''
    if not isinstance(value, str):
        raise ValidationError(f'{field_name} must be text')
    value = value.strip()
    if required and not value:
        raise ValidationError(f'{field_name} is required')
    if len(value) > max_length:
        raise ValidationError(f'{field_name} must be at most {max_length} characters')
    return value


def _validate_match_request(payload):
    if not isinstance(payload, dict):
        raise ValidationError('Request body must be a JSON object')

    sponsor = payload.get('sponsor')
    candidates = payload.get('children')
    if not isinstance(sponsor, dict):
        raise ValidationError("'sponsor' must be an object")
    if not isinstance(candidates, list) or not candidates:
        raise ValidationError("'children' must be a non-empty list")

    budget = sponsor.get('monthly_budget')
    if isinstance(budget, bool):
        raise ValidationError("'sponsor.monthly_budget' must be a positive number")
    try:
        budget = float(budget)
    except (TypeError, ValueError):
        raise ValidationError("'sponsor.monthly_budget' must be a positive number")
    if budget <= 0:
        raise ValidationError("'sponsor.monthly_budget' must be a positive number")

    interests = sponsor.get('support_interests', [])
    if not isinstance(interests, list) or any(not isinstance(item, str) for item in interests):
        raise ValidationError("'sponsor.support_interests' must be a list of text values")
    if len(interests) > 10:
        raise ValidationError("'sponsor.support_interests' can contain at most 10 values")
    sponsor_notes = _clean_text(sponsor.get('support_notes', ''), 'sponsor.support_notes', 500)

    parsed_children = []
    seen_ids = set()
    for index, child in enumerate(candidates):
        if not isinstance(child, dict):
            raise ValidationError(f'children[{index}] must be an object')
        child_id = child.get('child_id')
        if isinstance(child_id, bool) or not isinstance(child_id, int) or child_id <= 0:
            raise ValidationError(f'children[{index}].child_id must be a positive integer')
        if child_id in seen_ids:
            raise ValidationError(f'children[{index}].child_id is duplicated')
        seen_ids.add(child_id)

        priority = child.get('priority_level', 'standard')
        if not isinstance(priority, str) or priority not in PRIORITY_LEVELS:
            raise ValidationError(f'children[{index}].priority_level is invalid')
        needs = child.get('support_needs', [])
        if not isinstance(needs, list) or any(not isinstance(item, str) for item in needs):
            raise ValidationError(f'children[{index}].support_needs must be a list of text values')
        summary = _clean_text(
            child.get('needs_summary', ''),
            f'children[{index}].needs_summary',
            2000,
            required=True,
        )
        monthly_need = child.get('monthly_support_need')
        if monthly_need is not None:
            if isinstance(monthly_need, bool):
                raise ValidationError(f'children[{index}].monthly_support_need must be numeric or null')
            try:
                monthly_need = float(monthly_need)
            except (TypeError, ValueError):
                raise ValidationError(f'children[{index}].monthly_support_need must be numeric or null')
            if monthly_need < 0:
                raise ValidationError(f'children[{index}].monthly_support_need cannot be negative')

        parsed_children.append({
            'child_id': child_id,
            'priority_level': priority,
            'support_needs': [item.strip()[:100] for item in needs if item.strip()],
            'needs_summary': summary,
            'monthly_support_need': monthly_need,
        })

    try:
        limit = int(payload.get('limit', 5))
    except (TypeError, ValueError):
        raise ValidationError("'limit' must be an integer")
    if not 1 <= limit <= 20:
        raise ValidationError("'limit' must be between 1 and 20")

    return {
        'monthly_budget': budget,
        'support_interests': [item.strip()[:100] for item in interests if item.strip()],
        'support_notes': sponsor_notes,
        'children': parsed_children,
        'limit': limit,
    }


@lru_cache(maxsize=1)
def _load_model(model_name):
    try:
        from sentence_transformers import SentenceTransformer
    except ImportError as exc:
        raise MatchingModelUnavailable(
            'Sponsor matching model is not installed. Install ai_service requirements.'
        ) from exc

    try:
        return SentenceTransformer(model_name, device='cpu')
    except Exception as exc:
        raise MatchingModelUnavailable(
            'Sponsor matching model could not be loaded. Check model access and network connectivity.'
        ) from exc


def rank_sponsor_children(payload):
    data = _validate_match_request(payload)
    model_name = current_app.config.get(
        'SPONSOR_MATCH_MODEL_NAME',
        'sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2',
    )
    model = preload_sponsor_matching_model(model_name)

    interests = ', '.join(data['support_interests']) or 'no specific category; open to priority needs'
    sponsor_text = (
        f"Sponsor monthly budget is up to PKR {data['monthly_budget']:.2f}. "
        f"Support interests: {interests}. "
        f"Sponsor preferences: {data['support_notes'] or 'No additional preference stated.'} "
        'Find children whose staff-reviewed support needs are semantically relevant. '
        'When the sponsor has no specific interest, give more relevance to urgent and high priority needs.'
    )

    child_texts = []
    for child in data['children']:
        categories = ', '.join(child['support_needs']) or 'not categorized'
        monthly_need = (
            f"Estimated monthly support is PKR {child['monthly_support_need']:.2f}. "
            if child['monthly_support_need'] is not None else ''
        )
        child_texts.append(
            f"Staff-reviewed priority: {child['priority_level']}. "
            f"Support categories: {categories}. "
            f"Current support needs: {child['needs_summary']}. "
            f"{monthly_need}"
        )

    try:
        embeddings = model.encode(
            [sponsor_text, *child_texts],
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
    except Exception as exc:
        raise MatchingModelUnavailable('Sponsor matching model inference failed.') from exc

    ranked = []
    for index, child in enumerate(data['children'], start=1):
        similarity = float(embeddings[0] @ embeddings[index])
        ranked.append({
            'child_id': child['child_id'],
            'semantic_similarity': round(similarity, 6),
            'priority_level': child['priority_level'],
            'support_needs': child['support_needs'],
            'needs_summary': child['needs_summary'],
            'monthly_support_need': child['monthly_support_need'],
        })
    ranked.sort(key=lambda item: item['semantic_similarity'], reverse=True)

    for rank, recommendation in enumerate(ranked[:data['limit']], start=1):
        recommendation['rank'] = rank

    return {
        'model': model_name,
        'ranking_method': 'pretrained_multilingual_semantic_similarity',
        'score_note': 'Semantic similarity is a relevance signal, not a probability of sponsorship success.',
        'recommendations': ranked[:data['limit']],
    }
