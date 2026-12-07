import re
from urllib.parse import urlsplit

from django.db import migrations, models


ADMIN_NOTIFICATION_PREFIXES = (
    '/accounts/users/',
    '/donations/',
    '/support/admin/',
    '/staff/admin/',
    '/sponsorships/ai/',
    '/sponsorships/create/',
)
PORTAL_NOTIFICATION_PREFIXES = {
    'sponsor': ('/accounts/sponsor/',),
    'donor': ('/accounts/donor/',),
    'child': ('/accounts/child/',),
    'staff': (
        '/staff/teacher/',
        '/staff/doctor/',
        '/staff/caretaker/',
        '/staff/attendance/mine/',
        '/staff/my-card/',
        '/staff/payroll/',
    ),
}


def backfill_notification_portals(apps, schema_editor):
    Notification = apps.get_model('sponsorships', 'Notification')
    database = schema_editor.connection.alias

    for notification in Notification.objects.using(database).select_related(
        'recipient',
        'recipient__account_profile',
    ).iterator():
        path = urlsplit(notification.url).path
        portal_role = ''
        if (
            path.startswith(ADMIN_NOTIFICATION_PREFIXES)
            or re.match(r'^/sponsorships/\d+(?:/|$)', path)
        ):
            portal_role = 'admin'
        else:
            portal_role = next(
                (
                    role
                    for role, prefixes in PORTAL_NOTIFICATION_PREFIXES.items()
                    if path.startswith(prefixes)
                ),
                '',
            )
        recipient = notification.recipient
        profile = getattr(recipient, 'account_profile', None)
        if not portal_role:
            if recipient.is_superuser:
                portal_role = 'admin'
            else:
                portal_role = profile.role if profile else ''
        Notification.objects.using(database).filter(pk=notification.pk).update(
            portal_role=portal_role,
        )


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0004_remove_accountprofile_kc_identifier_and_more'),
        ('sponsorships', '0011_remove_childneedscontribution_kc_identifier_and_more'),
    ]

    operations = [
        migrations.AddField(
            model_name='notification',
            name='portal_role',
            field=models.CharField(blank=True, default='', max_length=20),
        ),
        migrations.RunPython(
            backfill_notification_portals,
            migrations.RunPython.noop,
        ),
    ]
