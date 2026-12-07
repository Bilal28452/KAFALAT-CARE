import logging
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Max, Q
from django.views.decorators.http import require_POST
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse

from accounts.views import is_admin_user, resolve_redirect
from accounts.dashboard import record_audit_log
from ..models import Child, HealthRecord
from ..forms import HealthRecordForm
from ..health_analysis import (
    HealthAnalysisUnavailable,
    analyze_and_notify_if_serious,
    analyze_child_health,
    can_access_child_health,
    health_children_for_user,
    health_portal_context,
    health_portal_home_url,
    notify_on_serious_health_result,
)

logger = logging.getLogger(__name__)


@login_required(login_url='admin_login')
def health_pattern_child_list(request):
    children, viewer_role = health_children_for_user(request.user)
    if not viewer_role:
        messages.error(request, 'Access denied.')
        return redirect(health_portal_home_url(request.user))

    search_query = request.GET.get('search', '').strip()
    children = children.annotate(
        health_record_count=Count('health_records'),
        latest_health_record=Max('health_records__last_checkup'),
    ).order_by('full_name', 'child_id')
    if search_query:
        children = children.filter(
            Q(full_name__icontains=search_query)
            | Q(child_id__icontains=search_query)
        )

    page_obj = Paginator(children, 24).get_page(request.GET.get('page'))
    filter_params = request.GET.copy()
    filter_params.pop('page', None)
    record_audit_log(
        request,
        'VIEW',
        'Health Pattern Analysis',
        details='Opened child selector for health pattern analysis',
    )
    context = {
        'page_obj': page_obj,
        'search_query': search_query,
        'filter_query': filter_params.urlencode(),
        'viewer_role': viewer_role,
    }
    context.update(health_portal_context(request, viewer_role))
    return render(request, 'children/health_pattern_child_list.html', context)


@login_required(login_url='admin_login')
def health_record_create(request):
    if not is_admin_user(request.user):
        messages.error(request, 'Access denied.')
        return redirect('index')
    
    next_url = request.POST.get('next') or request.GET.get('next', '')
    if request.method == 'POST':
        form = HealthRecordForm(request.POST)
        if form.is_valid():
            health_record = form.save()
            analyze_and_notify_if_serious(health_record.child, record=health_record)
            record_audit_log(
                request, 'CREATE', 'Health Records',
                record_id=str(health_record.pk),
                details=f'Created health record for: {health_record.child.full_name}'
            )
            messages.success(request, f'Health record for {health_record.child.full_name} created successfully.')
            return redirect(resolve_redirect(request, reverse('health_record_detail', kwargs={'pk': health_record.pk})))
        else:
            messages.error(request, 'Please correct the errors below.')
    else:
        form = HealthRecordForm(initial={'child': request.GET.get('child')})
    
    context = {'form': form, 'action': 'Create', 'next': next_url}
    return render(request, 'children/health_record_form.html', context)


@login_required(login_url='admin_login')
def health_record_detail(request, pk):
    if not is_admin_user(request.user):
        messages.error(request, 'Access denied.')
        return redirect('index')
    
    health_record = get_object_or_404(HealthRecord.objects.select_related('child'), pk=pk)
    
    record_audit_log(
        request, 'VIEW', 'Health Records',
        record_id=str(health_record.pk),
        details=f'Viewed health record for: {health_record.child.full_name}'
    )
    
    context = {'health_record': health_record}
    return render(request, 'children/health_record_detail.html', context)


@login_required(login_url='admin_login')
def health_record_update(request, pk):
    if not is_admin_user(request.user):
        messages.error(request, 'Access denied.')
        return redirect('index')
    
    health_record = get_object_or_404(HealthRecord, pk=pk)
    next_url = request.POST.get('next') or request.GET.get('next', '')
    
    if request.method == 'POST':
        form = HealthRecordForm(request.POST, instance=health_record)
        if form.is_valid():
            health_record = form.save()
            analyze_and_notify_if_serious(health_record.child, record=health_record)
            record_audit_log(
                request, 'UPDATE', 'Health Records',
                record_id=str(health_record.pk),
                details=f'Updated health record for: {health_record.child.full_name}'
            )
            messages.success(request, f'Health record for {health_record.child.full_name} updated successfully.')
            return redirect(resolve_redirect(request, reverse('health_record_detail', kwargs={'pk': health_record.pk})))
        else:
            messages.error(request, 'Please correct the errors below.')
    else:
        form = HealthRecordForm(instance=health_record)
    
    context = {'form': form, 'action': 'Update', 'health_record': health_record, 'next': next_url}
    return render(request, 'children/health_record_form.html', context)


@login_required(login_url='admin_login')
def health_record_delete(request, pk):
    if not is_admin_user(request.user):
        messages.error(request, 'Access denied.')
        return redirect('index')
    
    health_record = get_object_or_404(HealthRecord, pk=pk)
    
    if request.method == 'POST':
        child_name = health_record.child.full_name
        record_id = str(health_record.pk)
        health_record.delete()
        record_audit_log(
            request, 'DELETE', 'Health Records',
            record_id=record_id,
            details=f'Deleted health record for: {child_name}'
        )
        messages.success(request, f'Health record for {child_name} deleted successfully.')
        return redirect(resolve_redirect(request, reverse('dashboard') + '?section=health'))
    
    context = {'health_record': health_record}
    return render(request, 'children/health_record_confirm_delete.html', context)


@login_required(login_url='admin_login')
@require_POST
def analyze_child_health_patterns(request, pk):
    child = get_object_or_404(Child, pk=pk)
    allowed, _viewer_role = can_access_child_health(request.user, child)
    if not allowed:
        messages.error(request, 'This analysis is only available to the administrator and assigned doctor or caretaker.')
        return redirect(health_portal_home_url(request.user))

    try:
        result, skipped_weights = analyze_child_health(child)
    except HealthAnalysisUnavailable as exc:
        logger.warning('Health pattern analysis was unavailable for child %s: %s', child.pk, exc)
        messages.error(request, str(exc))
        return redirect('child_health_timeline', pk=child.pk)
    except Exception:
        logger.exception('AI health-pattern analysis failed for child %s', child.pk)
        messages.error(request, 'The AI service could not analyze these records. Please try again later.')
        return redirect('child_health_timeline', pk=child.pk)

    notify_on_serious_health_result(child, result)

    session_key = f'health_pattern_result_{child.pk}'
    request.session[session_key] = result
    request.session[f'health_pattern_warnings_{child.pk}'] = (
        ['Some weight values were skipped because they were not entered as kilograms.']
        if skipped_weights else []
    )
    record_audit_log(
        request, 'ANALYZE', 'Health Patterns',
        record_id=child.child_id,
        details=f'Analyzed health patterns for: {child.full_name}'
    )
    return redirect('child_health_timeline', pk=child.pk)
