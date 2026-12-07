from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('sponsor_reports', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='monthlyreport',
            name='summary_source',
            field=models.CharField(
                choices=[('gemini', 'Gemini narrative'), ('fallback', 'Standard summary')],
                default='fallback',
                max_length=12,
            ),
        ),
    ]
