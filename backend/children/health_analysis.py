import logging
import re

import requests
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from accounts.models import AccountProfile
from accounts.views import is_admin_user
from sponsorships.models import Notification
from sponsorships.notifications import notify_users
from staff_management.access import get_active_staff_member, is_caretaker, is_doctor, is_teacher
from staff_management.coverage import children_for_staff
from staff_management.models import StaffCoverage, StaffMember

from .models import Child


logger = logging.getLogger(__name__)


class HealthAnalysisUnavailable(Exception):
    pass


def can_access_child_health(user, child):
    if is_admin_user(user):
        return True, 'admin'

    staff_member = get_active_staff_member(user)
    if is_doctor(staff_member):
        allowed = children_for_staff(staff_member, StaffCoverage.ROLE_DOCTOR).filter(pk=child.pk).exists()
        return allowed, 'doctor'
    if is_caretaker(staff_member):
        allowed = children_for_staff(staff_member, StaffCoverage.ROLE_CARETAKER).filter(pk=child.pk).exists()
        return allowed, 'caretaker'
    return False, None


def health_children_for_user(user):
    """Return children this admin or active doctor/caretaker may review."""
    if is_admin_user(user):
        return Child.objects.all(), 'admin'

    staff_member = get_active_staff_member(user)
    if is_doctor(staff_member):
        return children_for_staff(staff_member, StaffCoverage.ROLE_DOCTOR), 'doctor'
    if is_caretaker(staff_member):
        return children_for_staff(staff_member, StaffCoverage.ROLE_CARETAKER), 'caretaker'
    return Child.objects.none(), None


def health_portal_context(request, viewer_role):
    """Use the signed-in staff member's own portal shell on health pages."""
    if viewer_role not in {'doctor', 'caretaker'}:
        return {}

    staff_member = get_active_staff_member(request.user)
    active_section = (
        'doctor_patients' if viewer_role == 'doctor'
        else 'caretaker_health_tracking'
    )
    from staff_management.views.staff_portal import staff_workspace_context

    return staff_workspace_context(request, staff_member, active_section)


def health_portal_home_url(user):
    """Send denied health requests back to the user's own workspace."""
    if is_admin_user(user):
        return 'dashboard'
    staff_member = get_active_staff_member(user)
    if is_doctor(staff_member):
        return 'doctor_dashboard'
    if is_caretaker(staff_member):
        return 'caretaker_dashboard'
    if is_teacher(staff_member):
        return 'teacher_dashboard'
    return 'index'


def analyze_child_health(child):
    records = list(child.health_records.order_by('last_checkup', 'pk'))
    if not records:
        raise HealthAnalysisUnavailable('Add a health record before analyzing patterns.')
    if not settings.AI_SERVICE_API_KEY:
        raise HealthAnalysisUnavailable('Health pattern analysis is not configured.')

    payload_records = []
    skipped_weights = 0
    for record in records:
        match = re.fullmatch(r'\s*(\d+(?:[.,]\d+)?)\s*(?:kg|kgs|kilograms?)?\s*', record.weight, re.IGNORECASE) if record.weight else None
        weight_kg = float(match.group(1).replace(',', '.')) if match else None
        if record.weight and weight_kg is None:
            skipped_weights += 1
        payload_records.append({
            'date': record.last_checkup.isoformat(),
            'weight_kg': weight_kg,
            'temperature_c': float(record.temperature_c) if record.temperature_c is not None else None,
            'symptoms': [
                symptom.strip()
                for symptom in re.split(r'[,;\n]+', record.symptoms)
                if symptom.strip()
            ],
        })

    try:
        response = requests.post(
            f'{settings.AI_SERVICE_URL.rstrip("/")}/health-pattern',
            json={'child_id': child.child_id, 'records': payload_records},
            headers={'X-API-Key': settings.AI_SERVICE_API_KEY},
            timeout=(3, 10),
        )
        response.raise_for_status()
        result = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise HealthAnalysisUnavailable('The AI service could not analyze the saved health records.') from exc

    if not isinstance(result, dict) or not isinstance(result.get('alerts'), list):
        raise HealthAnalysisUnavailable('The AI service returned an invalid response.')
    return result, skipped_weights


def notify_on_serious_health_result(child, result, record=None):
    serious_alerts = [alert for alert in result.get('alerts', []) if alert.get('severity') == 'high']
    priority_reasons = []
    if child.priority_level in {'high', 'urgent'}:
        priority_reasons.append(f'child priority marked {child.get_priority_level_display().lower()}')
    if record and record.priority_level in {'high', 'critical'}:
        priority_reasons.append(f'health record marked {record.get_priority_level_display().lower()} priority')
    if not serious_alerts and not priority_reasons:
        return 0

    User = get_user_model()
    recipient_ids = set(User.objects.filter(is_active=True).filter(
        Q(account_profile__role=AccountProfile.ROLE_ADMIN)
        | Q(is_superuser=True, account_profile__isnull=True)
    ).values_list('pk', flat=True))

    staff_members = StaffMember.objects.filter(
        Q(pk__in=child.doctors.values('pk'))
        | Q(pk=child.primary_doctor_id)
        | Q(pk__in=child.caretakers.values('pk')),
        employment_status='active',
        user__is_active=True,
        user__account_profile__role=AccountProfile.ROLE_STAFF,
    ).select_related('user')
    recipient_ids.update(staff_members.values_list('user_id', flat=True))
    today = timezone.localdate()
    covering_staff_user_ids = StaffCoverage.objects.filter(
        child=child,
        role__in=(StaffCoverage.ROLE_DOCTOR, StaffCoverage.ROLE_CARETAKER),
        status=StaffCoverage.STATUS_ASSIGNED,
        start_date__lte=today,
        end_date__gte=today,
        cover_staff__employment_status='active',
        cover_staff__user__is_active=True,
        cover_staff__user__account_profile__role=AccountProfile.ROLE_STAFF,
    ).filter(
        Q(leave_request__status='approved')
        | Q(staff_attendance__status='leave')
    ).values_list('cover_staff__user_id', flat=True)
    recipient_ids.update(covering_staff_user_ids)

    alert_codes = ', '.join(dict.fromkeys(alert.get('code', 'health concern') for alert in serious_alerts))
    reasons = priority_reasons + ([f'AI flagged {alert_codes}'] if alert_codes else [])
    title = f'High-priority health alert: {child.child_id}'
    record_date = (
        result.get('latest_record_date')
        or (record.last_checkup.isoformat() if record else '')
    )
    body = (
        f'{child.full_name}: {"; ".join(reasons)}.'
        f'{f" Records through {record_date}." if record_date else ""} '
        "Please review the child's health timeline and arrange a doctor assessment."
    )
    url = reverse('child_health_timeline', kwargs={'pk': child.pk})
    new_recipients = [
        recipient for recipient in User.objects.filter(pk__in=recipient_ids, is_active=True)
        if not Notification.objects.filter(
            recipient=recipient,
            title=title,
            body=body,
            url=url,
        ).exists()
    ]
    notify_users(new_recipients, title, body, url, send_email=False)
    return len(new_recipients)


def analyze_and_notify_if_serious(child, record=None):
    try:
        result, _ = analyze_child_health(child)
    except HealthAnalysisUnavailable:
        logger.info('Automatic health analysis was unavailable for child %s.', child.pk, exc_info=True)
        notify_on_serious_health_result(child, {'alerts': []}, record=record)
    except Exception:
        logger.exception('Automatic health analysis failed for child %s.', child.pk)
        notify_on_serious_health_result(child, {'alerts': []}, record=record)
        return None
    notify_on_serious_health_result(child, result, record=record)
    return result
