from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import Http404, HttpResponseBadRequest
from django.shortcuts import redirect, render
from django.utils import timezone

from accounts import dashboard as accounts_dashboard
from accounts.views.auth_views import is_admin_user
from accounts.views.dashboard_views import dashboard_context

from .catalog import REPORTS_BY_SLUG
from .exports import EXPORTERS
from .filters import ReportFilterForm
from .services import build_report


def _require_admin(request):
    if is_admin_user(request.user):
        return None
    messages.error(request, 'Only admin accounts can access reports.')
    return redirect('index')


def _get_report(report_slug):
    report = REPORTS_BY_SLUG.get(report_slug)
    if report is None:
        raise Http404('Report not found.')
    return report


def _page_context(request, definition, form, report_data=None, page_obj=None):
    context = dashboard_context(request)
    query = request.GET.copy()
    query.pop('page', None)
    context.update({
        'definition': definition,
        'filter_form': form,
        'report_data': report_data,
        'page_obj': page_obj,
        'generated_at': timezone.localtime(),
        'table_rows': [
            {'cells': [row.get(column.key) for column in report_data.columns]}
            for row in page_obj.object_list
        ] if report_data and page_obj else [],
        'filter_query': query.urlencode(),
        'export_formats': ('pdf', 'csv', 'xlsx'),
        'page_title': definition.title,
        'active_section': 'reports',
    })
    return context


@login_required(login_url='admin_login')
def report_detail(request, report_slug):
    denied = _require_admin(request)
    if denied:
        return denied
    definition = _get_report(report_slug)
    form = ReportFilterForm(request.GET or None, report_slug=report_slug)
    report_data = None
    page_obj = None
    if not request.GET:
        report_data = build_report(definition, form.default_filters())
    elif form.is_valid():
        report_data = build_report(definition, form.cleaned_data)
    if report_data:
        page_obj = Paginator(report_data.rows, 25).get_page(request.GET.get('page'))
    accounts_dashboard.record_audit_log(
        request,
        action='VIEW',
        module='Reports',
        record_id=report_slug,
        details=f'Viewed {definition.title}',
    )
    response = render(request, 'reports/report_detail.html', _page_context(request, definition, form, report_data, page_obj))
    response['Cache-Control'] = 'private, no-store, max-age=0'
    return response


@login_required(login_url='admin_login')
def report_download(request, report_slug, export_format):
    denied = _require_admin(request)
    if denied:
        return denied
    definition = _get_report(report_slug)
    exporter = EXPORTERS.get(export_format.lower())
    if exporter is None:
        raise Http404('Export format not supported.')
    form = ReportFilterForm(request.GET or None, report_slug=report_slug)
    if request.GET and not form.is_valid():
        return HttpResponseBadRequest('Please correct the report filters before downloading.')
    filters = form.cleaned_data if request.GET else form.default_filters()
    report_data = build_report(definition, filters)
    generated_at = timezone.localtime()
    accounts_dashboard.record_audit_log(
        request,
        action='DOWNLOAD',
        module='Reports',
        record_id=report_slug,
        details=f'Downloaded {definition.title} as {export_format.lower()}',
    )
    filename = f'kafalatcare-{report_slug}-{generated_at:%Y%m%d-%H%M%S}.{export_format.lower()}'
    return exporter(report_data, filename, generated_at)
