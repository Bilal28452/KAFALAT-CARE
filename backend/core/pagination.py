from django.core.paginator import Paginator


PAGE_SIZE = 50


def paginate_queryset(request, queryset, page_parameter='page'):
    if hasattr(queryset, 'ordered') and not queryset.ordered:
        queryset = queryset.order_by('-pk')

    page_obj = Paginator(queryset, PAGE_SIZE).get_page(request.GET.get(page_parameter))
    filter_params = request.GET.copy()
    filter_params.pop(page_parameter, None)
    return page_obj, filter_params.urlencode()
