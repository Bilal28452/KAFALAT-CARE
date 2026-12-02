import django.db.models.deletion
from django.db import migrations, models


def assign_existing_incidents_to_legacy_doctors(apps, schema_editor):
    CareIncident = apps.get_model('staff_management', 'CareIncident')
    for incident in CareIncident.objects.select_related('child').all().iterator():
        doctor = incident.child.doctors.order_by('pk').first()
        if doctor:
            CareIncident.objects.filter(pk=incident.pk).update(assigned_doctor_id=doctor.pk)


class Migration(migrations.Migration):

    dependencies = [
        ('children', '0005_child_monthly_support_need_child_needs_summary_and_more'),
        ('staff_management', '0003_careincident_dailycarelog'),
    ]

    operations = [
        migrations.AddField(
            model_name='staffmember',
            name='specialization',
            field=models.CharField(blank=True, max_length=120),
        ),
        migrations.AddField(
            model_name='staffmember',
            name='medical_license',
            field=models.CharField(blank=True, max_length=100),
        ),
        migrations.AddField(
            model_name='careincident',
            name='assigned_doctor',
            field=models.ForeignKey(
                blank=True,
                limit_choices_to={'position__icontains': 'doctor'},
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='assigned_care_incidents',
                to='staff_management.staffmember',
            ),
        ),
        migrations.RunPython(
            assign_existing_incidents_to_legacy_doctors,
            migrations.RunPython.noop,
        ),
    ]
