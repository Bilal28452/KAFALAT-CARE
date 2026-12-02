from decimal import Decimal

from django.db import migrations, models


def backfill_known_salary_payments(apps, schema_editor):
    SalaryRecord = apps.get_model('staff_management', 'SalaryRecord')
    SalaryRecord.objects.filter(payment_status='pending').update(amount_paid=Decimal('0.00'))
    for salary in SalaryRecord.objects.filter(payment_status='paid').iterator():
        SalaryRecord.objects.filter(pk=salary.pk).update(amount_paid=salary.net_salary)


class Migration(migrations.Migration):

    dependencies = [
        ('staff_management', '0004_staffmember_doctor_credentials_careincident_assigned_doctor'),
    ]

    operations = [
        migrations.AlterField(
            model_name='leaverequest',
            name='status',
            field=models.CharField(
                choices=[
                    ('pending', 'Pending'),
                    ('approved', 'Approved'),
                    ('rejected', 'Rejected'),
                    ('cancelled', 'Withdrawn'),
                ],
                default='pending',
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name='salaryrecord',
            name='amount_paid',
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=10, null=True),
        ),
        migrations.AddField(
            model_name='salaryrecord',
            name='payment_method',
            field=models.CharField(
                blank=True,
                choices=[
                    ('bank_transfer', 'Bank transfer'),
                    ('mobile_wallet', 'Mobile wallet'),
                    ('cash', 'Cash'),
                    ('cheque', 'Cheque'),
                    ('other', 'Other'),
                ],
                max_length=24,
            ),
        ),
        migrations.AddField(
            model_name='salaryrecord',
            name='payment_reference',
            field=models.CharField(blank=True, max_length=120),
        ),
        migrations.RunPython(backfill_known_salary_payments, migrations.RunPython.noop),
    ]
