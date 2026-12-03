from django.db import migrations, models
import re


EDUCATION_LEVEL_CHOICES = [
    ('montessori', 'Montessori'),
    ('nursery', 'Nursery'),
    ('prep', 'Prep'),
    ('class_1', 'Class 1'),
    ('class_2', 'Class 2'),
    ('class_3', 'Class 3'),
    ('class_4', 'Class 4'),
    ('class_5', 'Class 5'),
    ('class_6', 'Class 6'),
    ('class_7', 'Class 7'),
    ('class_8', 'Class 8'),
    ('class_9', 'Class 9'),
    ('class_10', 'Class 10'),
]


def normalize_legacy_child_levels(apps, schema_editor):
    Child = apps.get_model('children', 'Child')
    aliases = {
        'montessori': 'montessori',
        'nursery': 'nursery',
        'prep': 'prep',
        'preparatory': 'prep',
    }
    for child in Child.objects.exclude(education_level='').only('pk', 'education_level').iterator():
        raw_value = (child.education_level or '').strip()
        normalized = aliases.get(raw_value.casefold())
        match = re.fullmatch(r'(?:class|grade)\s*(\d+)', raw_value, flags=re.IGNORECASE)
        if match and 1 <= int(match.group(1)) <= 10:
            normalized = f'class_{int(match.group(1))}'
        if normalized and normalized != child.education_level:
            Child.objects.filter(pk=child.pk).update(education_level=normalized)


class Migration(migrations.Migration):
    dependencies = [
        ('children', '0007_child_portal_user'),
    ]

    operations = [
        migrations.AlterField(
            model_name='educationrecord',
            name='grade_level',
            field=models.CharField(blank=True, choices=EDUCATION_LEVEL_CHOICES, max_length=20),
        ),
        migrations.RunPython(normalize_legacy_child_levels, migrations.RunPython.noop),
    ]
