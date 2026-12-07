from html import escape
from io import BytesIO
from datetime import datetime

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.conf import settings
from django.core.paginator import Paginator
from django.db import transaction
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_POST
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

from accounts.dashboard import record_audit_log
from accounts.views.auth_views import is_admin_user
from accounts.views.dashboard_views import dashboard_context
from accounts.views.sponsor_views import is_sponsor_user
from payments.services import has_verified_sponsorship_payment
from sponsorships.models import Sponsorship
from sponsorships.notifications import notify_users

from .models import MonthlyReport
from .services.monthly_reports import (
    collect_monthly_data,
    generate_monthly_summary_with_source,
)


@login_required(login_url='admin_login')
def monthly_sponsor_reports_admin(request):
    if not is_admin_user(request.user):
        messages.error(request, 'Only admin accounts can manage monthly sponsor reports.')
        return redirect('index')

    status_filter = request.GET.get('status', MonthlyReport.STATUS_DRAFT)
    if status_filter not in {'all', MonthlyReport.STATUS_DRAFT, MonthlyReport.STATUS_APPROVED}:
        status_filter = MonthlyReport.STATUS_DRAFT
    demo_filter = request.GET.get('demo', 'all')
    if demo_filter not in {'all', 'demo', 'non_demo'}:
        demo_filter = 'all'
    month_filter = request.GET.get('month', '').strip()

    reports = MonthlyReport.objects.select_related(
        'child', 'sponsor', 'approved_by'
    ).order_by('-month', 'child__full_name')
    if status_filter != 'all':
        reports = reports.filter(status=status_filter)
    if demo_filter == 'demo':
        reports = reports.filter(is_demo=True)
    elif demo_filter == 'non_demo':
        reports = reports.filter(is_demo=False)
    if month_filter:
        try:
            month = datetime.strptime(month_filter, '%Y-%m').date().replace(day=1)
        except ValueError:
            month_filter = ''
        else:
            reports = reports.filter(month=month)

    page_obj = Paginator(reports, 25).get_page(request.GET.get('page'))
    active_sponsorships = list(Sponsorship.objects.filter(
        status='active',
        sponsor__isnull=False,
        child__isnull=False,
    ).select_related('child', 'sponsor').order_by('child__full_name'))
    for sponsorship in active_sponsorships:
        sponsorship.is_demo_child = sponsorship.child.child_id.startswith('DEMO-CH-')
    context = dashboard_context(
        request,
        active_section='ai',
        load_management_section=False,
    )
    context.update({
        'page_title': 'AI Monthly Sponsor Reports',
        'monthly_reports': page_obj.object_list,
        'page_obj': page_obj,
        'active_sponsorships': active_sponsorships,
        'generation_month': month_filter or timezone.localdate().strftime('%Y-%m'),
        'draft_count': MonthlyReport.objects.filter(status=MonthlyReport.STATUS_DRAFT).count(),
        'approved_count': MonthlyReport.objects.filter(status=MonthlyReport.STATUS_APPROVED).count(),
        'status_filter': status_filter,
        'demo_filter': demo_filter,
        'month_filter': month_filter,
        'gemini_reports_enabled': bool(
            getattr(settings, 'MONTHLY_SPONSOR_REPORTS_GEMINI_ENABLED', False)
            and getattr(settings, 'GEMINI_API_KEY', '').strip()
        ),
    })
    record_audit_log(
        request,
        'VIEW',
        'AI Monthly Sponsor Reports',
        details='Viewed monthly sponsor report review page',
    )
    return render(request, 'sponsor_reports/admin_reports.html', context)


@login_required(login_url='admin_login')
@require_POST
def generate_monthly_sponsor_report_admin(request):
    if not is_admin_user(request.user):
        messages.error(request, 'Only admin accounts can generate monthly sponsor reports.')
        return redirect('index')

    try:
        parsed_month = datetime.strptime(request.POST.get('month', ''), '%Y-%m').date()
        month = parsed_month.replace(day=1)
        sponsorship_id = int(request.POST.get('sponsorship_id', ''))
    except (TypeError, ValueError):
        messages.error(request, 'Choose a child and enter a valid report month.')
        return redirect('sponsor_reports:manage_monthly_sponsor_reports')

    sponsorship = get_object_or_404(
        Sponsorship.objects.select_related('child', 'sponsor'),
        pk=sponsorship_id,
        status='active',
        sponsor__isnull=False,
        child__isnull=False,
    )
    is_demo = sponsorship.child.child_id.startswith('DEMO-CH-')

    existing_report = MonthlyReport.objects.filter(
        child=sponsorship.child,
        sponsor=sponsorship.sponsor,
        month=month,
    ).first()
    if existing_report and existing_report.status == MonthlyReport.STATUS_APPROVED:
        messages.info(request, 'This report is already approved and was left unchanged.')
        return redirect(
            f"{reverse('sponsor_reports:manage_monthly_sponsor_reports')}?status=approved&month={month:%Y-%m}"
        )

    safe_data = collect_monthly_data(sponsorship.child, month)
    summary, summary_source = generate_monthly_summary_with_source(safe_data)
    became_approved = False
    with transaction.atomic():
        report, created = MonthlyReport.objects.get_or_create(
            child=sponsorship.child,
            sponsor=sponsorship.sponsor,
            month=month,
            defaults={
                'summary_text': summary,
                'summary_source': summary_source,
                'status': MonthlyReport.STATUS_DRAFT,
                'is_demo': is_demo,
            },
        )
        if not created and report.status == MonthlyReport.STATUS_APPROVED:
            became_approved = True
        elif not created:
            report.summary_text = summary
            report.summary_source = summary_source
            report.is_demo = is_demo
            report.save(update_fields=('summary_text', 'summary_source', 'is_demo', 'updated_at'))

    if became_approved:
        messages.info(request, 'This report was approved while it was being generated and was left unchanged.')
        return redirect(
            f"{reverse('sponsor_reports:manage_monthly_sponsor_reports')}?status=approved&month={month:%Y-%m}"
        )

    record_audit_log(
        request,
        'CREATE' if created else 'UPDATE',
        'AI Monthly Sponsor Reports',
        record_id=str(report.pk),
        details=f"Generated {month:%B %Y} draft for {sponsorship.child.child_id}.",
    )
    action_message = 'created' if created else 'refreshed'
    source_message = 'Gemini wrote the narrative.' if summary_source == MonthlyReport.SOURCE_GEMINI else 'A standard summary was used because Gemini was unavailable or there was too little data.'
    messages.success(
        request,
        f'{month:%B %Y} draft {action_message}. {source_message} Review it below before approval.',
    )
    demo_filter = 'demo' if is_demo else 'non_demo'
    return redirect(
        f"{reverse('sponsor_reports:manage_monthly_sponsor_reports')}"
        f"?status=draft&month={month:%Y-%m}&demo={demo_filter}"
    )


@login_required(login_url='admin_login')
@require_POST
def generate_monthly_sponsor_report_item(request):
    if not is_admin_user(request.user):
        return JsonResponse({'error': 'Only admin accounts can generate monthly reports.'}, status=403)

    try:
        month_value = datetime.strptime(request.POST.get('month', ''), '%Y-%m').date()
        month = month_value.replace(day=1)
        sponsorship_id = int(request.POST.get('sponsorship_id', ''))
    except (TypeError, ValueError):
        return JsonResponse({'error': 'Choose a valid report month and child.'}, status=400)

    sponsorship = Sponsorship.objects.select_related('child', 'sponsor').filter(
        pk=sponsorship_id,
        status='active',
        sponsor__isnull=False,
        child__isnull=False,
    ).first()
    if not sponsorship:
        return JsonResponse({'error': 'This active sponsorship could not be found.'}, status=404)

    is_demo = sponsorship.child.child_id.startswith('DEMO-CH-')
    existing_report = MonthlyReport.objects.filter(
        child=sponsorship.child,
        sponsor=sponsorship.sponsor,
        month=month,
    ).first()
    if existing_report and existing_report.status == MonthlyReport.STATUS_APPROVED:
        return JsonResponse({'status': 'already_approved'})

    safe_data = collect_monthly_data(sponsorship.child, month)
    summary, summary_source = generate_monthly_summary_with_source(safe_data)
    with transaction.atomic():
        report, created = MonthlyReport.objects.get_or_create(
            child=sponsorship.child,
            sponsor=sponsorship.sponsor,
            month=month,
            defaults={
                'summary_text': summary,
                'summary_source': summary_source,
                'status': MonthlyReport.STATUS_DRAFT,
                'is_demo': is_demo,
            },
        )
        if report.status == MonthlyReport.STATUS_APPROVED:
            return JsonResponse({'status': 'already_approved'})
        if not created:
            report.summary_text = summary
            report.summary_source = summary_source
            report.is_demo = is_demo
            report.save(update_fields=('summary_text', 'summary_source', 'is_demo', 'updated_at'))

    record_audit_log(
        request,
        'CREATE' if created else 'UPDATE',
        'AI Monthly Sponsor Reports',
        record_id=str(report.pk),
        details=f"Generated {month:%B %Y} draft for {sponsorship.child.child_id}.",
    )
    return JsonResponse({
        'status': 'created' if created else 'refreshed',
        'source': summary_source,
    })


@login_required(login_url='admin_login')
@require_POST
def regenerate_monthly_sponsor_report_admin(request, pk):
    if not is_admin_user(request.user):
        messages.error(request, 'Only admin accounts can regenerate monthly sponsor reports.')
        return redirect('index')

    report = get_object_or_404(
        MonthlyReport.objects.select_related('child', 'sponsor'),
        pk=pk,
        status=MonthlyReport.STATUS_APPROVED,
    )
    sponsorship = get_object_or_404(
        Sponsorship.objects.select_related('child', 'sponsor'),
        sponsor=report.sponsor,
        child=report.child,
        status='active',
    )
    safe_data = collect_monthly_data(sponsorship.child, report.month)
    summary, summary_source = generate_monthly_summary_with_source(safe_data)

    with transaction.atomic():
        report.status = MonthlyReport.STATUS_DRAFT
        report.approved_by = None
        report.summary_text = summary
        report.summary_source = summary_source
        report.save(update_fields=(
            'status', 'approved_by', 'summary_text', 'summary_source', 'updated_at',
        ))

    record_audit_log(
        request,
        'UPDATE',
        'AI Monthly Sponsor Reports',
        record_id=str(report.pk),
        details=f'Regenerated {report.month:%B %Y} report as a draft for review.',
    )
    if summary_source == MonthlyReport.SOURCE_GEMINI:
        messages.success(request, 'Gemini rewrote the report. Review the new draft and approve it to publish it again.')
    else:
        messages.warning(request, 'A standard summary was generated. Gemini was unavailable or the month did not have enough data for an AI narrative.')
    return redirect(
        f"{reverse('sponsor_reports:manage_monthly_sponsor_reports')}?status=draft&month={report.month:%Y-%m}"
    )


@login_required(login_url='admin_login')
@require_POST
def approve_monthly_sponsor_report(request, pk):
    if not is_admin_user(request.user):
        messages.error(request, 'Only admin accounts can approve monthly sponsor reports.')
        return redirect('index')

    report = get_object_or_404(
        MonthlyReport,
        pk=pk,
        status=MonthlyReport.STATUS_DRAFT,
    )
    with transaction.atomic():
        report.status = MonthlyReport.STATUS_APPROVED
        report.approved_by = request.user
        report.updated_at = timezone.now()
        report.save(update_fields=('status', 'approved_by', 'updated_at'))

    record_audit_log(
        request,
        'APPROVE',
        'AI Monthly Sponsor Reports',
        record_id=str(report.pk),
        details=f'Approved {report.month:%B %Y} report for {report.child.child_id}.',
    )
    active_sponsorship = Sponsorship.objects.filter(
        sponsor=report.sponsor,
        child=report.child,
        status='active',
    ).first()
    if active_sponsorship and has_verified_sponsorship_payment(active_sponsorship):
        notify_users(
            [report.sponsor],
            'New child report available',
            f'Your {report.month:%B %Y} child report is ready to view and download.',
            url=reverse('sponsor_child_reports'),
        )
    messages.success(
        request,
        f'{report.month:%B %Y} report approved. It is now available to its sponsor.',
    )
    next_url = request.POST.get('next', '')
    if not url_has_allowed_host_and_scheme(
        next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        next_url = reverse('sponsor_reports:manage_monthly_sponsor_reports')
    return redirect(next_url)


def _report_pdf(report):
    output = BytesIO()
    document = SimpleDocTemplate(
        output,
        pagesize=A4,
        rightMargin=22 * mm,
        leftMargin=22 * mm,
        topMargin=20 * mm,
        bottomMargin=20 * mm,
        title=f'AI Monthly Sponsor Report - {report.month:%B %Y}',
    )
    styles = getSampleStyleSheet()
    styles['Title'].textColor = colors.HexColor('#0b6b52')
    body = styles['BodyText']
    body.fontSize = 11.5
    body.leading = 19

    story = [
        Paragraph('AI Monthly Sponsor Report', styles['Title']),
        Paragraph(escape(report.month.strftime('%B %Y')), styles['Heading2']),
        Paragraph(
            'Narrative written with Gemini from monthly aggregate records.'
            if report.summary_source == MonthlyReport.SOURCE_GEMINI
            else 'Standard summary from available monthly aggregate records.',
            styles['Italic'],
        ),
    ]
    if report.is_demo:
        story.extend([
            Paragraph('<b>Demo data</b>', styles['Heading3']),
            Spacer(1, 4 * mm),
        ])
    story.append(Spacer(1, 5 * mm))
    section_titles = {
        'monthly overview',
        'learning',
        'attendance and activities',
        'meal records',
    }
    for paragraph in report.summary_text.splitlines():
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        heading = paragraph.strip('*# ').casefold()
        if heading in section_titles or heading.startswith('monthly progress overview'):
            story.append(Paragraph(escape(paragraph.strip('*# ')), styles['Heading3']))
        else:
            story.append(Paragraph(escape(paragraph), body))
            story.append(Spacer(1, 3 * mm))
    document.build(story)
    return output.getvalue()


@login_required(login_url='sponsor_login')
@require_GET
def download_monthly_report_pdf(request, pk):
    if not is_sponsor_user(request.user):
        return redirect('index')

    report = get_object_or_404(
        MonthlyReport.objects.select_related('child'),
        pk=pk,
        sponsor=request.user,
        status=MonthlyReport.STATUS_APPROVED,
    )
    sponsorship = get_object_or_404(
        Sponsorship,
        sponsor=request.user,
        child=report.child,
        status='active',
    )
    if not has_verified_sponsorship_payment(sponsorship):
        raise Http404

    record_audit_log(
        request,
        'DOWNLOAD',
        'AI Monthly Sponsor Reports',
        record_id=str(report.pk),
        details=f'Downloaded approved report for {report.month:%B %Y}',
    )
    response = HttpResponse(_report_pdf(report), content_type='application/pdf')
    response['Content-Disposition'] = (
        f'attachment; filename="monthly-sponsor-report-{report.month:%Y-%m}.pdf"'
    )
    response['X-Content-Type-Options'] = 'nosniff'
    return response
