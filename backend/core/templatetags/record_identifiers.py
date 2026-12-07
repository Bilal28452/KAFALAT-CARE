from django import template

register = template.Library()


@register.simple_tag(takes_context=True)
def row_serial(context, counter, page=None):
    page = page or context.get("page_obj")
    if page is not None:
        return page.start_index() + int(counter) - 1
    return counter
