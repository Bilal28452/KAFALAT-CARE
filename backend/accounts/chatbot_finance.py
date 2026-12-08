"""Role-scoped donation summary requests for the portal chatbot."""
import re

from django.urls import reverse

from accounts.models import AccountProfile


DONATION_SUMMARY_QUERY = re.compile(
    r"\b(donat(?:ion|ions|ed)?|contribution|contributions)\b.*\b(total|summary|summar(?:y|ize)|sum|pdf|report)\b|"
    r"\b(total|summary|summar(?:y|ize)|sum|pdf|report)\b.*\b(donat(?:ion|ions|ed)?|contribution|contributions)\b",
    re.IGNORECASE,
)


def is_donation_summary_query(message):
    return bool(DONATION_SUMMARY_QUERY.search(message))


def donation_summary_reply(request):
    """Give role-scoped navigation without returning financial data in chat."""
    profile = AccountProfile.objects.filter(user=request.user).only("role").first() if request.user.is_authenticated else None
    role = AccountProfile.ROLE_ADMIN if request.user.is_superuser else profile.role if profile else None
    if role == AccountProfile.ROLE_ADMIN:
        return {
            "reply": "I can't display donation totals or transactions in chat. Open Donations or Payment History; use Reports for a summary.",
            "local": True,
        }
    if role == AccountProfile.ROLE_DONOR:
        return {
            "reply": "I can't display donation or receipt details in chat. Open My Donations or Receipts in your donor portal.",
            "local": True,
        }
    if role == AccountProfile.ROLE_SPONSOR:
        return {
            "reply": "I can't display payment details in chat. Open Payments in your sponsor portal to review your own payment history.",
            "local": True,
        }
    return {
        "reply": "I can't provide financial records in chat. Sign in to your account and use the sections available to your role.",
        "local": True,
    }


def donation_summary_pdf(request):
    """Generate a PDF within the authenticated user's donation scope."""
    from django.http import HttpResponseForbidden
    from django.utils import timezone
    from donations.models import Donation
    from reports.exports import export_pdf
    from reports.services import ReportColumn, ReportData

    profile = AccountProfile.objects.filter(user=request.user).only("role").first() if request.user.is_authenticated else None
    role = AccountProfile.ROLE_ADMIN if request.user.is_superuser else profile.role if profile else None
    if role not in {AccountProfile.ROLE_ADMIN, AccountProfile.ROLE_DONOR}:
        return HttpResponseForbidden("Donation summaries are not available for this portal role.")

    donations = Donation.objects.all()
    if role == AccountProfile.ROLE_DONOR:
        donations = donations.filter(donor=request.user)
    donations = donations.order_by("-donated_at", "-created_at")
    rows = [{
        "date": item.donated_at,
        "donor": item.donor_name if role == AccountProfile.ROLE_ADMIN else "Your donation",
        "type": item.get_donation_type_display(),
        "status": item.get_status_display(),
        "amount": f"PKR {item.amount:,.2f}",
        "reference": item.receipt_number or f"DON-{item.pk}",
    } for item in donations]
    groups = {row["status"]: row for row in donations.values("status").annotate(total=Sum("amount"), count=Count("pk"))}
    summary = []
    for status in ("completed", "pending", "failed"):
        group = groups.get(status, {})
        summary.append({
            "label": f"{status.title()} donations",
            "value": f"PKR {(group.get('total') or Decimal('0.00')):,.2f} ({group.get('count', 0):,} records)",
        })
    generated = timezone.localtime()
    report = ReportData(
        title="Donation Summary",
        columns=tuple(ReportColumn(key, label) for key, label in (
            ("date", "Date"), ("donor", "Donor"), ("type", "Donation type"),
            ("status", "Status"), ("amount", "Amount"), ("reference", "Receipt / reference"),
        )),
        rows=rows,
        summary=summary,
        filter_description="All-time donation totals; completed, pending, and failed are shown separately.",
    )
    from accounts.dashboard import record_audit_log
    record_audit_log(request, "DOWNLOAD", "Donation Summary", details="Downloaded role-scoped donation summary PDF")
    return export_pdf(report, f"kafalatcare-donation-summary-{generated:%Y%m%d-%H%M%S}.pdf", generated)
