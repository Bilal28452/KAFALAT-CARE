import calendar
from decimal import Decimal
from datetime import date

from django.db import IntegrityError, transaction
from django.utils import timezone

from sponsorships.models import ChildNeedsContribution

from .models import Payment


def _add_calendar_month(day):
    month = day.month % 12 + 1
    year = day.year + (day.month // 12)
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def sponsorship_next_payment_due_date(sponsorship):
    if sponsorship.next_payment_date:
        return sponsorship.next_payment_date

    last_payment = Payment.objects.filter(
        sponsorship=sponsorship,
        status=Payment.STATUS_PAID,
    ).order_by('-paid_at', '-created_at').first()
    last_paid_date = sponsorship.last_payment_date
    if last_payment and last_payment.paid_at:
        last_paid_date = timezone.localtime(last_payment.paid_at).date()
    if last_paid_date:
        return _add_calendar_month(last_paid_date)
    return None


def get_or_create_donation_payment(donation):
    if donation.status == 'completed' or Payment.objects.filter(
        donation=donation,
        status=Payment.STATUS_PAID,
    ).exists():
        raise ValueError('This donation has already been paid.')
    if donation.amount < Decimal('100.00'):
        raise ValueError('The minimum online donation is PKR 100.')
    with transaction.atomic():
        donation.status = 'pending'
        donation.payment_method = 'Safepay'
        donation.save(update_fields=['status', 'payment_method'])
        payment, _ = Payment.objects.get_or_create(
            donation=donation,
            status=Payment.STATUS_PENDING,
            defaults={
                'initiated_by': donation.donor,
                'purpose': Payment.PURPOSE_DONATION,
                'amount': donation.amount,
                'currency': 'PKR',
            },
        )
        if payment.amount != donation.amount:
            raise ValueError('The pending checkout amount differs from this donation; contact support.')
    return payment


def get_or_create_sponsorship_payment(sponsorship):
    if sponsorship.status != 'active':
        raise ValueError('Only an approved, active sponsorship can be paid.')
    amount = Decimal(sponsorship.monthly_amount)
    if amount <= 0:
        raise ValueError('The sponsorship amount must be greater than zero.')
    if has_verified_sponsorship_payment(sponsorship):
        due_date = sponsorship_next_payment_due_date(sponsorship)
        if due_date and timezone.localdate() < due_date:
            raise ValueError(
                f'Your next sponsorship installment is due on {due_date:%b %d, %Y}.'
            )
    try:
        with transaction.atomic():
            payment, _ = Payment.objects.get_or_create(
                sponsorship=sponsorship,
                status=Payment.STATUS_PENDING,
                defaults={
                    'initiated_by': sponsorship.sponsor,
                    'purpose': Payment.PURPOSE_SPONSORSHIP,
                    'amount': amount,
                    'currency': 'PKR',
                },
            )
            if payment.amount != amount:
                raise ValueError('The pending checkout amount differs from this sponsorship; contact support.')
    except IntegrityError:
        payment = Payment.objects.get(
            sponsorship=sponsorship,
            status=Payment.STATUS_PENDING,
        )
    return payment


def get_or_create_child_needs_payment(contribution):
    sponsorship = contribution.sponsorship
    if sponsorship.status != 'active' or not has_verified_sponsorship_payment(sponsorship):
        raise ValueError('A verified active sponsorship is required for this contribution.')
    if contribution.amount < Decimal('100.00'):
        raise ValueError('The minimum online contribution is PKR 100.')
    if contribution.status == ChildNeedsContribution.STATUS_PAID or Payment.objects.filter(
        child_contribution=contribution,
        status=Payment.STATUS_PAID,
    ).exists():
        raise ValueError('This child-needs contribution has already been paid.')

    try:
        with transaction.atomic():
            payment = Payment.objects.filter(
                child_contribution=contribution,
                status=Payment.STATUS_PENDING,
            ).first()
            if payment is None:
                payment = Payment.objects.create(
                    initiated_by=sponsorship.sponsor,
                    child_contribution=contribution,
                    purpose=Payment.PURPOSE_CHILD_NEEDS,
                    amount=contribution.amount,
                    currency='PKR',
                )
            contribution.status = ChildNeedsContribution.STATUS_PENDING
            contribution.save(update_fields=['status', 'updated_at'])
    except IntegrityError:
        payment = Payment.objects.get(
            child_contribution=contribution,
            status=Payment.STATUS_PENDING,
        )
        ChildNeedsContribution.objects.filter(pk=contribution.pk).exclude(
            status=ChildNeedsContribution.STATUS_PAID,
        ).update(status=ChildNeedsContribution.STATUS_PENDING)
    return payment


def has_verified_sponsorship_payment(sponsorship):
    return Payment.objects.filter(
        sponsorship_id=sponsorship.pk,
        status=Payment.STATUS_PAID,
    ).exists()
