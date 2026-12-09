from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.http import HttpResponseForbidden, JsonResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.db.models import Count, Q
from django.db.models.functions import Trim
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_POST

from accounts.models import AccountProfile
from payments.models import Payment
from payments.services import has_verified_sponsorship_payment
from accounts.views import is_admin_user, resolve_redirect
from accounts.dashboard import record_audit_log
from core.pagination import paginate_queryset
from staff_management.access import is_caretaker, is_doctor, is_teacher
from staff_management.coverage import children_for_staff
from staff_management.models import StaffCoverage, StaffMember
from .care_contacts import caretaker_contact_for_sponsorship
from .communication_context import notifications_for
from .forms import ChildNeedsContributionForm, SponsorMessageForm, SponsorshipForm
from .matching import (
    eligible_child_candidates,
    eligible_children_for_sponsorship,
    request_sponsor_recommendations,
    SponsorMatchingError,
    SponsorMatchingTimeout,
)
from .staff_assignment import (
    attach_sponsor_contact_to_child,
    select_sponsor_contact,
    StaffAssignmentError,
)
from .models import (
    ChildNeedsContribution,
    Notification,
    Sponsorship,
    SponsorshipConversation,
    SponsorshipMessage,
)
from .notifications import notify_users
from children.models import Child


# ==================== SPONSORSHIP CRUD VIEWS ====================

@login_required(login_url='admin_login')
def sponsorship_list(request):
    """List all sponsorships with search and filter"""
    if not is_admin_user(request.user):
        messages.error(request, 'Access denied.')
        return redirect('index')

    sponsorships = Sponsorship.objects.select_related('child').all().order_by('-created_at', '-pk')

    # Search functionality
    search_query = request.GET.get('search', '')
    if search_query:
        sponsorships = sponsorships.filter(
            Q(sponsor_code__icontains=search_query) |
            Q(sponsor_name__icontains=search_query) |
            Q(cnic__icontains=search_query) |
            Q(child__full_name__icontains=search_query)
        )

    # Filter by status
    status_filter = request.GET.get('status', '')
    if status_filter:
        sponsorships = sponsorships.filter(status=status_filter)

    page_obj, filter_query = paginate_queryset(request, sponsorships)
    record_audit_log(request, 'VIEW', 'Sponsorships', details='Viewed sponsorships list')

    context = {
        'sponsorships': page_obj.object_list,
        'page_obj': page_obj,
        'filter_query': filter_query,
        'search_query': search_query,
        'status_filter': status_filter,
    }
    return render(request, 'sponsorships/sponsorship_list.html', context)


@login_required(login_url='admin_login')
def sponsorship_create(request):
    """Create a new sponsorship record"""
    if not is_admin_user(request.user):
        messages.error(request, 'Access denied.')
        return redirect('index')

    if request.method == 'POST':
        form = SponsorshipForm(request.POST)
        if form.is_valid():
            sponsorship = form.save(commit=False)
            sponsorship.save()

            # Update child's sponsor status
            if sponsorship.child:
                sponsorship.child.sponsor_status = 'sponsored'
                sponsorship.child.has_been_sponsored = True
                sponsorship.child.save(update_fields=['sponsor_status', 'has_been_sponsored'])

            record_audit_log(
                request, 'CREATE', 'Sponsorships',
                record_id=sponsorship.sponsor_code,
                details=f'Created sponsorship: {sponsorship.sponsor_name} -> {sponsorship.child}'
            )
            messages.success(request, f'Sponsorship for {sponsorship.sponsor_name} created successfully.')
            return redirect(resolve_redirect(request, reverse('sponsorship_detail', kwargs={'pk': sponsorship.pk})))
        else:
            messages.error(request, 'Please correct the errors below.')
    else:
        form = SponsorshipForm()

    context = {'form': form, 'action': 'Create'}
    return render(request, 'sponsorships/sponsorship_form.html', context)


@login_required(login_url='admin_login')
def sponsorship_detail(request, pk):
    """View detailed sponsorship information"""
    if not is_admin_user(request.user):
        messages.error(request, 'Access denied.')
        return redirect('index')

    sponsorship = get_object_or_404(
        Sponsorship.objects.select_related('child', 'assigned_staff__user'),
        pk=pk,
    )

    record_audit_log(
        request, 'VIEW', 'Sponsorships',
        record_id=sponsorship.sponsor_code,
        details=f'Viewed sponsorship details: {sponsorship.sponsor_name}'
    )

    payment_transactions = Payment.objects.filter(
        Q(sponsorship=sponsorship)
        | Q(child_contribution__sponsorship=sponsorship)
    ).select_related('child_contribution').order_by('-created_at', '-pk')
    child_needs_contributions = sponsorship.child_needs_contributions.select_related(
        'requested_by',
    ).order_by('-created_at', '-pk')
    payment_page_obj, payment_filter_query = paginate_queryset(
        request,
        payment_transactions,
        page_parameter='payments_page',
    )
    contributions_page_obj, contributions_filter_query = paginate_queryset(
        request,
        child_needs_contributions,
        page_parameter='contributions_page',
    )

    context = {
        'sponsorship': sponsorship,
        'payment_transactions': payment_page_obj.object_list,
        'payment_page_obj': payment_page_obj,
        'payment_filter_query': payment_filter_query,
        'child_needs_contributions': contributions_page_obj.object_list,
        'contributions_page_obj': contributions_page_obj,
        'contributions_filter_query': contributions_filter_query,
        'child_needs_contribution_form': ChildNeedsContributionForm(),
        'has_verified_sponsorship_payment': has_verified_sponsorship_payment(sponsorship),
    }
    return render(request, 'sponsorships/sponsorship_detail.html', context)


@login_required(login_url='admin_login')
@require_POST
def child_needs_contribution_request(request, pk):
    if not is_admin_user(request.user):
        return HttpResponseForbidden('Only administrators can request a contribution.')

    sponsorship = get_object_or_404(
        Sponsorship.objects.select_related('sponsor', 'child'),
        pk=pk,
    )
    if (
        sponsorship.status != 'active'
        or not sponsorship.sponsor_id
        or not sponsorship.child_id
        or not has_verified_sponsorship_payment(sponsorship)
    ):
        messages.error(request, 'A verified, active sponsorship with a matched child is required.')
        return redirect('sponsorship_detail', pk=sponsorship.pk)

    form = ChildNeedsContributionForm(request.POST)
    if not form.is_valid():
        messages.error(request, 'Enter a purpose, details, and a one-time amount of at least PKR 100.')
        return redirect('sponsorship_detail', pk=sponsorship.pk)

    contribution = form.save(commit=False)
    contribution.sponsorship = sponsorship
    contribution.requested_by = request.user
    contribution.source = ChildNeedsContribution.SOURCE_ADMIN_REQUEST
    contribution.status = ChildNeedsContribution.STATUS_REQUESTED
    contribution.save()

    notify_users(
        [sponsorship.sponsor],
        'A child-needs contribution was requested',
        'An administrator added a one-time request for your sponsored child. Review it in your sponsor workspace.',
        f"{reverse('sponsor_dashboard')}?section=additional_support",
    )
    record_audit_log(
        request,
        'CREATE',
        'Child Needs Contributions',
        record_id=sponsorship.sponsor_code,
        details=f'Requested a one-time child-needs contribution of PKR {contribution.amount:.2f}',
    )
    messages.success(request, 'One-time contribution request sent to the sponsor.')
    return redirect('sponsorship_detail', pk=sponsorship.pk)


@login_required(login_url='admin_login')
def sponsorship_update(request, pk):
    """Update an existing sponsorship record"""
    if not is_admin_user(request.user):
        messages.error(request, 'Access denied.')
        return redirect('index')

    sponsorship = get_object_or_404(Sponsorship, pk=pk)
    old_child = sponsorship.child
    old_status = sponsorship.status
    old_status_display = sponsorship.get_status_display()

    if request.method == 'POST':
        form = SponsorshipForm(request.POST, instance=sponsorship)
        if form.is_valid():
            new_status = form.cleaned_data['status']
            status_changed = old_status != new_status
            status_change_reason = form.cleaned_data.get('status_change_reason', '').strip()
            with transaction.atomic():
                sponsorship = form.save(commit=False)
                if status_changed:
                    new_status_display = sponsorship.get_status_display()
                    status_note = (
                        f'[{timezone.localdate():%Y-%m-%d}] Status changed from '
                        f'{old_status_display} to {new_status_display}: {status_change_reason}'
                    )
                    sponsorship.admin_notes = '\n'.join(
                        note for note in (sponsorship.admin_notes.strip(), status_note) if note
                    )
                    sponsorship.ended_at = timezone.localdate() if new_status == 'ended' else None
                sponsorship.save()

                if old_child != sponsorship.child:
                    if old_child and not Sponsorship.objects.filter(
                        child=old_child,
                        status__in=['active', 'paused'],
                    ).exclude(pk=sponsorship.pk).exists():
                        Child.objects.filter(pk=old_child.pk).update(sponsor_status='available')
                    if sponsorship.child:
                        Child.objects.filter(pk=sponsorship.child_id).update(
                            sponsor_status='sponsored',
                            has_been_sponsored=True,
                        )
                elif (
                    old_status in ['active', 'paused']
                    and sponsorship.status not in ['active', 'paused']
                    and sponsorship.child
                    and not Sponsorship.objects.filter(
                        child_id=sponsorship.child_id,
                        status__in=['active', 'paused'],
                    ).exclude(pk=sponsorship.pk).exists()
                ):
                    Child.objects.filter(pk=sponsorship.child_id).update(sponsor_status='available')
                elif (
                    old_status not in ['active', 'paused']
                    and sponsorship.status in ['active', 'paused']
                    and sponsorship.child
                ):
                    Child.objects.filter(pk=sponsorship.child_id).update(
                        sponsor_status='sponsored',
                        has_been_sponsored=True,
                    )

            record_audit_log(
                request, 'UPDATE', 'Sponsorships',
                record_id=sponsorship.sponsor_code,
                details=(
                    f'Status changed from {old_status_display} to {sponsorship.get_status_display()}. '
                    f'Reason: {status_change_reason}'
                    if status_changed else f'Updated sponsorship: {sponsorship.sponsor_name}'
                ),
            )
            if status_changed and sponsorship.sponsor_id:
                notify_users(
                    [sponsorship.sponsor],
                    f'Sponsorship status changed to {sponsorship.get_status_display()}',
                    f'Your sponsorship status changed from {old_status_display} to '
                    f'{sponsorship.get_status_display()}. Reason: {status_change_reason}',
                    reverse('sponsor_dashboard'),
                )
            messages.success(request, f'Sponsorship for {sponsorship.sponsor_name} updated successfully.')
            return redirect(resolve_redirect(request, reverse('sponsorship_detail', kwargs={'pk': sponsorship.pk})))
        else:
            messages.error(request, 'Please correct the errors below.')
    else:
        form = SponsorshipForm(instance=sponsorship)

    context = {'form': form, 'action': 'Update', 'sponsorship': sponsorship}
    return render(request, 'sponsorships/sponsorship_form.html', context)


@login_required(login_url='admin_login')
def sponsorship_delete(request, pk):
    """Delete a sponsorship record"""
    if not is_admin_user(request.user):
        messages.error(request, 'Access denied.')
        return redirect('index')

    sponsorship = get_object_or_404(Sponsorship, pk=pk)

    if request.method == 'POST':
        sponsor_name = sponsorship.sponsor_name
        sponsor_code = sponsorship.sponsor_code
        child_id = sponsorship.child_id
        try:
            with transaction.atomic():
                sponsorship.delete()
                if child_id and not Sponsorship.objects.filter(
                    child_id=child_id,
                    status__in=['active', 'paused'],
                ).exists():
                    Child.objects.filter(pk=child_id).update(sponsor_status='available')
        except ProtectedError:
            messages.error(
                request,
                'This sponsorship cannot be deleted because it has payment records. '
                'End the sponsorship instead to preserve its payment history.',
            )
            return redirect('sponsorship_detail', pk=sponsorship.pk)

        record_audit_log(
            request, 'DELETE', 'Sponsorships',
            record_id=sponsor_code,
            details=f'Deleted sponsorship: {sponsor_name}'
        )
        messages.success(request, f'Sponsorship for {sponsor_name} deleted successfully.')
        return redirect(resolve_redirect(request, reverse('sponsorship_list')))

    payment_count = sponsorship.payment_transactions.count()
    context = {
        'sponsorship': sponsorship,
        'payment_count': payment_count,
        'has_payment_history': payment_count > 0,
    }
    return render(request, 'sponsorships/sponsorship_confirm_delete.html', context)


@login_required(login_url='admin_login')
def sponsor_matching_dashboard(request):
    if not is_admin_user(request.user):
        messages.error(request, 'Access denied.')
        return redirect('index')

    pending_requests = list(
        Sponsorship.objects.filter(status='pending')
        .select_related('sponsor', 'assigned_staff__user')
        .order_by('created_at')
    )
    available_children = eligible_child_candidates().annotate(
        trimmed_needs_summary=Trim('needs_summary'),
    )
    missing_profile_children = available_children.filter(trimmed_needs_summary='')
    missing_profile_count = missing_profile_children.count()
    eligible_candidates = list(available_children.exclude(trimmed_needs_summary=''))

    for sponsorship in pending_requests:
        eligible = eligible_children_for_sponsorship(
            sponsorship,
            candidates=eligible_candidates,
        )
        sponsorship.admin_override_children = eligible
        eligible_by_id = {child.pk: child for child in eligible}
        current_recommendations = (sponsorship.match_recommendations or [])[:1]
        sponsorship.ai_recommendation_rows = [
            {
                'child': eligible_by_id[recommendation['child_id']],
                'rank': recommendation.get('rank', index),
                'similarity': recommendation.get('semantic_similarity'),
                'priority_level': eligible_by_id[recommendation['child_id']].priority_level,
                'needs_summary': eligible_by_id[recommendation['child_id']].needs_summary,
            }
            for index, recommendation in enumerate(current_recommendations, start=1)
            if recommendation.get('child_id') in eligible_by_id
        ]
        sponsorship.stale_recommendation_count = len(current_recommendations) - len(
            sponsorship.ai_recommendation_rows
        )

    context = {
        'pending_requests': pending_requests,
        'missing_profile_count': missing_profile_count,
        'missing_profile_children': missing_profile_children,
        'selected_request_id': request.GET.get('request', ''),
        'active_section': 'ai',
        'page_title': 'AI Sponsor Matching',
        'ai_matching_active': True,
    }
    return render(request, 'sponsorships/ai_sponsor_matching.html', context)


@login_required(login_url='admin_login')
@require_POST
def sponsorship_match_generate(request, pk):
    wants_json = 'application/json' in request.headers.get('Accept', '')
    if not is_admin_user(request.user):
        if wants_json:
            return JsonResponse({'message': 'Only administrators can generate sponsor matching recommendations.'}, status=403)
        return HttpResponseForbidden('Only administrators can generate sponsor matching recommendations.')

    sponsorship = get_object_or_404(Sponsorship, pk=pk, status='pending')
    dashboard_url = f"{reverse('sponsor_matching_dashboard')}?request={sponsorship.pk}"
    previously_seen_ids = {
        child_id
        for child_id in (sponsorship.match_seen_child_ids or [])
        if isinstance(child_id, int) and not isinstance(child_id, bool)
    }
    for recommendation in sponsorship.match_recommendations or []:
        child_id = recommendation.get('child_id') if isinstance(recommendation, dict) else None
        if isinstance(child_id, int) and not isinstance(child_id, bool):
            previously_seen_ids.add(child_id)

    children = [
        child
        for child in eligible_children_for_sponsorship(sponsorship)
        if child.pk not in previously_seen_ids
    ]
    if not children:
        message = 'No new eligible matches remain. Previously shown and previously sponsored children are skipped.'
        if wants_json:
            return JsonResponse({'message': message}, status=400)
        messages.warning(
            request,
            message,
        )
        return redirect(dashboard_url)

    try:
        model_name, recommendations = request_sponsor_recommendations(
            sponsorship,
            children,
            limit=1,
        )
    except SponsorMatchingError as exc:
        if wants_json:
            status = 504 if isinstance(exc, SponsorMatchingTimeout) else 503
            return JsonResponse({'message': str(exc)}, status=status)
        messages.error(request, str(exc))
        return redirect(dashboard_url)

    recommendations = recommendations[:1]
    if not recommendations:
        message = 'The matching model did not return a new eligible child.'
        if wants_json:
            return JsonResponse({'message': message}, status=502)
        messages.error(request, message)
        return redirect(dashboard_url)

    previously_seen_ids.update(item['child_id'] for item in recommendations)
    sponsorship.match_recommendations = recommendations
    sponsorship.match_seen_child_ids = sorted(previously_seen_ids)
    sponsorship.matching_model = model_name
    sponsorship.match_generated_at = timezone.now()
    sponsorship.save(update_fields=[
        'match_recommendations', 'match_seen_child_ids', 'matching_model', 'match_generated_at',
    ])
    record_audit_log(
        request,
        'VIEW',
        'AI Sponsor Matching',
        record_id=sponsorship.sponsor_code,
        details=f'Generated one new recommendation using {model_name}.',
    )
    messages.success(request, 'The best eligible match is ready. Generate another match to see a different child.')
    if wants_json:
        return JsonResponse({'redirect_url': dashboard_url})
    return redirect(dashboard_url)


@login_required(login_url='admin_login')
@require_POST
def sponsorship_approve(request, pk):
    if not is_admin_user(request.user):
        return redirect('index')
    sponsorship = get_object_or_404(Sponsorship, pk=pk)
    if request.method == 'POST' and sponsorship.status == 'pending':
        selection_mode = request.POST.get('selection_mode')
        review_url = f"{reverse('sponsor_matching_dashboard')}?request={sponsorship.pk}"
        error_url = review_url if selection_mode in {'ai_recommended', 'admin_override'} else reverse(
            'sponsorship_detail', kwargs={'pk': sponsorship.pk}
        )
        reason = request.POST.get('admin_notes', '').strip()
        if not 5 <= len(reason) <= 150:
            messages.error(request, 'Enter a reason between 5 and 150 characters before approving this sponsorship.')
            return redirect(error_url)
        if sponsorship.sponsor_id and Sponsorship.objects.filter(
            sponsor_id=sponsorship.sponsor_id,
            status__in=['pending', 'active', 'paused'],
        ).exclude(pk=sponsorship.pk).exists():
            messages.error(request, 'This sponsor account already has a pending or current sponsorship.')
            return redirect(error_url)

        child_id = request.POST.get('child_id', '').strip()
        if not child_id.isdigit():
            messages.error(request, 'Select an AI recommendation or an available child before approval.')
            return redirect(error_url)

        eligible_children = Child.objects.filter(
            sponsor_status='available',
            has_been_sponsored=False,
        ).exclude(
            sponsorships__status__in=['active', 'paused', 'ended'],
        ).distinct()
        child = get_object_or_404(eligible_children, pk=int(child_id))
        if not child.needs_summary.strip():
            messages.error(request, 'This child needs a staff-reviewed support summary before a match can be approved.')
            return redirect(error_url)
        if child.monthly_support_need is not None and child.monthly_support_need > sponsorship.monthly_amount:
            messages.error(request, 'This child\'s estimated monthly support need is above the sponsor\'s budget.')
            return redirect(error_url)

        recommendation = next(
            (
                item for item in (sponsorship.match_recommendations or [])[:1]
                if item.get('child_id') == child.pk
            ),
            None,
        )
        if selection_mode == 'ai_recommended' and recommendation is None:
            messages.error(request, 'Approve the currently displayed AI match or generate a new match first.')
            return redirect(error_url)
        decision_source = (
            'ai_recommended'
            if recommendation and selection_mode == 'ai_recommended'
            else 'admin_override'
        )
        try:
            selected_staff, staff_assignment = select_sponsor_contact(sponsorship, child)
        except StaffAssignmentError as exc:
            messages.error(request, str(exc))
            return redirect(error_url)

        similarity = recommendation.get('semantic_similarity') if recommendation else None
        stored_score = (
            int(round(max(0.0, min(1.0, float(similarity))) * 100))
            if similarity is not None else 0
        )
        try:
            with transaction.atomic():
                sponsorship = Sponsorship.objects.select_for_update().get(pk=sponsorship.pk)
                child = Child.objects.select_for_update().get(pk=child.pk)
                try:
                    selected_staff = StaffMember.objects.select_for_update().get(
                        pk=selected_staff.pk,
                        employment_status='active',
                    )
                except StaffMember.DoesNotExist:
                    messages.error(request, 'The assigned care contact is no longer active. Try approving again.')
                    return redirect(error_url)
                if (
                    child.sponsor_status != 'available'
                    or child.has_been_sponsored
                    or sponsorship.status != 'pending'
                ):
                    messages.error(request, 'The sponsorship or child changed while this match was being approved. Refresh and try again.')
                    return redirect(error_url)
                if sponsorship.sponsor_id and Sponsorship.objects.filter(
                    sponsor_id=sponsorship.sponsor_id,
                    status__in=['pending', 'active', 'paused'],
                ).exclude(pk=sponsorship.pk).exists():
                    messages.error(request, 'This sponsor account already has a pending or current sponsorship.')
                    return redirect(error_url)

                attach_sponsor_contact_to_child(child, selected_staff)
                sponsorship.child = child
                sponsorship.status = 'active'
                sponsorship.ai_match_score = stored_score
                sponsorship.assigned_staff = selected_staff
                sponsorship.match_decision_source = decision_source
                sponsorship.match_decision_reason = reason
                sponsorship.admin_notes = reason
                sponsorship.save(update_fields=[
                    'child', 'status', 'ai_match_score', 'assigned_staff',
                    'match_decision_source', 'match_decision_reason', 'admin_notes',
                ])
                child.sponsor_status = 'sponsored'
                child.has_been_sponsored = True
                child.save(update_fields=['sponsor_status', 'has_been_sponsored'])
        except StaffAssignmentError as exc:
            messages.error(request, str(exc))
            return redirect(error_url)
        except IntegrityError:
            messages.error(request, 'This sponsor account already has a pending or current sponsorship.')
            return redirect(error_url)
        record_audit_log(
            request,
            'UPDATE',
            'Sponsorships',
            record_id=sponsorship.sponsor_code,
            details=(
                f"{'AI recommendation' if decision_source == 'ai_recommended' else 'Admin override'} "
                f"matched {child.full_name} with staff {selected_staff.staff_id}. "
                f"Staff assignment basis: {staff_assignment['selection_basis']}. Reason: {reason}"
            ),
        )
        if sponsorship.sponsor_id:
            notify_users(
                [sponsorship.sponsor],
                'Sponsorship approved and matched',
                f'Matched child: {child.full_name}. Your assigned care contact is '
                f"{selected_staff.user.get_full_name() or selected_staff.user.username}. Reason: {reason}",
                reverse('sponsor_child_detail', kwargs={'pk': child.pk}),
            )
        messages.success(request, f'Request approved. {child.full_name} was matched and a care contact was assigned.')
    return redirect('sponsorship_detail', pk=sponsorship.pk)


@login_required(login_url='admin_login')
def sponsorship_reject(request, pk):
    if not is_admin_user(request.user):
        return redirect('index')
    sponsorship = get_object_or_404(Sponsorship, pk=pk)
    if request.method == 'POST' and sponsorship.status == 'pending':
        reason = request.POST.get('admin_notes', '').strip()
        if not 5 <= len(reason) <= 150:
            messages.error(request, 'Enter a reason between 5 and 150 characters before rejecting this sponsorship.')
            return redirect('sponsorship_detail', pk=sponsorship.pk)
        sponsorship.status = 'rejected'
        sponsorship.admin_notes = reason
        sponsorship.save(update_fields=['status', 'admin_notes'])
        record_audit_log(
            request,
            'UPDATE',
            'Sponsorships',
            record_id=sponsorship.sponsor_code,
            details=f'Rejected sponsor request. Reason: {reason}',
        )
        if sponsorship.sponsor_id:
            notify_users(
                [sponsorship.sponsor],
                'Sponsorship request update',
                f'Your sponsorship request was not approved. Reason: {reason} '
                'Sign in to view the update or contact the organization.',
                reverse('sponsor_dashboard'),
            )
        messages.success(request, 'Sponsorship request rejected.')
    return redirect('sponsorship_detail', pk=sponsorship.pk)


@login_required(login_url='sponsor_login')
@require_POST
def sponsor_cancel_sponsorship(request, pk):
    profile = getattr(request.user, 'account_profile', None)
    if not profile or profile.role != AccountProfile.ROLE_SPONSOR:
        return HttpResponseForbidden('Only sponsors can end their sponsorship.')

    sponsorship = get_object_or_404(
        Sponsorship.objects.select_related('child'),
        pk=pk,
        sponsor=request.user,
        status='active',
    )
    reason = request.POST.get('reason', '').strip()
    if not 5 <= len(reason) <= 150:
        messages.error(request, 'Please explain why you are ending the sponsorship in 5 to 150 characters.')
        if sponsorship.child_id:
            return redirect('sponsor_child_detail', pk=sponsorship.child_id)
        return redirect('sponsor_dashboard')

    today = timezone.localdate()
    if not sponsorship.minimum_commitment_end_date:
        messages.error(request, 'Please contact an administrator to confirm the agreement term before ending this sponsorship.')
        return redirect('sponsor_dashboard')
    if today < sponsorship.minimum_commitment_end_date:
        messages.error(
            request,
            f'This sponsorship has a minimum commitment through {sponsorship.minimum_commitment_end_date}.',
        )
        if sponsorship.child_id:
            return redirect('sponsor_child_detail', pk=sponsorship.child_id)
        return redirect('sponsor_dashboard')

    with transaction.atomic():
        sponsorship.status = 'ended'
        sponsorship.ended_at = today
        sponsorship.save(update_fields=['status', 'ended_at'])
        if sponsorship.child_id and not Sponsorship.objects.filter(
            child_id=sponsorship.child_id,
            status__in=['active', 'paused'],
        ).exclude(pk=sponsorship.pk).exists():
            sponsorship.child.sponsor_status = 'available'
            sponsorship.child.save(update_fields=['sponsor_status'])

    record_audit_log(
        request,
        'UPDATE',
        'Sponsorships',
        record_id=sponsorship.sponsor_code,
        details=f'Sponsor ended the sponsorship after the minimum commitment period. Reason: {reason}',
    )
    notify_users(
        [request.user],
        'Sponsorship ended',
        f'Your sponsorship has ended. Reason: {reason} Thank you for supporting a child through KafalatCare.',
        reverse('sponsor_dashboard'),
    )
    staff_users = [
        conversation.staff.user
        for conversation in sponsorship.conversations.select_related('staff__user')
        if conversation.staff and conversation.staff.user
    ]
    notify_users(
        staff_users,
        'Sponsorship ended',
        f'A sponsorship conversation you participated in is now closed. Reason: {reason}',
        reverse('sponsorship_message_inbox'),
    )
    admins = request.user.__class__.objects.filter(account_profile__role=AccountProfile.ROLE_ADMIN)
    notify_users(
        admins,
        'Sponsorship ended',
        f'A sponsor ended a sponsorship after the minimum commitment period. Reason: {reason}',
        reverse('sponsorship_detail', kwargs={'pk': sponsorship.pk}),
    )
    messages.success(request, 'Your sponsorship has ended.')
    return redirect('sponsor_dashboard')


def _active_sponsorship_conversation_for_user(request, conversation_id):
    conversation = get_object_or_404(
        SponsorshipConversation.objects.select_related(
            'sponsorship__sponsor',
            'sponsorship__child',
            'staff__user',
        ),
        pk=conversation_id,
        sponsorship__status='active',
    )
    sponsor = conversation.sponsorship.sponsor
    staff_user = conversation.staff.user if conversation.staff else None
    profile = getattr(request.user, 'account_profile', None)
    if (
        sponsor
        and request.user.pk == sponsor.pk
        and profile
        and profile.role == AccountProfile.ROLE_SPONSOR
    ):
        if has_verified_sponsorship_payment(conversation.sponsorship):
            return conversation
        raise PermissionError
    if (
        staff_user
        and request.user.pk == staff_user.pk
        and profile
        and profile.role == AccountProfile.ROLE_STAFF
        and conversation.staff.employment_status == 'active'
    ):
        contact = caretaker_contact_for_sponsorship(conversation.sponsorship)
        if contact['staff'] and contact['staff'].pk == conversation.staff_id:
            return conversation
    raise PermissionError


def _communication_page_context(request, page_title):
    profile = getattr(request.user, 'account_profile', None)
    context = {
        'page_title': page_title,
        'communication_role': profile.role if profile else '',
    }
    if profile and profile.role == AccountProfile.ROLE_SPONSOR:
        from accounts.views.sponsor_views import sponsor_dashboard_context

        context.update(sponsor_dashboard_context(request))
        context['page_title'] = page_title
        context['active_section'] = 'communications'
    elif profile and profile.role == AccountProfile.ROLE_DONOR:
        from accounts.views.donor_views import donor_dashboard_context

        context.update(donor_dashboard_context(request))
        context['page_title'] = page_title
        context['active_section'] = 'communications'
        context['nav_items'] = [
            *context['nav_items'],
            {
                'id': 'communications',
                'label': 'Notifications',
                'icon': 'bi bi-bell',
                'url': reverse('notification_list'),
            },
        ]
    elif profile and profile.role == AccountProfile.ROLE_STAFF:
        staff_member = StaffMember.objects.filter(
            user=request.user,
            employment_status='active',
        ).first()
        if staff_member:
            if is_caretaker(staff_member):
                from staff_management.views.caretaker_views import caretaker_shell_context

                staff_context = caretaker_shell_context(request, staff_member, 'communications')
            elif is_doctor(staff_member):
                from staff_management.views.doctor_views import doctor_shell_context

                staff_context = doctor_shell_context(request, staff_member, 'communications')
            elif is_teacher(staff_member):
                from staff_management.views.teacher_views import teacher_shell_context

                staff_context = teacher_shell_context(request, staff_member, 'communications')
            else:
                staff_name = request.user.get_full_name() or request.user.username or 'Staff'
                initials = ''.join(part[0] for part in staff_name.split()[:2]).upper() or 'ST'
                staff_context = {
                    'staff_member': staff_member,
                    'nav_items': [{
                        'id': 'communications',
                        'label': 'Messages',
                        'icon': 'bi bi-chat-dots',
                        'url': reverse('sponsorship_message_inbox'),
                    }],
                    'active_section': 'communications',
                    'active_management_section': None,
                    'admin_name': staff_name,
                    'admin_role': 'Staff',
                    'user_initials': initials[:2],
                }
            context.update(staff_context)
            context['page_title'] = page_title
            context['active_section'] = 'communications'
            context['show_dashboard_nav'] = True
    return context


@login_required(login_url='login')
def sponsorship_message_inbox(request):
    profile = getattr(request.user, 'account_profile', None)
    message_sponsorship = None
    message_form = None
    if profile and profile.role == AccountProfile.ROLE_SPONSOR:
        conversations = SponsorshipConversation.objects.filter(
            sponsorship__sponsor=request.user,
            sponsorship__status='active',
            sponsorship__payment_transactions__status=Payment.STATUS_PAID,
        )
        message_sponsorship = Sponsorship.objects.filter(
            sponsor=request.user,
            status='active',
            payment_transactions__status=Payment.STATUS_PAID,
        ).select_related('child', 'assigned_staff__user').distinct().order_by('-start_date', '-created_at').first()
        if message_sponsorship:
            contact = caretaker_contact_for_sponsorship(message_sponsorship)
            message_form = SponsorMessageForm(assigned_staff=contact['staff'])
    elif profile and profile.role == AccountProfile.ROLE_STAFF:
        staff_member = StaffMember.objects.filter(
            user=request.user,
            employment_status='active',
        ).first()
        if staff_member is None or not is_caretaker(staff_member):
            return HttpResponseForbidden('Only active caretakers can access sponsor care conversations.')
        conversations = SponsorshipConversation.objects.filter(
            staff=staff_member,
            sponsorship__status='active',
            sponsorship__child__in=children_for_staff(
                staff_member,
                StaffCoverage.ROLE_CARETAKER,
            ),
        )
    else:
        return HttpResponseForbidden('Only sponsors and active staff can access sponsorship messages.')

    conversations = conversations.select_related(
        'sponsorship__child',
        'sponsorship__sponsor',
        'staff__user',
    ).distinct().annotate(
        unread_message_count=Count(
            'messages',
            filter=Q(messages__read_at__isnull=True) & ~Q(messages__sender=request.user),
        ),
    ).order_by('-updated_at', '-pk')
    page_obj, filter_query = paginate_queryset(request, conversations)
    context = _communication_page_context(request, 'Sponsorship Messages')
    context['conversations'] = page_obj.object_list
    context['page_obj'] = page_obj
    context['filter_query'] = filter_query
    context['message_sponsorship'] = message_sponsorship
    context['message_form'] = message_form
    if profile and profile.role == AccountProfile.ROLE_SPONSOR and message_sponsorship:
        context['sponsor_care_contact'] = caretaker_contact_for_sponsorship(message_sponsorship)
    return render(request, 'sponsorships/message_inbox.html', context)


@login_required(login_url='login')
@require_POST
def sponsor_message_send(request, child_id):
    profile = getattr(request.user, 'account_profile', None)
    if not profile or profile.role != AccountProfile.ROLE_SPONSOR:
        return HttpResponseForbidden('Only sponsors can start a sponsorship conversation.')

    sponsorship = get_object_or_404(
        Sponsorship.objects.select_related('child'),
        sponsor=request.user,
        child_id=child_id,
        status='active',
    )
    if not has_verified_sponsorship_payment(sponsorship):
        return HttpResponseForbidden('A verified first sponsorship payment is required to contact staff.')
    contact = caretaker_contact_for_sponsorship(sponsorship)
    if not contact['staff']:
        messages.error(
            request,
            'Your caretaker is unavailable and no temporary cover is currently assigned. Contact the care team administrator.',
        )
        return redirect('sponsor_child_detail', pk=child_id)
    form = SponsorMessageForm(request.POST, assigned_staff=contact['staff'])
    if not form.is_valid():
        messages.error(request, 'Enter a message for your current caretaker contact.')
        return redirect('sponsor_child_detail', pk=child_id)

    staff_member = form.cleaned_data['staff']
    if staff_member.pk != contact['staff'].pk:
        messages.error(request, 'The caretaker contact changed. Refresh the page and try again.')
        return redirect('sponsor_child_detail', pk=child_id)
    with transaction.atomic():
        conversation, _ = SponsorshipConversation.objects.get_or_create(
            sponsorship=sponsorship,
            staff=staff_member,
        )
        message = SponsorshipMessage.objects.create(
            conversation=conversation,
            sender=request.user,
            body=form.cleaned_data['body'].strip(),
        )
        conversation.updated_at = message.created_at
        conversation.save(update_fields=['updated_at'])

    is_selected_caretaker = is_caretaker(staff_member)
    notify_users(
        [staff_member.user],
        'New message about an assigned child' if is_selected_caretaker else 'New sponsorship message',
        (
            'A sponsor sent you a message about a child assigned to you. Sign in to read it in Child Messages.'
            if is_selected_caretaker
            else 'A sponsor sent you a message. Sign in to reply in the sponsorship message center.'
        ),
        (
            reverse('caretaker_messages')
            if is_selected_caretaker
            else reverse('sponsorship_message_thread', kwargs={'conversation_id': conversation.pk})
        ),
    )
    messages.success(request, 'Your message was sent to the staff member.')
    return redirect('sponsor_message_thread', conversation_id=conversation.pk)


@login_required(login_url='login')
def sponsorship_message_thread(request, conversation_id):
    try:
        conversation = _active_sponsorship_conversation_for_user(request, conversation_id)
    except PermissionError:
        return HttpResponseForbidden('You are not a participant in this conversation.')

    staff_user = conversation.staff.user if conversation.staff else None
    if staff_user is None:
        return HttpResponseForbidden('This conversation has no available staff member.')
    recipient = (
        staff_user
        if request.user.pk == conversation.sponsorship.sponsor_id
        else conversation.sponsorship.sponsor
    )
    if recipient is None:
        return HttpResponseForbidden('This conversation has no available recipient.')

    if request.method == 'POST':
        is_current_caretaker_contact = False
        if request.user.pk == conversation.sponsorship.sponsor_id:
            contact = caretaker_contact_for_sponsorship(conversation.sponsorship)
            is_current_caretaker_contact = (
                contact['staff'] is not None
                and contact['staff'].pk == conversation.staff_id
            )
        else:
            is_current_caretaker_contact = True
        if not is_current_caretaker_contact:
            messages.error(
                request,
                'This temporary coverage period has ended. Message your current caretaker contact instead.',
            )
            return redirect('sponsor_message_thread', conversation_id=conversation.pk)
        body = request.POST.get('body', '').strip()
        if not body or len(body) > 4000:
            messages.error(request, 'Enter a message of 1 to 4000 characters.')
        else:
            sent_message = SponsorshipMessage.objects.create(
                conversation=conversation,
                sender=request.user,
                body=body,
            )
            conversation.updated_at = sent_message.created_at
            conversation.save(update_fields=['updated_at'])
            recipient_profile = getattr(recipient, 'account_profile', None)
            thread_url = (
                reverse('sponsor_message_thread', kwargs={'conversation_id': conversation.pk})
                if recipient_profile and recipient_profile.role == AccountProfile.ROLE_SPONSOR
                else reverse('sponsorship_message_thread', kwargs={'conversation_id': conversation.pk})
            )
            notify_users(
                [recipient],
                'New sponsorship message',
                'You have a new message in a sponsorship conversation. Sign in to read and reply.',
                thread_url,
            )
            messages.success(request, 'Your message was sent.')
            if request.user.pk == conversation.sponsorship.sponsor_id:
                return redirect('sponsor_message_thread', conversation_id=conversation.pk)
            return redirect('sponsorship_message_thread', conversation_id=conversation.pk)

    conversation.messages.exclude(sender=request.user).filter(read_at__isnull=True).update(
        read_at=timezone.now(),
    )
    contact = caretaker_contact_for_sponsorship(conversation.sponsorship)
    can_reply = bool(
        contact['staff']
        and contact['staff'].pk == conversation.staff_id
    )
    context = _communication_page_context(request, 'Sponsorship Conversation')
    context.update({
        'conversation': conversation,
        'conversation_messages': conversation.messages.select_related('sender'),
        'can_reply': can_reply,
        'contact_changed': not can_reply,
    })
    return render(request, 'sponsorships/message_thread.html', context)


def _sync_admin_leave_alerts(user):
    if not is_admin_user(user):
        return set()
    from staff_management.leave_alerts import sync_uncovered_leave_notifications

    return sync_uncovered_leave_notifications(user)['notification_ids']


@login_required(login_url='login')
def notification_list(request):
    profile = getattr(request.user, 'account_profile', None)
    _sync_admin_leave_alerts(request.user)
    notifications = notifications_for(request.user)
    page_obj, filter_query = paginate_queryset(request, notifications)
    context = _communication_page_context(request, 'Notifications')
    context['page_obj'] = page_obj
    context['filter_query'] = filter_query
    context['unread_notification_count'] = notifications.filter(read_at__isnull=True).count()
    if profile and profile.role == AccountProfile.ROLE_CHILD:
        from accounts.views.child_portal_views import child_notification_portal_url, child_portal_nav_items
        from children.models import Child

        child = Child.objects.filter(portal_user=request.user).first()
        child_name = child.full_name if child else request.user.get_full_name() or request.user.username
        context.update({
            'show_dashboard_nav': True,
            'nav_items': child_portal_nav_items(),
            'active_section': 'notifications',
            'active_nav_item': {'id': 'notifications', 'label': 'Notifications'},
            'admin_name': child_name,
            'admin_role': 'Child Portal',
            'user_initials': ''.join(part[0] for part in child_name.split()[:2]).upper() or 'ST',
        })
        for notification in page_obj.object_list:
            notification.child_portal_url = child_notification_portal_url(notification)
    return render(request, 'sponsorships/notification_list.html', context)


@login_required(login_url='login')
@require_GET
def notification_open(request, pk):
    notification = get_object_or_404(notifications_for(request.user), pk=pk)
    protected_alert_ids = _sync_admin_leave_alerts(request.user)
    if notification.pk not in protected_alert_ids:
        Notification.objects.filter(pk=notification.pk, read_at__isnull=True).update(read_at=timezone.now())

    profile = getattr(request.user, 'account_profile', None)
    if profile and profile.role == AccountProfile.ROLE_CHILD:
        from accounts.views.child_portal_views import child_notification_portal_url

        target_url = child_notification_portal_url(notification)
    else:
        target_url = notification.url

    if target_url and url_has_allowed_host_and_scheme(
        target_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return redirect(target_url)
    return redirect('notification_list')


@login_required(login_url='login')
@require_POST
def notification_mark_all_read(request):
    protected_alert_ids = _sync_admin_leave_alerts(request.user)
    unread_notifications = notifications_for(request.user).filter(read_at__isnull=True)
    if protected_alert_ids:
        unread_notifications = unread_notifications.exclude(pk__in=protected_alert_ids)
    unread_notifications.update(
        read_at=timezone.now(),
    )
    if protected_alert_ids:
        messages.info(request, 'Other notifications were marked as read. Approved-leave coverage alerts remain unread until all responsibilities are covered.')
    else:
        messages.success(request, 'All notifications marked as read.')
    return redirect('notification_list')


@login_required(login_url='login')
@require_POST
def notification_mark_read(request, pk):
    notification = get_object_or_404(notifications_for(request.user), pk=pk)
    protected_alert_ids = _sync_admin_leave_alerts(request.user)
    if notification.pk in protected_alert_ids:
        messages.info(request, 'This alert stays unread until all responsibilities for the approved leave are covered.')
    elif notification.read_at is None:
        notification.read_at = timezone.now()
        notification.save(update_fields=['read_at'])
    profile = getattr(request.user, 'account_profile', None)
    if profile and profile.role == AccountProfile.ROLE_CHILD:
        return redirect('notification_list')
    return redirect('notification_list')
