import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('children', '0014_childriskreview_admin_approval'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='childriskreview',
            name='clinical_reviewer',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='child_risk_clinical_reviews',
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name='childriskreview',
            name='clinical_reviewed_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='childriskreview',
            name='clinical_follow_up',
            field=models.TextField(blank=True),
        ),
        migrations.AddField(
            model_name='childriskreview',
            name='clinical_review_notes',
            field=models.TextField(blank=True),
        ),
        migrations.AddField(
            model_name='childriskreview',
            name='doctor_alert_sent_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='childriskreview',
            name='doctor_alert_recipient_count',
            field=models.PositiveSmallIntegerField(default=0),
        ),
    ]
