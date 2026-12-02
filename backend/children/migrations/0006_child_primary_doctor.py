import django.db.models.deletion
from django.db import migrations, models


def populate_primary_doctor_from_existing_assignments(apps, schema_editor):
    Child = apps.get_model('children', 'Child')
    for child in Child.objects.all().iterator():
        doctor = child.doctors.order_by('pk').first()
        if doctor:
            Child.objects.filter(pk=child.pk).update(primary_doctor_id=doctor.pk)


class Migration(migrations.Migration):

    dependencies = [
        ('children', '0005_child_monthly_support_need_child_needs_summary_and_more'),
        ('staff_management', '0004_staffmember_doctor_credentials_careincident_assigned_doctor'),
    ]

    operations = [
        migrations.AddField(
            model_name='child',
            name='primary_doctor',
            field=models.ForeignKey(
                blank=True,
                limit_choices_to={'position__icontains': 'doctor'},
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='primary_patients',
                to='staff_management.staffmember',
            ),
        ),
        migrations.RunPython(
            populate_primary_doctor_from_existing_assignments,
            migrations.RunPython.noop,
        ),
    ]
