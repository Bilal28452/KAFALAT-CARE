import hashlib
import hmac
import json
import logging
from decimal import Decimal, InvalidOperation
from uuid import UUID
from urllib.parse import urlencode, urlsplit

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.db import transaction
from django.db.models import Q
from django.http import Http404, HttpResponse, HttpResponseBadRequest, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from accounts.dashboard import record_audit_log
from accounts.models import AccountProfile
from core.pagination import paginate_queryset
from accounts.views import is_admin_user
from accounts.views.nav_views import get_dashboard_nav_items
from donations.models import Donation
from sponsorships.models import Sponsorship

from .gateway import (
    SafepayConfigurationError,
    SafepayError,
    create_checkout_url,
    fetch_payment_tracker,
)
from .models import Payment, PaymentWebhookEvent
from .services import get_or_create_donation_payment, get_or_create_sponsorship_payment
from .services import (
    get_or_create_child_needs_payment,
    has_verified_sponsorship_payment,
    sponsorship_next_payment_due_date,
)
from sponsorships.forms import ChildNeedsContributionForm
from sponsorships.models import ChildNeedsContribution


logger = logging.getLogger(__name__)
PAYMENT_RETURN_SALT = 'payments.signed_return'
PAYMENT_RETURN_MAX_AGE = 60 * 60 * 24


def _admin_payment_history(request, purpose):
    if not is_admin_user(request.user):
        messages.error(request, 'Only admin accounts can access payment history.')
        return redirect('index')

    if purpose == Payment.PURPOSE_SPONSORSHIP:
        payments = Payment.objects.filter(
            Q(purpose=purpose)
            | Q(purpose=Payment.PURPOSE_CHILD_NEEDS)
        )
    else:
        payments = Payment.objects.filter(purpose=purpose)
    payments = payments.select_related(
        'initiated_by',
        'donation',
        'sponsorship',
        'child_contribution__sponsorship',
    )

    search_query = request.GET.get('q', '').strip()
    if search_query:
        search_filter = (
            Q(tracker_token__icontains=search_query)
            | Q(initiated_by__username__icontains=search_query)
            | Q(initiated_by__email__icontains=search_query)
            | Q(donation__donor_name__icontains=search_query)
            | Q(donation__transaction_id__icontains=search_query)
            | Q(sponsorship__sponsor_name__icontains=search_query)
            | Q(sponsorship__sponsor_code__icontains=search_query)
            | Q(child_contribution__title__icontains=search_query)
            | Q(child_contribution__sponsorship__sponsor_name__icontains=search_query)
            | Q(child_contribution__sponsorship__sponsor_code__icontains=search_query)
        )
        try:
            search_filter |= Q(reference=UUID(search_query))
        except (TypeError, ValueError, AttributeError):
            pass
        payments = payments.filter(search_filter)

    status_filter = request.GET.get('status', '').strip()
    valid_statuses = {value for value, _ in Payment.STATUS_CHOICES}
    if status_filter in valid_statuses:
        payments = payments.filter(status=status_filter)
    else:
        status_filter = ''

    payments = payments.order_by('-created_at', '-pk')
    page_obj, filter_query = paginate_queryset(request, payments)
    payment_history_label = 'Donations' if purpose == Payment.PURPOSE_DONATION else 'Sponsorships and Child Needs'
    payment_history_noun = 'donation' if purpose == Payment.PURPOSE_DONATION else 'sponsorship or child-needs contribution'
    history_url_name = (
        'admin_donation_payment_history'
        if purpose == Payment.PURPOSE_DONATION
        else 'admin_sponsorship_payment_history'
    )
    admin_name = request.user.get_full_name() or request.user.username or 'Admin'
    initials = ''.join(part[0] for part in admin_name.split()[:2]).upper() or 'AD'

    record_audit_log(
        request,
        action='VIEW',
        module='Payment History',
        details=f'Viewed {payment_history_label.lower()} payment history',
    )

    return render(request, 'payments/admin_payment_history.html', {
        'admin_name': admin_name,
        'admin_role': 'Administrator',
        'user_initials': initials[:2],
        'nav_items': get_dashboard_nav_items(request),
        'active_section': 'payment_history',
        'page_title': f'{payment_history_label} Payment History',
        'payment_history_label': payment_history_label,
        'payment_history_noun': payment_history_noun,
        'payment_history_title': f'{payment_history_label} Payment History',
        'history_url_name': history_url_name,
        'payments': page_obj,
        'page_obj': page_obj,
        'filter_query': filter_query,
        'search_query': search_query,
        'status_filter': status_filter,
        'status_choices': Payment.STATUS_CHOICES,
    })


@login_required(login_url='admin_login')
def admin_donation_payment_history(request):
    return _admin_payment_history(request, Payment.PURPOSE_DONATION)


@login_required(login_url='admin_login')
def admin_sponsorship_payment_history(request):
    return _admin_payment_history(request, Payment.PURPOSE_SPONSORSHIP)


@login_required(login_url='login')
@require_GET
def payment_receipt_download(request, payment_id):
    payment = get_object_or_404(
        Payment.objects.filter(status=Payment.STATUS_PAID).select_related(
            'donation',
            'sponsorship__child',
            'child_contribution__sponsorship__child',
        ),
        pk=payment_id,
    )
    profile = getattr(request.user, 'account_profile', None)
    is_own_donor_payment = bool(
        profile
        and profile.role == AccountProfile.ROLE_DONOR
        and payment.donation_id
        and payment.donation.donor_id == request.user.pk
    )
    is_own_sponsor_payment = bool(
        profile
        and profile.role == AccountProfile.ROLE_SPONSOR
        and (
            (payment.sponsorship_id and payment.sponsorship.sponsor_id == request.user.pk)
            or (
                payment.child_contribution_id
                and payment.child_contribution.sponsorship.sponsor_id == request.user.pk
            )
        )
    )
    is_admin_donation_receipt = bool(
        is_admin_user(request.user)
        and payment.donation_id
    )
    if not (is_own_donor_payment or is_own_sponsor_payment or is_admin_donation_receipt):
        raise Http404

    from .receipts import render_payment_receipt

    response = HttpResponse(render_payment_receipt(payment), content_type='application/pdf')
    response['Content-Disposition'] = (
        f'attachment; filename="KafalatCare-receipt-{payment.reference.hex[:12].upper()}.pdf"'
    )
    response['Cache-Control'] = 'private, no-store'
    response['X-Content-Type-Options'] = 'nosniff'
    return response


def checkout_redirect(request, payment, fallback_url):
    return_token = signing.dumps({
        'reference': str(payment.reference),
        'initiated_by_id': payment.initiated_by_id,
    }, salt=PAYMENT_RETURN_SALT)
    base_url = _checkout_return_origin(request)
    query = urlencode({
        'reference': str(payment.reference),
        'return_token': return_token,
    })
    success_url = f'{base_url}{reverse("payment_return")}?{query}'
    cancel_url = f'{base_url}{reverse("payment_cancel")}?{query}'
    try:
        checkout_url = create_checkout_url(payment, success_url, cancel_url)
    except (SafepayConfigurationError, SafepayError):
        logger.exception('Could not create Safepay checkout for payment %s.', payment.reference)
        messages.error(
            request,
            'Secure checkout is temporarily unavailable. Check the payment configuration and try again.',
        )
        return redirect(fallback_url)
    return redirect(checkout_url)


def _checkout_return_origin(request):
    host = request.get_host()
    configured_origin = urlsplit(settings.SITE_URL)
    if configured_origin.netloc.lower() == host.lower() and configured_origin.scheme in {'http', 'https'}:
        scheme = configured_origin.scheme
    else:
        forwarded_scheme = request.headers.get('X-Forwarded-Proto', '').split(',')[0].strip().lower()
        scheme = forwarded_scheme if forwarded_scheme in {'http', 'https'} else request.scheme
    return f'{scheme}://{host}'


@login_required(login_url='/accounts/admin_login/?role=donor')
@require_POST
def donation_checkout(request, donation_id):
    profile = getattr(request.user, 'account_profile', None)
    if not profile or profile.role != AccountProfile.ROLE_DONOR:
        return HttpResponse('Only donors can pay online donations.', status=403)
    donation = get_object_or_404(Donation, pk=donation_id, donor=request.user)
    try:
        payment = get_or_create_donation_payment(donation)
    except ValueError as error:
        messages.info(request, str(error))
        return redirect('donor_donation_detail', pk=donation.pk)
    return checkout_redirect(
        request,
        payment,
        reverse('donor_donation_detail', kwargs={'pk': donation.pk}),
    )


@login_required(login_url='sponsor_login')
@require_POST
def sponsorship_checkout(request, sponsorship_id):
    profile = getattr(request.user, 'account_profile', None)
    if not profile or profile.role != AccountProfile.ROLE_SPONSOR:
        return HttpResponse('Only sponsors can pay sponsorships.', status=403)
    sponsorship = get_object_or_404(
        Sponsorship,
        pk=sponsorship_id,
        sponsor=request.user,
    )
    try:
        payment = get_or_create_sponsorship_payment(sponsorship)
    except ValueError as error:
        messages.error(request, str(error))
        return redirect(f"{reverse('sponsor_dashboard')}?section=monthly_payments")
    fallback_url = f"{reverse('sponsor_dashboard')}?section=monthly_payments"
    return checkout_redirect(request, payment, fallback_url)


@login_required(login_url='sponsor_login')
@require_POST
def sponsor_child_needs_contribution_create(request, sponsorship_id):
    profile = getattr(request.user, 'account_profile', None)
    if not profile or profile.role != AccountProfile.ROLE_SPONSOR:
        return HttpResponse('Only sponsors can contribute to a child’s needs.', status=403)
    sponsorship = get_object_or_404(
        Sponsorship.objects.select_related('child'),
        pk=sponsorship_id,
        sponsor=request.user,
    )
    if sponsorship.status != 'active' or not has_verified_sponsorship_payment(sponsorship):
        messages.error(request, 'A verified active sponsorship is required before making an extra contribution.')
        return redirect(f"{reverse('sponsor_dashboard')}?section=additional_support")

    form = ChildNeedsContributionForm(request.POST)
    if not form.is_valid():
        messages.error(request, 'Please enter a purpose, details, and an amount of at least PKR 100.')
        return redirect(f"{reverse('sponsor_dashboard')}?section=additional_support")

    contribution = form.save(commit=False)
    contribution.sponsorship = sponsorship
    contribution.requested_by = request.user
    contribution.source = ChildNeedsContribution.SOURCE_SPONSOR
    contribution.status = ChildNeedsContribution.STATUS_REQUESTED
    contribution.save()
    try:
        payment = get_or_create_child_needs_payment(contribution)
    except ValueError as error:
        contribution.delete()
        messages.error(request, str(error))
        return redirect(f"{reverse('sponsor_dashboard')}?section=additional_support")
    return checkout_redirect(
        request,
        payment,
        f"{reverse('sponsor_dashboard')}?section=additional_support",
    )


@login_required(login_url='sponsor_login')
@require_POST
def sponsor_child_needs_contribution_checkout(request, contribution_id):
    profile = getattr(request.user, 'account_profile', None)
    if not profile or profile.role != AccountProfile.ROLE_SPONSOR:
        return HttpResponse('Only sponsors can pay child-needs contributions.', status=403)
    contribution = get_object_or_404(
        ChildNeedsContribution.objects.select_related('sponsorship__child'),
        pk=contribution_id,
        sponsorship__sponsor=request.user,
    )
    if contribution.status == ChildNeedsContribution.STATUS_PAID:
        messages.info(request, 'This child-needs contribution is already paid.')
        return redirect(f"{reverse('sponsor_dashboard')}?section=additional_support")
    try:
        payment = get_or_create_child_needs_payment(contribution)
    except ValueError as error:
        messages.error(request, str(error))
        return redirect(f"{reverse('sponsor_dashboard')}?section=additional_support")
    return checkout_redirect(
        request,
        payment,
        f"{reverse('sponsor_dashboard')}?section=additional_support",
    )


def _payment_for_return(request):
    reference = (
        request.GET.get('reference', '').strip()
        or request.GET.get('order_id', '').strip()
    )
    if reference:
        try:
            payment_reference = UUID(reference)
        except (TypeError, ValueError, AttributeError):
            payment_reference = None
        if payment_reference and request.user.is_authenticated:
            payment = Payment.objects.filter(
                reference=payment_reference,
                initiated_by=request.user,
            ).select_related('donation', 'sponsorship', 'child_contribution__sponsorship').first()
            if payment is not None:
                return payment

        return_token = request.GET.get('return_token', '').strip()
        if payment_reference and return_token:
            try:
                signed_data = signing.loads(
                    return_token,
                    salt=PAYMENT_RETURN_SALT,
                    max_age=PAYMENT_RETURN_MAX_AGE,
                )
            except signing.BadSignature:
                signed_data = None
            if (
                isinstance(signed_data, dict)
                and signed_data.get('reference') == str(payment_reference)
            ):
                payment = Payment.objects.filter(
                    reference=payment_reference,
                    initiated_by_id=signed_data.get('initiated_by_id'),
                ).select_related('donation', 'sponsorship', 'child_contribution__sponsorship').first()
                if payment is not None:
                    return payment

    tracker_token = (
        request.GET.get('tracker', '').strip()
        or request.GET.get('tracker_token', '').strip()
    )
    if tracker_token and request.user.is_authenticated:
        payment = Payment.objects.filter(
            tracker_token=tracker_token,
            initiated_by=request.user,
        ).select_related('donation', 'sponsorship', 'child_contribution__sponsorship').first()
        if payment is not None:
            return payment
    elif not reference and request.user.is_authenticated:
        pending_payments = list(Payment.objects.filter(
            initiated_by=request.user,
            status=Payment.STATUS_PENDING,
        ).exclude(
            tracker_token__isnull=True,
        ).select_related('donation', 'sponsorship', 'child_contribution__sponsorship')[:2])
        if len(pending_payments) == 1:
            return pending_payments[0]
    return None


def _payment_destination(payment, user):
    profile = getattr(user, 'account_profile', None)

    if payment.sponsorship_id:
        if profile and profile.role == AccountProfile.ROLE_SPONSOR:
            return f"{reverse('sponsor_dashboard')}?section=monthly_payments"

    if payment.child_contribution_id and profile and profile.role == AccountProfile.ROLE_SPONSOR:
        return f"{reverse('sponsor_dashboard')}?section=additional_support"

    if payment.donation_id and profile and profile.role == AccountProfile.ROLE_DONOR:
        return reverse('donor_donation_detail', kwargs={'pk': payment.donation_id})

    return reverse('index')


def _payment_return_token(payment):
    return signing.dumps({
        'reference': str(payment.reference),
        'initiated_by_id': payment.initiated_by_id,
    }, salt=PAYMENT_RETURN_SALT)


def _payment_return_path(payment, return_token=None):
    query = urlencode({
        'reference': str(payment.reference),
        'return_token': return_token or _payment_return_token(payment),
    })
    return f'{reverse("payment_return")}?{query}'


def _payment_result_context(request, payment, payment_returned, status_url=None):
    context = {
        'payment': payment,
        'payment_returned': payment_returned,
        'status_url': status_url,
    }
    profile = getattr(request.user, 'account_profile', None)
    payment_sponsor_id = None
    if payment and payment.sponsorship_id:
        payment_sponsor_id = payment.sponsorship.sponsor_id
    elif payment and payment.child_contribution_id:
        payment_sponsor_id = payment.child_contribution.sponsorship.sponsor_id
    if (
        request.user.is_authenticated
        and profile
        and profile.role == AccountProfile.ROLE_SPONSOR
        and (payment is None or payment_sponsor_id == request.user.pk)
    ):
        from accounts.views.sponsor_views import sponsor_dashboard_context

        context.update(sponsor_dashboard_context(request))
        context['is_sponsor_payment_result'] = True
        context['page_title'] = 'Payment Status'
        context['active_section'] = (
            'additional_support' if payment and payment.child_contribution_id else 'monthly_payments'
        )
        for nav_item in context['nav_items']:
            if nav_item.get('subitems'):
                nav_item['is_active'] = True
                for subitem in nav_item['subitems']:
                    subitem['active'] = subitem['id'] == context['active_section']
    return context


def _paid_payment_response(request, payment):
    profile = getattr(request.user, 'account_profile', None)
    sponsor_id = None
    if payment.sponsorship_id:
        sponsor_id = payment.sponsorship.sponsor_id
    elif payment.child_contribution_id:
        sponsor_id = payment.child_contribution.sponsorship.sponsor_id

    if (
        request.user.is_authenticated
        and sponsor_id == request.user.pk
        and profile
        and profile.role == AccountProfile.ROLE_SPONSOR
    ):
        if payment.sponsorship_id:
            due_date = sponsorship_next_payment_due_date(payment.sponsorship)
            due_message = (
                f' Your next monthly installment is due {due_date:%B %d, %Y}.'
                if due_date else ''
            )
            messages.success(
                request,
                f'Payment confirmed: PKR {payment.amount:,.2f}. Your sponsorship is up to date.{due_message}',
            )
        else:
            messages.success(
                request,
                f'Your PKR {payment.amount:,.2f} contribution was confirmed and added to your payment history.',
            )
        section = 'monthly_payments' if payment.sponsorship_id else 'additional_support'
        return redirect(f"{reverse('sponsor_dashboard')}?section={section}")

    if request.user.is_authenticated and payment.donation_id:
        return redirect(_payment_destination(payment, request.user))
    return render(request, 'payments/payment_result.html', _payment_result_context(
        request,
        payment,
        payment_returned=True,
    ))


def payment_return(request):
    payment = _payment_for_return(request)
    if payment is None:
        return render(
            request,
            'payments/payment_result.html',
            _payment_result_context(request, None, payment_returned=True),
            status=404,
        )
    payment = _reconcile_payment_from_safepay(payment)
    if payment.status == Payment.STATUS_PAID:
        return _paid_payment_response(request, payment)
    return_token = request.GET.get('return_token', '').strip() or _payment_return_token(payment)
    status_url = f'{reverse("payment_status")}?{urlencode({"reference": payment.reference, "return_token": return_token})}'
    return render(
        request,
        'payments/payment_result.html',
        _payment_result_context(request, payment, payment_returned=True, status_url=status_url),
    )


def payment_cancel(request):
    payment = _payment_for_return(request)
    if payment is None:
        return render(
            request,
            'payments/payment_result.html',
            _payment_result_context(request, None, payment_returned=False),
            status=404,
        )
    payment = _reconcile_payment_from_safepay(payment)
    if payment.status == Payment.STATUS_PAID:
        return _paid_payment_response(request, payment)
    return render(
        request,
        'payments/payment_result.html',
        _payment_result_context(request, payment, payment_returned=False),
    )


@require_GET
@never_cache
def payment_status(request):
    """Return the current server-verified status for the signed return token or payer."""
    payment = _payment_for_return(request)
    if payment is None:
        return JsonResponse({'error': 'Payment not found.'}, status=404)

    response = {'status': payment.status}
    if payment.status == Payment.STATUS_PAID:
        response['redirect_url'] = _payment_return_path(
            payment,
            request.GET.get('return_token', '').strip() or None,
        )
    return JsonResponse(response)


def _valid_webhook_signature(raw_body, signature):
    secret = settings.SAFEPAY_WEBHOOK_SECRET
    if not secret or not signature:
        return False
    expected = hmac.new(
        secret.encode('utf-8'),
        raw_body,
        hashlib.sha512,
    ).hexdigest()
    return hmac.compare_digest(expected, signature.strip())


def _mark_payment_paid(payment):
    payment.status = Payment.STATUS_PAID
    payment.paid_at = timezone.now()
    payment.save(update_fields=['status', 'paid_at', 'updated_at'])

    if payment.donation_id:
        donation = Donation.objects.select_for_update().get(pk=payment.donation_id)
        donation.status = 'completed'
        donation.payment_method = 'Safepay'
        donation.transaction_id = payment.tracker_token or ''
        donation.donated_at = timezone.localdate()
        donation.save(update_fields=[
            'status',
            'payment_method',
            'transaction_id',
            'donated_at',
        ])
    else:
        if payment.sponsorship_id:
            sponsorship = Sponsorship.objects.select_for_update().get(pk=payment.sponsorship_id)
            sponsorship.last_payment_date = timezone.localdate()
            sponsorship.payment_method = 'Safepay'
            update_fields = ['last_payment_date', 'payment_method']
            if sponsorship.status == 'active':
                from accounts.views.sponsor_views import add_calendar_month

                sponsorship.next_payment_date = add_calendar_month(timezone.localdate())
                update_fields.append('next_payment_date')
            sponsorship.save(update_fields=update_fields)
        else:
            contribution = ChildNeedsContribution.objects.select_for_update().get(
                pk=payment.child_contribution_id,
            )
            contribution.status = ChildNeedsContribution.STATUS_PAID
            contribution.paid_at = timezone.now()
            contribution.save(update_fields=['status', 'paid_at', 'updated_at'])


def _reconcile_payment_from_safepay(payment):
    if payment.status == Payment.STATUS_PAID or not payment.tracker_token:
        return payment

    try:
        tracker = fetch_payment_tracker(payment.tracker_token)
    except SafepayError:
        logger.warning(
            'Could not verify Safepay status for payment %s; it remains pending.',
            payment.reference,
        )
        return payment

    purchase_totals = tracker.get('purchase_totals')
    quote_amount = (
        purchase_totals.get('quote_amount')
        if isinstance(purchase_totals, dict)
        else None
    )
    if tracker.get('state') != 'TRACKER_ENDED':
        return payment
    if (
        tracker.get('token') != payment.tracker_token
        or not isinstance(quote_amount, dict)
        or quote_amount.get('currency') != payment.currency
    ):
        logger.warning(
            'Safepay tracker details do not match payment %s.',
            payment.reference,
        )
        return payment

    try:
        received_amount = Decimal(str(quote_amount['amount']))
    except (KeyError, InvalidOperation, TypeError, ValueError):
        return payment

    with transaction.atomic():
        current_payment = Payment.objects.select_for_update().get(pk=payment.pk)
        if (
            current_payment.status != Payment.STATUS_PAID
            and current_payment.tracker_token == payment.tracker_token
            and current_payment.currency == payment.currency
            and received_amount == current_payment.amount * 100
        ):
            _mark_payment_paid(current_payment)
        elif (
            current_payment.status != Payment.STATUS_PAID
            and received_amount != current_payment.amount * 100
        ):
            logger.warning(
                'Safepay amount does not match payment %s.',
                payment.reference,
            )
        return current_payment


def _apply_webhook_event(event_type, event_data):
    tracker_token = event_data.get('tracker')
    if not isinstance(tracker_token, str) or not tracker_token:
        raise ValueError('Webhook tracker is missing.')

    payment = Payment.objects.select_for_update().filter(tracker_token=tracker_token).first()
    if payment is None:
        raise LookupError('No local payment matches the webhook tracker.')

    if event_type == 'payment.succeeded':
        try:
            received_amount = Decimal(str(event_data['amount']))
        except (KeyError, InvalidOperation, TypeError, ValueError) as error:
            raise ValueError('Webhook payment amount is invalid.') from error
        expected_amount = payment.amount * 100
        if (
            received_amount != expected_amount
            or event_data.get('currency') != payment.currency
            or event_data.get('state') != 'TRACKER_ENDED'
        ):
            raise ValueError('Webhook payment details do not match the stored payment.')
        if payment.status != Payment.STATUS_PAID:
            _mark_payment_paid(payment)
    elif event_type == 'payment.failed' and payment.status != Payment.STATUS_PAID:
        payment.status = Payment.STATUS_FAILED
        payment.save(update_fields=['status', 'updated_at'])
        if payment.donation_id and not Payment.objects.filter(
            donation_id=payment.donation_id,
            status=Payment.STATUS_PAID,
        ).exists():
            Donation.objects.filter(pk=payment.donation_id).update(status='failed')
        if payment.child_contribution_id:
            ChildNeedsContribution.objects.filter(
                pk=payment.child_contribution_id,
            ).exclude(status=ChildNeedsContribution.STATUS_PAID).update(
                status=ChildNeedsContribution.STATUS_FAILED,
            )


@csrf_exempt
@require_POST
def safepay_webhook(request):
    signature = request.headers.get('X-SFPY-SIGNATURE', '')
    if not _valid_webhook_signature(request.body, signature):
        return HttpResponse('Invalid webhook signature.', status=400)

    try:
        payload = json.loads(request.body)
        event_token = payload['token']
        event_type = payload['type']
        event_data = payload.get('data', {})
        if not isinstance(event_token, str) or not isinstance(event_type, str):
            raise ValueError('Webhook event identity is invalid.')
        if not isinstance(event_data, dict):
            raise ValueError('Webhook data is invalid.')
    except (json.JSONDecodeError, KeyError, TypeError, ValueError):
        return HttpResponseBadRequest('Invalid webhook payload.')

    with transaction.atomic():
        webhook_event, created = PaymentWebhookEvent.objects.get_or_create(
            event_token=event_token,
            defaults={'event_type': event_type},
        )
        if not created:
            return HttpResponse('Webhook already received.', status=200)

        if event_type in {'payment.succeeded', 'payment.failed'}:
            try:
                _apply_webhook_event(event_type, event_data)
            except LookupError:
                webhook_event.delete()
                logger.warning('Safepay webhook references an unknown tracker.')
                return HttpResponse('Payment tracker not found.', status=404)
            except ValueError:
                webhook_event.delete()
                logger.warning('Safepay webhook has invalid payment details.')
                return HttpResponseBadRequest('Invalid payment event.')

        webhook_event.processed = True
        webhook_event.save(update_fields=['processed'])

    return HttpResponse('Webhook received.', status=200)
