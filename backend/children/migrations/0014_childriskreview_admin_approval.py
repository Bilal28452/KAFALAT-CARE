import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def copy_legacy_final_level_to_staff_recommendation(apps, schema_editor):
    ChildRiskReview = apps.get_model('children', 'ChildRiskReview')
    ChildRiskReview.objects.all().update(
        staff_recommended_level=models.F('final_level'),
        final_level=None,
        approval_status='legacy',
    )


def restore_final_level_from_staff_recommendation(apps, schema_editor):
    ChildRiskReview = apps.get_model('children', 'ChildRiskReview')
    ChildRiskReview.objects.filter(final_level__isnull=True).update(
        final_level=models.F('staff_recommended_level'),
    )


class Migration(migrations.Migration):

    dependencies = [
        ('children', '0013_remove_attendance_kc_identifier_and_more'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='childriskreview',
            name='staff_recommended_level',
            field=models.CharField(
                blank=True,
                choices=[
                    ('low', 'Routine review'),
                    ('moderate', 'Review suggested'),
                    ('high', 'Priority review'),
                ],
                max_length=12,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name='childriskreview',
            name='approval_status',
            field=models.CharField(
                choices=[
                    ('pending', 'Pending admin review'),
                    ('approved', 'Approved'),
                    ('rejected', 'Rejected'),
                    ('legacy', 'Historical (before admin approval)'),
                ],
                default='pending',
                max_length=12,
            ),
        ),
        migrations.AddField(
            model_name='childriskreview',
            name='admin_reviewer',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='child_risk_admin_decisions',
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name='childriskreview',
            name='admin_reviewed_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='childriskreview',
            name='admin_reason',
            field=models.TextField(blank=True),
        ),
        migrations.AddField(
            model_name='childriskreview',
            name='admin_notes',
            field=models.TextField(blank=True),
        ),
        migrations.AlterField(
            model_name='childriskreview',
            name='final_level',
            field=models.CharField(
                blank=True,
                choices=[
                    ('low', 'Routine review'),
                    ('moderate', 'Review suggested'),
                    ('high', 'Priority review'),
                ],
                max_length=12,
                null=True,
            ),
        ),
        migrations.RunPython(
            copy_legacy_final_level_to_staff_recommendation,
            restore_final_level_from_staff_recommendation,
        ),
        migrations.AlterField(
            model_name='childriskreview',
            name='staff_recommended_level',
            field=models.CharField(
                choices=[
                    ('low', 'Routine review'),
                    ('moderate', 'Review suggested'),
                    ('high', 'Priority review'),
                ],
                max_length=12,
            ),
        ),
        migrations.AddIndex(
            model_name='childriskreview',
            index=models.Index(
                fields=['approval_status', 'created_at'],
                name='childrisk_approval_created',
            ),
        ),
        migrations.AddConstraint(
            model_name='childriskreview',
            constraint=models.CheckConstraint(
                condition=(
                    models.Q(approval_status='approved', final_level__isnull=False)
                    | models.Q(
                        approval_status__in=['pending', 'rejected', 'legacy'],
                        final_level__isnull=True,
                    )
                ),
                name='childrisk_status_final',
            ),
        ),
    ]
