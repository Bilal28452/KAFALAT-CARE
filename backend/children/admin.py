from django import forms
from django.contrib import admin

from staff_management.models import StaffCoverage

from .forms import (
    EducationRecordForm,
    add_staff_capacity_errors,
    add_unavailable_staff_assignment_errors,
)
from .models import Child, EducationRecord, HealthRecord, Course, EducationResult, EDUCATION_LEVEL_CHOICES


class ChildAdminForm(forms.ModelForm):
    education_level = forms.ChoiceField(
        label='Class / Education Level',
        required=False,
        choices=[('', 'Select a class or level')] + EDUCATION_LEVEL_CHOICES,
    )

    class Meta:
        model = Child
        fields = '__all__'

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        current = self.instance.education_level if self.instance.pk else ''
        valid = {value for value, _ in EDUCATION_LEVEL_CHOICES}
        if current and current not in valid:
            self.fields['education_level'].choices = list(self.fields['education_level'].choices) + [
                (current, f'{current} (existing value)'),
            ]

    def clean(self):
        cleaned_data = super().clean()
        primary_doctor = cleaned_data.get('primary_doctor')
        add_unavailable_staff_assignment_errors(
            self,
            'primary_doctor',
            [primary_doctor] if primary_doctor else [],
            {self.instance.primary_doctor_id} if self.instance.pk and self.instance.primary_doctor_id else set(),
        )
        existing_doctor_ids = (
            set(self.instance.doctors.values_list('pk', flat=True))
            if self.instance.pk else set()
        )
        if self.instance.pk and self.instance.primary_doctor_id:
            existing_doctor_ids.add(self.instance.primary_doctor_id)
        add_staff_capacity_errors(
            self,
            'primary_doctor',
            [primary_doctor] if primary_doctor else [],
            StaffCoverage.ROLE_DOCTOR,
            existing_doctor_ids,
            self.instance.pk,
        )
        for field_name in ('doctors', 'caretakers'):
            existing_ids = (
                set(getattr(self.instance, field_name).values_list('pk', flat=True))
                if self.instance.pk else set()
            )
            add_unavailable_staff_assignment_errors(
                self,
                field_name,
                cleaned_data.get(field_name) or [],
                existing_ids,
            )
            role = (
                StaffCoverage.ROLE_DOCTOR
                if field_name == 'doctors'
                else StaffCoverage.ROLE_CARETAKER
            )
            if field_name == 'doctors':
                existing_ids.update(existing_doctor_ids)
            add_staff_capacity_errors(
                self,
                field_name,
                cleaned_data.get(field_name) or [],
                role,
                existing_ids,
                self.instance.pk,
            )
        return cleaned_data


class EducationRecordAdminForm(EducationRecordForm):
    class Meta(EducationRecordForm.Meta):
        fields = '__all__'


@admin.register(Child)
class ChildAdmin(admin.ModelAdmin):
    form = ChildAdminForm
    list_display = ('child_id', 'full_name', 'portal_user', 'gender', 'health_status', 'priority_level', 'sponsor_status', 'admission_date')
    list_filter = ('gender', 'health_status', 'priority_level', 'sponsor_status', 'admission_date')
    search_fields = ('child_id', 'full_name', 'emergency_contact', 'portal_user__username', 'portal_user__email')
    filter_horizontal = ('doctors', 'caretakers')


@admin.register(HealthRecord)
class HealthRecordAdmin(admin.ModelAdmin):
    list_display = ('child', 'record_type', 'last_checkup', 'next_checkup', 'vaccinations', 'status', 'doctor_name')
    list_filter = ('vaccinations', 'status', 'record_type', 'last_checkup')
    search_fields = ('child__full_name', 'doctor_name', 'current_medications', 'allergies')


@admin.register(EducationRecord)
class EducationRecordAdmin(admin.ModelAdmin):
    form = EducationRecordAdminForm
    list_display = ('child', 'grade_level', 'roll_number', 'get_class_teacher', 'academic_year', 'admission_date_to_school')
    list_filter = ('grade_level', 'academic_year')
    search_fields = ('child__full_name', 'roll_number')
    
    def get_class_teacher(self, obj):
        if obj.class_teacher:
            return obj.class_teacher.user.get_full_name() if obj.class_teacher.user else obj.class_teacher.staff_id
        return '-'
    get_class_teacher.short_description = 'Class Teacher'


@admin.register(Course)
class CourseAdmin(admin.ModelAdmin):
    list_display = ('code', 'title', 'created_at')
    search_fields = ('code', 'title')


@admin.register(EducationResult)
class EducationResultAdmin(admin.ModelAdmin):
    list_display = ('child', 'course', 'get_teacher', 'term', 'score', 'grade', 'created_at')
    list_filter = ('term', 'course')
    search_fields = ('child__full_name', 'course__title')
    
    def get_teacher(self, obj):
        if obj.teacher:
            return obj.teacher.user.get_full_name() if obj.teacher.user else obj.teacher.staff_id
        return '-'
    get_teacher.short_description = 'Teacher'
