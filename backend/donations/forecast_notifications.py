from django.contrib.auth import get_user_model
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from accounts.models import AccountProfile
from sponsorships.models import Notification
from sponsorships.notifications import notify_users


def forecast_alerts(forecast):
    """Return actionable warning cards for an eligible real-data forecast."""
    if (
        forecast.get('error')
        or forecast.get('mode') != 'real'
    ):
        return []

    alerts = []
    if not forecast.get('forecast_available'):
        alerts.append({
            'code': 'insufficient-history',
            'title': 'Real donation history is not enough yet',
            'tone': 'info',
            'icon': 'bi bi-database-exclamation',
            'body': (
                'There is not enough recent completed-donation history for a real-data '
                'forecast. Continue recording donations; the model will become available '
                'after the history threshold is met.'
            ),
        })
        return alerts

    if forecast.get('confidence') == 'low':
        alerts.append({
            'code': 'low-confidence',
            'title': 'Donation forecast confidence is low',
            'tone': 'info',
            'icon': 'bi bi-info-circle-fill',
            'body': (
                'The real-data forecast has low confidence. Review donation history and '
                'model error before making campaign decisions.'
            ),
        })

    if forecast.get('observed_drop_alert'):
        drop = abs(float(forecast.get('observed_drop_percent') or 0))
        alerts.append({
            'code': 'observed-drop',
            'title': 'Completed donations are falling',
            'tone': 'warning',
            'icon': 'bi bi-megaphone-fill',
            'body': (
                f'Completed donations are down {drop:.1f}% over the latest 30 days '
                'compared with the previous 30 days. Review the records and consider '
                'a fundraising campaign.'
            ),
        })

    if forecast.get('predicted_drop_alert'):
        drop = abs(float(forecast.get('change_percent') or 0))
        if forecast.get('model_validated'):
            body = (
                f'The validated model projects donations to fall {drop:.1f}% over the '
                'next 30 days. Review the records and consider a fundraising campaign.'
            )
        else:
            body = (
                f'The model projects a possible {drop:.1f}% donation drop over the next '
                '30 days, but did not beat its baseline. Treat this as an early warning; '
                'review the records before deciding on a campaign.'
            )
        alerts.append({
            'code': 'predicted-drop',
            'title': 'Potential donation drop forecast',
            'tone': 'warning' if forecast.get('model_validated') else 'info',
            'icon': 'bi bi-graph-down-arrow',
            'body': body,
        })

    return alerts


def notify_admins_of_forecast(forecast):
    """Create each real-data warning once per admin, signal type, and month."""
    alerts = forecast_alerts(forecast)
    if not alerts:
        return alerts

    User = get_user_model()
    administrators = User.objects.filter(is_active=True).filter(
        Q(is_superuser=True)
        | Q(account_profile__role=AccountProfile.ROLE_ADMIN)
    ).distinct()
    if not administrators.exists():
        return alerts

    period = timezone.localdate().strftime('%Y-%m')
    forecast_url = reverse('donation_forecast')
    for alert in alerts:
        notification_url = (
            f'{forecast_url}?source=real&alert={alert["code"]}&period={period}'
        )
        recipients = [
            admin for admin in administrators
            if not Notification.objects.filter(
                recipient=admin,
                title=alert['title'],
                url=notification_url,
            ).exists()
        ]
        if recipients:
            notify_users(
                recipients,
                alert['title'],
                alert['body'],
                notification_url,
                send_email=False,
            )

    return alerts
