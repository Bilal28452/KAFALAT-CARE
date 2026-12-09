from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required

from django.core import signing
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from accounts.dashboard import record_audit_log
from core.pagination import paginate_queryset
from accounts.models import AccountProfile
from accounts.views import is_admin_user
from sponsorships.notifications import notify_users
from staff_management.coverage import is_staff_unavailable
from staff_management.models import StaffCoverage, StaffMember
from ..health_analysis import (
    can_access_child_health,
    health_children_for_user,
    health_portal_context,
    health_portal_home_url,
)
from ..models import Child, ChildRiskReview
from ..risk_forms import (
    ChildRiskAdminDecisionForm,
    ChildRiskClinicalReviewForm,
    ChildRiskReviewForm,
)
from ..risk_ai_client import build_child_risk_assessment


RISK_ASSESSMENT_TOKEN_SALT = 'children.child-risk-assessment'
RISK_ASSESSMENT_TOKEN_MAX_AGE = 60 * 60


def _notify_admins_of_pending_review(review, *, missing_priority_doctor=False):
    User = get_user_model()
    administrators = User.objects.filter(is_active=True).filter(
        Q(is_superuser=True)
        | Q(account_profile__role=AccountProfile.ROLE_ADMIN)
    ).distinct()
    body = (
        'A priority assessment has no available assigned or covering doctor account. '
        'Arrange doctor coverage and review the saved evidence.'
        if missing_priority_doctor
        else 'A staff recommendation is ready. Sign in to review the saved assessment and record an administrator decision.'
    )
    notify_users(
        administrators,
        'Child wellbeing review awaiting approval',
        body,
        reverse('child_risk_admin_review', kwargs={'review_id': review.pk}),
        send_email=False,
    )


def _notify_submitter_of_decision(review, decision):
    recipient = review.reviewer
    if not recipient or not recipient.is_active:
        return

    outcome = 'approved' if decision == 'approve' else 'rejected'
    notify_users(
        [recipient],
        'Administrator reviewed your child wellbeing recommendation',
        f'An administrator {outcome} your recommendation. Open the assessment to review the decision and notes.',
        reverse('child_risk_assessment', kwargs={'pk': review.child_id}),
        send_email=False,
    )


def _notify_submitter_of_clinical_follow_up(review, doctor):
    recipient = review.reviewer
    if (
        not recipient
        or not recipient.is_active
        or recipient.pk == doctor.pk
    ):
        return

    notify_users(
        [recipient],
        'Assigned doctor recorded a clinical follow-up decision',
        'The doctor reviewed the submitted assessment. Open it to see the follow-up decision.',
        reverse('child_risk_assessment', kwargs={'pk': review.child_id}),
        send_email=False,
    )


def _assigned_doctor_users(child):
    User = get_user_model()
    today = timezone.localdate()
    assigned_doctors = StaffMember.objects.filter(
        Q(pk__in=child.doctors.values('pk'))
        | Q(pk=child.primary_doctor_id),
        position__icontains='doctor',
        employment_status='active',
        user__is_active=True,
        user__account_profile__role=AccountProfile.ROLE_STAFF,
    ).select_related('user').distinct()
    assigned_doctor_ids = {
        doctor.user_id
        for doctor in assigned_doctors
        if doctor.user_id and not is_staff_unavailable(doctor, today)
    }
    covering_doctors = StaffCoverage.objects.filter(
        child=child,
        role=StaffCoverage.ROLE_DOCTOR,
        status=StaffCoverage.STATUS_ASSIGNED,
        start_date__lte=today,
        end_date__gte=today,
        cover_staff__position__icontains='doctor',
        cover_staff__employment_status='active',
        cover_staff__user__is_active=True,
        cover_staff__user__account_profile__role=AccountProfile.ROLE_STAFF,
    ).filter(
        Q(leave_request__status='approved')
        | Q(staff_attendance__status='leave')
    ).select_related('cover_staff__user')
    covering_doctor_ids = {
        coverage.cover_staff.user_id
        for coverage in covering_doctors
        if coverage.cover_staff.user_id
        and not is_staff_unavailable(coverage.cover_staff, today)
    }
    recipient_ids = set(assigned_doctor_ids) | set(covering_doctor_ids)
    return User.objects.filter(pk__in=recipient_ids, is_active=True)


def _notify_assigned_doctors_of_high_assessment(review):
    doctors = list(_assigned_doctor_users(review.child))
    if not doctors:
        return 0

    notify_users(
        doctors,
        'AI suggested priority review for an assigned child',
        'An experimental AI assessment was submitted with a Priority review suggestion. Review the saved source evidence; this is not a diagnosis or an emergency alert.',
        reverse('child_risk_clinical_review', kwargs={'review_id': review.pk}),
        send_email=False,
    )
    return len(doctors)


@login_required(login_url='admin_login')
def child_risk_scoring_list(request):
    children, viewer_role = health_children_for_user(request.user)
    if not viewer_role:
        messages.error(request, 'Access denied.')
        return redirect(health_portal_home_url(request.user))

    search = request.GET.get('search', '').strip()[:100]
    children = children.order_by('-created_at', '-pk')
    if search:
        children = children.filter(
            Q(child_id__icontains=search)
            | Q(full_name__icontains=search)
        )
    children = children.annotate(
        pending_review_count=Count(
            'risk_reviews',
            filter=Q(risk_reviews__approval_status=ChildRiskReview.APPROVAL_STATUS_PENDING),
        ),
    )

    record_audit_log(
        request,
        'VIEW',
        'Child Risk Scoring',
        details='Viewed child risk assessment list',
    )
    page_obj, filter_query = paginate_queryset(request, children)
    context = {
        'children': page_obj.object_list,
        'page_obj': page_obj,
        'filter_query': filter_query,
        'search': search,
        'viewer_role': viewer_role,
        'pending_count': ChildRiskReview.objects.filter(
            approval_status=ChildRiskReview.APPROVAL_STATUS_PENDING,
        ).count() if viewer_role == 'admin' else 0,
    }
    context.update(health_portal_context(request, viewer_role))
    return render(request, 'children/child_risk_scoring_list.html', context)


@login_required(login_url='admin_login')
def child_risk_assessment(request, pk):
    child = get_object_or_404(Child, pk=pk)
    allowed, viewer_role = can_access_child_health(request.user, child)
    if not allowed:
        messages.error(
            request,
            'This assessment is only available to the administrator and assigned doctor or caretaker.',
        )
        return redirect(health_portal_home_url(request.user))

    can_submit_recommendation = viewer_role in {'doctor', 'caretaker'}
    if request.method == 'POST' and not can_submit_recommendation:
        messages.error(request, 'Only an assigned doctor or caretaker can submit a staff recommendation.')
        return redirect('child_risk_assessment', pk=child.pk)

    assessment_token = ''
    if request.method == 'POST':
        try:
            token_payload = signing.loads(
                request.POST.get('assessment_token', ''),
                salt=RISK_ASSESSMENT_TOKEN_SALT,
                max_age=RISK_ASSESSMENT_TOKEN_MAX_AGE,
            )
        except signing.BadSignature:
            messages.error(request, 'This assessment expired or is invalid. Reopen it and review the current evidence before submitting.')
            return redirect('child_risk_assessment', pk=child.pk)
        if (
            not isinstance(token_payload, dict)
            or token_payload.get('child_pk') != child.pk
            or not isinstance(token_payload.get('assessment'), dict)
            or not token_payload['assessment'].get('can_score')
            or not isinstance(token_payload['assessment'].get('evidence_snapshot'), dict)
        ):
            messages.error(request, 'This assessment is invalid. Reopen it and review the current evidence before submitting.')
            return redirect('child_risk_assessment', pk=child.pk)
        assessment = token_payload['assessment']
        assessment_token = request.POST.get('assessment_token', '')
    else:
        assessment = build_child_risk_assessment(child)
        if assessment['can_score'] and can_submit_recommendation:
            assessment_token = signing.dumps(
                {'child_pk': child.pk, 'assessment': assessment},
                salt=RISK_ASSESSMENT_TOKEN_SALT,
                compress=True,
            )

    review_form = None
    if request.method == 'POST':
        if not assessment['can_score']:
            messages.error(request, assessment['assessment_note'])
        else:
            review_form = ChildRiskReviewForm(
                request.POST,
                suggested_level=assessment['risk_level'],
            )
            if review_form.is_valid():
                recommended_level = review_form.cleaned_data['recommended_level']
                is_override = recommended_level != assessment['risk_level']
                review = ChildRiskReview.objects.create(
                    child=child,
                    reviewer=request.user,
                    score=assessment['score'],
                    suggested_level=assessment['risk_level'],
                    staff_recommended_level=recommended_level,
                    final_level=None,
                    approval_status=ChildRiskReview.APPROVAL_STATUS_PENDING,
                    override_reason=(
                        review_form.cleaned_data['override_reason'].strip()
                        if is_override else ''
                    ),
                    reviewer_notes=review_form.cleaned_data['reviewer_notes'].strip(),
                    evidence_snapshot=assessment['evidence_snapshot'],
                )
                notified_doctors = 0
                if assessment['risk_level'] == 'high':
                    notified_doctors = _notify_assigned_doctors_of_high_assessment(review)
                    if notified_doctors:
                        review.doctor_alert_sent_at = timezone.now()
                        review.doctor_alert_recipient_count = notified_doctors
                        review.save(update_fields=[
                            'doctor_alert_sent_at',
                            'doctor_alert_recipient_count',
                        ])
                _notify_admins_of_pending_review(
                    review,
                    missing_priority_doctor=(
                        assessment['risk_level'] == 'high' and not notified_doctors
                    ),
                )
                record_audit_log(
                    request,
                    'SUBMIT',
                    'Child Risk Scoring',
                    record_id=child.child_id,
                    details=(
                        f'Submitted pending review {review.pk}: staff recommended '
                        f'{recommended_level} for AI-suggested {assessment["risk_level"]}'
                    ),
                )
                if assessment['risk_level'] == 'high' and notified_doctors:
                    messages.success(request, 'Recommendation submitted. The administrator was notified, and the assigned doctor was alerted to review the evidence.')
                elif assessment['risk_level'] == 'high':
                    messages.warning(request, 'Recommendation submitted and the administrator was notified. No available assigned or covering doctor account could open the priority review; the administrator was asked to arrange doctor coverage.')
                else:
                    messages.success(request, 'Recommendation submitted. It is pending administrator approval.')
                return redirect('child_risk_assessment', pk=child.pk)
    elif assessment['can_score'] and can_submit_recommendation:
        review_form = ChildRiskReviewForm(
            suggested_level=assessment['risk_level'],
            initial={'recommended_level': assessment['risk_level']},
        )

    record_audit_log(
        request,
        'VIEW',
        'Child Risk Scoring',
        record_id=child.child_id,
        details='Viewed child risk assessment',
    )
    context = {
        'child': child,
        'assessment': assessment,
        'assessment_token': assessment_token,
        'review_form': review_form,
        'recent_reviews': child.risk_reviews.select_related(
            'reviewer',
            'admin_reviewer',
            'clinical_reviewer',
        )[:10],
        'viewer_role': viewer_role,
        'can_submit_recommendation': can_submit_recommendation,
        'risk_list_url': reverse('child_risk_scoring_list'),
        'pending_admin_url': reverse('child_risk_pending_reviews') if viewer_role == 'admin' else None,
    }
    context.update(health_portal_context(request, viewer_role))
    return render(request, 'children/child_risk_assessment.html', context)


@login_required(login_url='admin_login')
def child_risk_pending_reviews(request):
    if not is_admin_user(request.user):
        messages.error(request, 'Only administrators can review pending recommendations.')
        return redirect(health_portal_home_url(request.user))

    reviews = ChildRiskReview.objects.filter(
        approval_status=ChildRiskReview.APPROVAL_STATUS_PENDING,
    ).select_related('child', 'reviewer').order_by('-created_at', '-pk')
    page_obj, filter_query = paginate_queryset(request, reviews)
    record_audit_log(
        request,
        'VIEW',
        'Child Risk Scoring',
        details='Viewed pending child risk recommendations',
    )
    return render(request, 'children/child_risk_pending_reviews.html', {
        'page_obj': page_obj,
        'filter_query': filter_query,
        'pending_count': page_obj.paginator.count,
    })


@login_required(login_url='admin_login')
def child_risk_admin_review(request, review_id):
    if not is_admin_user(request.user):
        messages.error(request, 'Only administrators can approve or reject recommendations.')
        return redirect(health_portal_home_url(request.user))

    review = get_object_or_404(
        ChildRiskReview.objects.select_related('child', 'reviewer', 'admin_reviewer'),
        pk=review_id,
    )
    if review.approval_status != ChildRiskReview.APPROVAL_STATUS_PENDING:
        messages.info(request, 'This recommendation has already received an administrator decision.')
        return redirect('child_risk_pending_reviews')

    form = ChildRiskAdminDecisionForm(
        request.POST or None,
        staff_recommended_level=review.staff_recommended_level,
        initial={
            'decision': 'approve',
            'final_level': review.staff_recommended_level,
        },
    )
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            locked_review = get_object_or_404(
                ChildRiskReview.objects.select_for_update(),
                pk=review.pk,
            )
            if locked_review.approval_status != ChildRiskReview.APPROVAL_STATUS_PENDING:
                messages.info(request, 'Another administrator has already decided this recommendation.')
                return redirect('child_risk_pending_reviews')

            decision = form.cleaned_data['decision']
            locked_review.admin_reviewer = request.user
            locked_review.admin_reviewed_at = timezone.now()
            locked_review.admin_reason = form.cleaned_data['admin_reason'].strip()
            locked_review.admin_notes = form.cleaned_data['admin_notes'].strip()
            if decision == 'approve':
                locked_review.approval_status = ChildRiskReview.APPROVAL_STATUS_APPROVED
                locked_review.final_level = form.cleaned_data['final_level']
                action = 'APPROVE'
                decision_summary = f'Approved final level {locked_review.final_level}'
            else:
                locked_review.approval_status = ChildRiskReview.APPROVAL_STATUS_REJECTED
                locked_review.final_level = None
                action = 'REJECT'
                decision_summary = 'Rejected staff recommendation'
            locked_review.save(update_fields=[
                'admin_reviewer',
                'admin_reviewed_at',
                'admin_reason',
                'admin_notes',
                'approval_status',
                'final_level',
            ])

        _notify_submitter_of_decision(review, decision)
        record_audit_log(
            request,
            action,
            'Child Risk Scoring',
            record_id=review.child.child_id,
            details=f'{decision_summary} for pending review {review.pk}',
        )
        messages.success(request, f'Administrator decision recorded: {decision_summary.lower()}.')
        return redirect('child_risk_pending_reviews')

    record_audit_log(
        request,
        'VIEW',
        'Child Risk Scoring',
        record_id=review.child.child_id,
        details=f'Viewed pending recommendation {review.pk} for administrator decision',
    )
    return render(request, 'children/child_risk_admin_review.html', {
        'review': review,
        'form': form,
        'snapshot': review.evidence_snapshot or {},
    })


@login_required(login_url='admin_login')
def child_risk_clinical_review(request, review_id):
    assigned_children, viewer_role = health_children_for_user(request.user)
    if viewer_role != 'doctor':
        messages.error(request, 'Only assigned doctors can record clinical follow-up for these assessments.')
        return redirect(health_portal_home_url(request.user))

    review = get_object_or_404(
        ChildRiskReview.objects.select_related(
            'child',
            'reviewer',
            'clinical_reviewer',
        ).filter(
            child__in=assigned_children,
            suggested_level='high',
            evidence_snapshot__algorithm='RandomForestClassifier',
        ),
        pk=review_id,
    )

    form = ChildRiskClinicalReviewForm(
        request.POST or None,
        initial={
            'clinical_follow_up': review.clinical_follow_up,
            'clinical_review_notes': review.clinical_review_notes,
        },
    )
    if request.method == 'POST' and form.is_valid():
        was_reviewed = review.clinical_reviewed_at is not None
        review.clinical_reviewer = request.user
        review.clinical_reviewed_at = timezone.now()
        review.clinical_follow_up = form.cleaned_data['clinical_follow_up'].strip()
        review.clinical_review_notes = form.cleaned_data['clinical_review_notes'].strip()
        review.save(update_fields=[
            'clinical_reviewer',
            'clinical_reviewed_at',
            'clinical_follow_up',
            'clinical_review_notes',
        ])
        if not was_reviewed:
            _notify_submitter_of_clinical_follow_up(review, request.user)
        record_audit_log(
            request,
            'CLINICAL_REVIEW_UPDATE' if was_reviewed else 'CLINICAL_REVIEW',
            'Child Risk Scoring',
            record_id=review.child.child_id,
            details=f'Recorded clinical follow-up for submitted assessment {review.pk}',
        )
        messages.success(request, 'Your clinical follow-up decision has been recorded separately from the administrator’s review-level decision.')
        return redirect('child_risk_clinical_review', review_id=review.pk)

    record_audit_log(
        request,
        'VIEW',
        'Child Risk Scoring',
        record_id=review.child.child_id,
        details=f'Viewed high-priority assessment {review.pk} for clinical review',
    )
    context = {
        'review': review,
        'snapshot': review.evidence_snapshot or {},
        'form': form,
        'viewer_role': viewer_role,
    }
    context.update(health_portal_context(request, viewer_role))
    return render(request, 'children/child_risk_clinical_review.html', context)
