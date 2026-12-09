from datetime import timedelta

from django.db.models import Prefetch, Sum
from django.urls import reverse
from django.utils import timezone

from core.dashboard import badge, format_money
from core.pagination import paginate_queryset
from payments.models import Payment

from .models import Donation


def donations_section(request):
    rows = []
    donations = Donation.objects.order_by(
        '-donated_at',
        '-created_at',
        '-pk',
    ).prefetch_related(Prefetch(
        'payment_transactions',
        queryset=Payment.objects.filter(status=Payment.STATUS_PAID).order_by('-paid_at', '-created_at'),
        to_attr='paid_receipt_payments',
    ))
    page_obj, filter_query = paginate_queryset(request, donations)
    for donation in page_obj.object_list:
        paid_payment = donation.paid_receipt_payments[0] if donation.paid_receipt_payments else None
        rows.append({
            'view_url': reverse('donation_detail', args=[donation.pk]),
            'receipt_url': reverse('payment_receipt_download', args=[paid_payment.pk]) if paid_payment else '',
            'cells': [
                donation.donor_name,
                donation.get_donor_type_display(),
                format_money(donation.amount),
                donation.get_donation_type_display(),
                donation.payment_method,
                donation.transaction_id,
                donation.donated_at,
                donation.allocated_to,
                (
                    f'KC-{paid_payment.reference.hex.upper()}'
                    if paid_payment else donation.receipt_number or '—'
                ),
                badge(donation.get_status_display(), 'success' if donation.status == 'completed' else 'warning'),
            ],
        })

    return {
        'id': 'donations',
        'title': 'Donations Management',
        'icon': 'bi bi-gift',
        'action_label': 'Record Donation',
        'action_url': reverse('donation_create'),
        'empty_message': 'No donations found. Add a donation from the Donations module.',
        'headings': ['Donor Name', 'Donor Type', 'Amount', 'Donation Type', 'Payment Method', 'Transaction ID', 'Date', 'Allocated To', 'Receipt #', 'Status'],
        'hide_edit': True,
        'hide_delete': True,
        'rows': rows,
        'page_obj': page_obj,
        'filter_query': filter_query,
    }


def stats():
    today = timezone.localdate()
    start_date = today - timedelta(days=29)
    total = Donation.objects.filter(
        status='completed',
        donated_at__range=(start_date, today),
    ).aggregate(total=Sum('amount'))['total'] or 0
    return {'last_30_days_donations': total}
