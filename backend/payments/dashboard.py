from datetime import timedelta

from django.db.models import Sum
from django.utils import timezone

from .models import Payment


def stats():
    today = timezone.localdate()
    start_date = today - timedelta(days=29)
    total = Payment.objects.filter(
        purpose=Payment.PURPOSE_SPONSORSHIP,
        status=Payment.STATUS_PAID,
        paid_at__date__range=(start_date, today),
    ).aggregate(total=Sum('amount'))['total'] or 0
    return {'last_30_days_sponsorship_payments': total}
