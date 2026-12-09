from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from accounts.dashboard import record_audit_log
from core.pagination import paginate_queryset
from accounts.views.auth_views import is_admin_user
from sponsorships.notifications import notify_users

from ..forms import AdminCareIncidentReviewForm
from ..models import CareIncident


@login_required(login_url='admin_login')
def admin_care_incidents(request):
    if not is_admin_user(request.user):
        messages.error(request, 'Only administrators can review all care incidents.')
        return redirect('index')

    incidents = CareIncident.objects.select_related(
        'child',
        'assigned_doctor__user',
        'reported_by__user',
        'reviewed_by__user',
    ).order_by('-created_at', '-pk')
    page_obj, filter_query = paginate_queryset(request, incidents)
    context = {
        'page_title': 'Care Incident Alerts',
        'incidents': page_obj.object_list,
        'page_obj': page_obj,
        'filter_query': filter_query,
        'open_incident_count': incidents.filter(status='open').count(),
        'incident_count': incidents.count(),
        'active_section': 'staff',
    }

    from accounts.views.dashboard_views import dashboard_context

    context.update(dashboard_context(request))
    context['page_title'] = 'Care Incident Alerts'
    context['active_nav_item'] = {'label': 'Care Incident Alerts'}
    context['active_section'] = 'staff'
    return render(request, 'staff_management/admin_care_incidents.html', context)


@login_required(login_url='admin_login')
def admin_care_incident_review(request, pk):
    if not is_admin_user(request.user):
        messages.error(request, 'Only administrators can review care incidents.')
        return redirect('index')

    incident = get_object_or_404(
        CareIncident.objects.select_related(
            'child',
            'assigned_doctor__user',
            'reported_by__user',
        ),
        pk=pk,
    )
    if request.method == 'POST':
        previous_assigned_doctor = incident.assigned_doctor
        form = AdminCareIncidentReviewForm(request.POST, instance=incident)
        if form.is_valid():
            incident = form.save()
            reassigned = previous_assigned_doctor != incident.assigned_doctor
            record_audit_log(
                request,
                action='UPDATE',
                module='Care Incidents',
                record_id=str(incident.pk),
                details=(
                    f'Admin reviewed a care incident for: {incident.child.full_name}'
                    + (
                        f'; reassigned to {incident.assigned_doctor.staff_id if incident.assigned_doctor else "unassigned"}'
                        if reassigned else ''
                    )
                ),
            )
            if reassigned and previous_assigned_doctor and previous_assigned_doctor.user_id:
                notify_users(
                    [previous_assigned_doctor.user],
                    'Care incident reassigned',
                    f'The incident for {incident.child.full_name} was reassigned by an administrator. '
                    'You are no longer the assigned doctor for this report.',
                    reverse('admin_care_incident_review', args=[incident.pk]),
                )
            if reassigned and incident.assigned_doctor and incident.assigned_doctor.user_id:
                notify_users(
                    [incident.assigned_doctor.user],
                    'Care incident assigned to you',
                    f'An administrator assigned the care incident for {incident.child.full_name} to you. '
                    'Sign in to review the report.',
                    reverse('doctor_incident_review', args=[incident.pk]),
                )
            if incident.reported_by and incident.reported_by.user_id:
                notify_users(
                    [incident.reported_by.user],
                    'Your care incident report was reviewed',
                    f'An administrator reviewed the report for {incident.child.full_name}. '
                    'Sign in to see the status and review notes.',
                    reverse('caretaker_incidents'),
                )
            messages.success(request, 'Care incident review saved.')
            return redirect('admin_care_incidents')
    else:
        form = AdminCareIncidentReviewForm(instance=incident)

    from accounts.views.dashboard_views import dashboard_context

    context = dashboard_context(request)
    context.update({
        'page_title': 'Review Care Incident',
        'active_nav_item': {'label': 'Care Incident Alerts'},
        'active_section': 'staff',
        'incident': incident,
        'form': form,
    })
    return render(request, 'staff_management/admin_care_incident_review.html', context)
