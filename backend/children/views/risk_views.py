from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from accounts.dashboard import record_audit_log
from accounts.views import is_admin_user

from ..health_analysis import can_access_child_health
from ..models import Child, ChildRiskReview
from ..risk_forms import ChildRiskReviewForm
from ..risk_scoring import score_child_wellbeing


@login_required(login_url='admin_login')
def child_risk_scoring_list(request):
    if not is_admin_user(request.user):
        messages.error(request, 'Access denied.')
        return redirect('index')

    search = request.GET.get('search', '').strip()[:100]
    children = Child.objects.order_by('child_id')
    if search:
        children = children.filter(
            Q(child_id__icontains=search)
            | Q(full_name__icontains=search)
        )

    record_audit_log(
        request,
        'VIEW',
        'Child Risk Scoring',
        details='Viewed child risk assessment list',
    )
    return render(request, 'children/child_risk_scoring_list.html', {
        'children': children,
        'search': search,
    })


@login_required(login_url='admin_login')
def child_risk_assessment(request, pk):
    child = get_object_or_404(Child, pk=pk)
    allowed, viewer_role = can_access_child_health(request.user, child)
    if not allowed:
        messages.error(
            request,
            'This assessment is only available to the administrator and assigned doctor or caretaker.',
        )
        return redirect('index')

    assessment = score_child_wellbeing(child)
    review_form = None
    if request.method == 'POST':
        if not assessment['can_score']:
            messages.error(
                request,
                'There is not enough recent data to save a risk review.',
            )
            return redirect('child_risk_assessment', pk=child.pk)

        review_form = ChildRiskReviewForm(
            request.POST,
            suggested_level=assessment['risk_level'],
        )
        if review_form.is_valid():
            final_level = review_form.cleaned_data['final_level']
            is_override = final_level != assessment['risk_level']
            ChildRiskReview.objects.create(
                child=child,
                reviewer=request.user,
                score=assessment['score'],
                suggested_level=assessment['risk_level'],
                final_level=final_level,
                override_reason=(
                    review_form.cleaned_data['override_reason'].strip()
                    if is_override else ''
                ),
                reviewer_notes=review_form.cleaned_data['reviewer_notes'].strip(),
                evidence_snapshot=assessment['evidence_snapshot'],
            )
            record_audit_log(
                request,
                'OVERRIDE' if is_override else 'REVIEW',
                'Child Risk Scoring',
                record_id=child.child_id,
                details=(
                    f'Saved staff-reviewed level {final_level} for a '
                    f'{assessment["risk_level"]} baseline assessment'
                ),
            )
            messages.success(request, 'Your review has been saved.')
            return redirect('child_risk_assessment', pk=child.pk)
    elif assessment['can_score']:
        review_form = ChildRiskReviewForm(
            suggested_level=assessment['risk_level'],
            initial={'final_level': assessment['risk_level']},
        )

    record_audit_log(
        request,
        'VIEW',
        'Child Risk Scoring',
        record_id=child.child_id,
        details='Viewed child risk assessment',
    )
    return render(request, 'children/child_risk_assessment.html', {
        'child': child,
        'assessment': assessment,
        'review_form': review_form,
        'recent_reviews': child.risk_reviews.select_related('reviewer')[:5],
        'viewer_role': viewer_role,
        'risk_list_url': reverse('child_risk_scoring_list'),
    })
