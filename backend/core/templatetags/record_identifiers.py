from django.core.exceptions import ObjectDoesNotExist
from django import template

register = template.Library()


@register.simple_tag(takes_context=True)
def row_serial(context, counter, page=None):
    page = page or context.get('page_obj')
    if page is not None:
        return page.start_index() + int(counter) - 1
    return counter


@register.filter
def kc_id(record):
    if record is None:
        return ''
    identifier = getattr(record, 'kc_id', '')
    if identifier:
        return identifier
    if not hasattr(record, 'kc_identifier_record'):
        return ''
    try:
        user_identifier = record.kc_identifier_record
    except ObjectDoesNotExist:
        return ''
    return user_identifier.kc_id
