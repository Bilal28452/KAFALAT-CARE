from datetime import date

from django import forms
from django.utils import timezone

from children.models import Child, Course, EducationRecord, HealthRecord
from staff_management.models import StaffMember
from .catalog import REPORTS_BY_SLUG


class ReportFilterForm(forms.Form):
    month = forms.TypedChoiceField(
        label='Month',
        choices=[('', 'Select month')] + [(str(number), date(2000, number, 1).strftime('%B')) for number in range(1, 13)],
        coerce=int,
        required=False,
    )
    year = forms.IntegerField(label='Year', min_value=2000, max_value=2200, required=False)
    as_of_date = forms.DateField(label='As of', required=False, widget=forms.DateInput(attrs={'type': 'date'}))
    start_date = forms.DateField(label='From', required=False, widget=forms.DateInput(attrs={'type': 'date'}))
    end_date = forms.DateField(label='To', required=False, widget=forms.DateInput(attrs={'type': 'date'}))
    health_status = forms.ChoiceField(label='Health status', required=False, choices=[('', 'All health statuses')] + Child.HEALTH_CHOICES)
    priority = forms.ChoiceField(label='Priority', required=False, choices=[('', 'All priorities')] + HealthRecord.PRIORITY_CHOICES)
    academic_year = forms.ChoiceField(label='Academic year', required=False, choices=[('', 'All academic years')] + EducationRecord.ACADEMIC_YEAR_CHOICES)
    grade = forms.ChoiceField(label='Grade', required=False, choices=[('', 'All grades')] + EducationRecord.GRADE_LEVEL_CHOICES)
    course = forms.ModelChoiceField(label='Course', required=False, queryset=Course.objects.none(), empty_label='All courses')
    teacher = forms.ModelChoiceField(label='Teacher', required=False, queryset=StaffMember.objects.none(), empty_label='All teachers')
    status = forms.ChoiceField(label='Status', required=False, choices=())
    department = forms.ChoiceField(label='Department', required=False, choices=())
    role = forms.ChoiceField(label='Position', required=False, choices=())

    def __init__(self, *args, report_slug, **kwargs):
        self.report_slug = report_slug
        super().__init__(*args, **kwargs)
        today = timezone.localdate()
        first_of_month = today.replace(day=1)
        report = REPORTS_BY_SLUG.get(report_slug)
        active_filters = set(report.filters if report else ())
        for name in set(self.fields) - active_filters:
            self.fields.pop(name)
        if 'course' in self.fields:
            self.fields['course'].queryset = Course.objects.order_by('title')
        if 'teacher' in self.fields:
            self.fields['teacher'].queryset = StaffMember.objects.filter(
                position__icontains='teacher',
            ).select_related('user').order_by('staff_id')
        if 'department' in self.fields:
            departments = StaffMember.objects.exclude(department='').order_by('department').values_list('department', flat=True).distinct()
            self.fields['department'].choices = [('', 'All departments')] + [(value, value) for value in departments]
        if 'role' in self.fields:
            roles = StaffMember.objects.exclude(position='').order_by('position').values_list('position', flat=True).distinct()
            self.fields['role'].choices = [('', 'All positions')] + [(value, value) for value in roles]
        if 'status' in self.fields:
            if report_slug == 'financial':
                choices = [('', 'All statuses'), ('settled', 'Completed / paid'), ('pending', 'Pending'), ('failed', 'Failed')]
            else:
                choices = [('', 'All statuses'), ('pending', 'Pending'), ('active', 'Active'), ('paused', 'Paused'), ('ended', 'Ended'), ('rejected', 'Rejected')]
            self.fields['status'].choices = choices
        defaults = {
            'month': today.month,
            'year': today.year,
            'as_of_date': today,
            'start_date': first_of_month,
            'end_date': today,
        }
        for name, value in defaults.items():
            if name in self.fields:
                self.fields[name].initial = value
        for field in self.fields.values():
            widget_class = 'form-select' if isinstance(field.widget, (forms.Select, forms.SelectMultiple)) else 'form-control'
            field.widget.attrs['class'] = f'{field.widget.attrs.get("class", "")} {widget_class}'.strip()

    def clean(self):
        cleaned = super().clean()
        today = timezone.localdate()
        defaults = {
            'month': today.month,
            'year': today.year,
            'as_of_date': today,
            'start_date': today.replace(day=1),
            'end_date': today,
        }
        for name, value in defaults.items():
            if name in self.fields and not cleaned.get(name):
                cleaned[name] = value
        start = cleaned.get('start_date')
        end = cleaned.get('end_date')
        if start and end and start > end:
            self.add_error('end_date', 'The end date must be on or after the start date.')
        return cleaned

    def default_filters(self):
        return {name: field.initial for name, field in self.fields.items()}
