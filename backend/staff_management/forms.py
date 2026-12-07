from django import forms
from django.contrib.auth import get_user_model
from django.db.models import Q
from django.utils import timezone
from decimal import Decimal
from calendar import month_name

from children.models import Attendance, Child, Course, EducationResult
from meals.models import MealRecord

from .models import (
    CareIncident,
    DailyCareLog,
    LeaveRequest,
    SalaryRecord,
    StaffAttendance,
    StaffMember,
)

User = get_user_model()


class TeacherAttendanceForm(forms.Form):
    date = forms.DateField(widget=forms.HiddenInput)

    def __init__(self, *args, education_records, attendance_by_child=None, **kwargs):
        super().__init__(*args, **kwargs)
        attendance_by_child = attendance_by_child or {}

        for record in education_records:
            field_name = f'status_{record.child_id}'
            self.fields[field_name] = forms.ChoiceField(
                choices=[('', 'Select status'), *Attendance.STATUS_CHOICES],
                required=True,
                widget=forms.Select(attrs={'class': 'form-select'}),
                label='Attendance status',
            )
            attendance = attendance_by_child.get(record.child_id)
            if attendance:
                self.initial[field_name] = attendance.status

    def clean_date(self):
        attendance_date = self.cleaned_data['date']
        if attendance_date > timezone.localdate():
            raise forms.ValidationError('Attendance cannot be marked for a future date.')
        return attendance_date


class CaretakerMealLogForm(forms.Form):
    date = forms.DateField(widget=forms.DateInput(attrs={
        'type': 'date',
        'class': 'form-control',
    }))

    def __init__(self, *args, schedules, records_by_type=None, **kwargs):
        super().__init__(*args, **kwargs)
        records_by_type = records_by_type or {}
        status_choices = [('', 'Select status'), *MealRecord.EATING_STATUS_CHOICES]

        for schedule in schedules:
            meal_type = schedule.meal_type
            self.fields[f'status_{meal_type}'] = forms.ChoiceField(
                choices=status_choices,
                required=True,
                label=f'{schedule.get_meal_type_display()} status',
                widget=forms.Select(attrs={'class': 'form-select'}),
            )
            self.fields[f'notes_{meal_type}'] = forms.CharField(
                required=False,
                label=f'{schedule.get_meal_type_display()} notes',
                widget=forms.TextInput(attrs={
                    'class': 'form-control',
                    'placeholder': 'Optional observations',
                }),
            )
            existing_record = records_by_type.get(meal_type)
            if existing_record:
                self.initial[f'status_{meal_type}'] = existing_record.status
                self.initial[f'notes_{meal_type}'] = existing_record.activity_notes

    def clean_date(self):
        meal_date = self.cleaned_data['date']
        if meal_date > timezone.localdate():
            raise forms.ValidationError('Meal records cannot be entered for a future date.')
        return meal_date


class CaretakerDailyCareForm(forms.ModelForm):
    class Meta:
        model = DailyCareLog
        fields = [
            'date', 'hygiene_status', 'rest_status', 'mood', 'notes', 'handover_notes',
        ]
        widgets = {
            'date': forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}),
            'hygiene_status': forms.Select(attrs={'class': 'form-select'}),
            'rest_status': forms.Select(attrs={'class': 'form-select'}),
            'mood': forms.Select(attrs={'class': 'form-select'}),
            'notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
            'handover_notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
        }

    def clean_date(self):
        care_date = self.cleaned_data['date']
        if care_date > timezone.localdate():
            raise forms.ValidationError('Care logs cannot be entered for a future date.')
        return care_date


class CaretakerIncidentForm(forms.ModelForm):
    def __init__(self, *args, staff_member, **kwargs):
        super().__init__(*args, **kwargs)
        from .coverage import children_for_staff
        from .models import StaffCoverage

        self.fields['child'].queryset = children_for_staff(
            staff_member,
            StaffCoverage.ROLE_CARETAKER,
        ).order_by('full_name')
        self.fields['child'].required = False
        self.fields['child'].empty_label = 'Select a child'
        self.fields['child'].widget.attrs['class'] = 'form-select'

    def clean_child(self):
        child = self.cleaned_data.get('child')
        if child:
            return child
        initial_child_id = self.initial.get('child')
        if initial_child_id:
            child = self.fields['child'].queryset.filter(pk=initial_child_id).first()
            if child:
                return child
        raise forms.ValidationError('Select a child assigned to your care.')

    class Meta:
        model = CareIncident
        fields = ['child', 'category', 'severity', 'description', 'immediate_action']
        widgets = {
            'child': forms.Select(attrs={'class': 'form-select'}),
            'category': forms.Select(attrs={'class': 'form-select'}),
            'severity': forms.Select(attrs={'class': 'form-select'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 4}),
            'immediate_action': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
        }


class DoctorIncidentReviewForm(forms.ModelForm):
    class Meta:
        model = CareIncident
        fields = ['status', 'review_notes']
        widgets = {
            'status': forms.Select(attrs={'class': 'form-select'}),
            'review_notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['status'].choices = [
            choice for choice in CareIncident.STATUS_CHOICES
            if choice[0] != 'withdrawn'
        ]


class AdminCareIncidentReviewForm(DoctorIncidentReviewForm):
    class Meta(DoctorIncidentReviewForm.Meta):
        fields = ['assigned_doctor', 'status', 'review_notes']
        widgets = {
            'assigned_doctor': forms.Select(attrs={'class': 'form-select'}),
            'status': forms.Select(attrs={'class': 'form-select'}),
            'review_notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['status'].choices = CareIncident.STATUS_CHOICES
        doctor_choices = Q(
            position__icontains='doctor',
            employment_status='active',
            user__is_active=True,
            user__account_profile__role='staff',
        )
        today = timezone.localdate()
        unavailable_doctor_ids = LeaveRequest.objects.filter(
            status='approved',
            start_date__lte=today,
            end_date__gte=today,
            staff__position__icontains='doctor',
        ).values_list('staff_id', flat=True)
        unavailable_attendance_ids = StaffAttendance.objects.filter(
            date=today,
            status='leave',
            staff__position__icontains='doctor',
        ).values_list('staff_id', flat=True)
        unavailable_doctor_ids = set(unavailable_doctor_ids) | set(unavailable_attendance_ids)
        doctor_choices &= ~Q(pk__in=unavailable_doctor_ids)
        if (
            self.instance.pk
            and self.instance.assigned_doctor_id
            and self.instance.assigned_doctor_id not in unavailable_doctor_ids
        ):
            doctor_choices |= Q(
                pk=self.instance.assigned_doctor_id,
                employment_status='active',
                user__is_active=True,
                user__account_profile__role='staff',
            )
        self.fields['assigned_doctor'].queryset = StaffMember.objects.filter(
            doctor_choices,
        ).select_related('user').order_by('staff_id')
        self.fields['assigned_doctor'].required = False
        self.fields['assigned_doctor'].empty_label = 'Unassigned'


class LeaveRequestForm(forms.ModelForm):
    class Meta:
        model = LeaveRequest
        fields = ['leave_type', 'start_date', 'end_date', 'reason']
        widgets = {
            'leave_type': forms.Select(attrs={'class': 'form-select'}),
            'start_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'end_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'reason': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 4,
                'placeholder': 'Explain the reason for your leave request',
            }),
        }

    def clean(self):
        cleaned_data = super().clean()
        start_date = cleaned_data.get('start_date')
        end_date = cleaned_data.get('end_date')
        if start_date and end_date and end_date < start_date:
            self.add_error('end_date', 'The end date must be on or after the start date.')
        reason = cleaned_data.get('reason', '').strip()
        if len(reason) < 5:
            self.add_error('reason', 'Please provide a reason of at least 5 characters.')
        cleaned_data['reason'] = reason
        return cleaned_data


class AdminLeaveRequestForm(LeaveRequestForm):
    staff = forms.ModelChoiceField(
        queryset=StaffMember.objects.none(),
        label='Staff member',
        widget=forms.Select(attrs={'class': 'form-select'}),
    )

    class Meta(LeaveRequestForm.Meta):
        fields = ['staff', 'leave_type', 'start_date', 'end_date', 'reason']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['staff'].queryset = StaffMember.objects.filter(
            employment_status='active',
            user__is_active=True,
            user__account_profile__role='staff',
        ).select_related('user').order_by('staff_id')


class LeaveRequestDecisionForm(forms.Form):
    remarks = forms.CharField(
        required=False,
        max_length=1000,
        widget=forms.Textarea(attrs={
            'class': 'form-control form-control-sm',
            'rows': 2,
            'placeholder': 'Optional note for the staff member',
        }),
    )
    uncovered_acknowledged = forms.BooleanField(
        required=False,
        label='I acknowledge that the coverage gap will remain open',
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}),
    )
    override_reason = forms.CharField(
        required=False,
        max_length=1000,
        widget=forms.Textarea(attrs={
            'class': 'form-control',
            'rows': 2,
            'placeholder': 'Required only when approving without a cover',
        }),
    )


class SalaryRecordForm(forms.ModelForm):
    month = forms.TypedChoiceField(
        choices=[('', 'Select a month')] + [
            (month, month_name[month]) for month in range(1, 13)
        ],
        coerce=int,
        widget=forms.Select(attrs={'class': 'form-select'}),
        label='Salary month',
    )

    class Meta:
        model = SalaryRecord
        fields = [
            'staff', 'month', 'year', 'base_salary', 'attendance_bonus',
            'overtime_pay', 'deductions', 'advances', 'notes',
        ]
        widgets = {
            'staff': forms.Select(attrs={'class': 'form-select'}),
            'year': forms.NumberInput(attrs={'class': 'form-control', 'min': 2000, 'max': 2100}),
            'base_salary': forms.NumberInput(attrs={
                'class': 'form-control',
                'min': 0,
                'step': '0.01',
                'readonly': 'readonly',
            }),
            'attendance_bonus': forms.NumberInput(attrs={'class': 'form-control', 'min': 0, 'step': '0.01'}),
            'overtime_pay': forms.NumberInput(attrs={'class': 'form-control', 'min': 0, 'step': '0.01'}),
            'deductions': forms.NumberInput(attrs={'class': 'form-control', 'min': 0, 'step': '0.01'}),
            'advances': forms.NumberInput(attrs={'class': 'form-control', 'min': 0, 'step': '0.01'}),
            'notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
        }
        labels = {
            'staff': 'Staff member',
            'year': 'Salary year',
            'base_salary': 'Base salary (PKR)',
            'attendance_bonus': 'Attendance bonus (PKR)',
            'overtime_pay': 'Overtime pay (PKR)',
            'deductions': 'Deductions (PKR)',
            'advances': 'Previous advances (PKR)',
            'notes': 'Payroll notes',
        }
        help_texts = {
            'base_salary': 'Uses the staff member’s predefined salary. Update the staff profile to change it.',
            'attendance_bonus': 'Add any attendance-related bonus for this period.',
            'overtime_pay': 'Add approved overtime for this period.',
            'deductions': 'Enter approved deductions for this period.',
            'advances': 'Subtract any salary advance already given for this period.',
            'notes': 'Internal payroll notes. Do not enter bank credentials or passwords.',
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        staff_choices = StaffMember.objects.filter(
            user__is_active=True,
            user__account_profile__role='staff',
        )
        if self.instance.pk and self.instance.staff_id:
            staff_choices = StaffMember.objects.filter(
                Q(pk=self.instance.staff_id)
                | Q(
                    user__is_active=True,
                    user__account_profile__role='staff',
                )
            )
        self.fields['staff'].queryset = staff_choices.select_related('user').order_by('staff_id')
        self.fields['staff'].empty_label = 'Select an active staff account'
        if self.instance.pk:
            self.fields['staff'].disabled = True
            if self.instance.payment_status != 'paid' and self.instance.staff_id:
                self.initial['base_salary'] = self.instance.staff.salary
        for field_name in ('attendance_bonus', 'overtime_pay', 'deductions', 'advances'):
            self.fields[field_name].required = False
            self.fields[field_name].initial = Decimal('0.00')

    def clean(self):
        cleaned_data = super().clean()
        staff = cleaned_data.get('staff')
        month = cleaned_data.get('month')
        year = cleaned_data.get('year')
        base_salary = cleaned_data.get('base_salary')
        bonus = cleaned_data.get('attendance_bonus') or Decimal('0.00')
        overtime = cleaned_data.get('overtime_pay') or Decimal('0.00')
        deductions = cleaned_data.get('deductions') or Decimal('0.00')
        advances = cleaned_data.get('advances') or Decimal('0.00')
        if staff and (not self.instance.pk or self.instance.payment_status != 'paid'):
            base_salary = staff.salary
            cleaned_data['base_salary'] = base_salary
        cleaned_data['attendance_bonus'] = bonus
        cleaned_data['overtime_pay'] = overtime
        cleaned_data['deductions'] = deductions
        cleaned_data['advances'] = advances

        if month is not None and not 1 <= month <= 12:
            self.add_error('month', 'Choose a month from 1 to 12.')
        if year is not None and not 2000 <= year <= 2100:
            self.add_error('year', 'Enter a year between 2000 and 2100.')
        if any(value < 0 for value in (bonus, overtime, deductions, advances)):
            self.add_error(None, 'Bonuses, overtime, deductions, and advances cannot be negative.')

        net_salary = None
        if base_salary is not None:
            net_salary = base_salary + bonus + overtime - deductions - advances
            if net_salary < 0:
                self.add_error('deductions', 'The calculated net salary cannot be negative.')
            if (
                self.instance.pk
                and self.instance.payment_status != 'paid'
                and self.instance.amount_paid is not None
                and self.instance.amount_paid > 0
                and self.instance.amount_paid >= net_salary
            ):
                self.add_error(
                    None,
                    'The revised net salary is at or below the amount already paid. Review this salary before saving.',
                )

        existing_salary = None
        if staff and month and year:
            existing_salary = SalaryRecord.objects.filter(
                staff=staff,
                month=month,
                year=year,
            ).exclude(pk=self.instance.pk).first()
        if existing_salary:
            if existing_salary.payment_status == 'paid':
                self.add_error(None, 'Salary for this month is already paid.')
            else:
                self.add_error(None, 'A salary record already exists for this staff member and period.')
        return cleaned_data


class SalaryPaymentConfirmationForm(forms.Form):
    expected_amount = forms.DecimalField(
        min_value=Decimal('0.00'),
        widget=forms.HiddenInput,
    )
    payment_date = forms.DateField(
        initial=timezone.localdate,
        widget=forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
        label='Date salary was transferred',
    )
    payment_method = forms.ChoiceField(
        choices=[('', 'Select payment method')] + SalaryRecord.PAYMENT_METHOD_CHOICES,
        widget=forms.Select(attrs={'class': 'form-select'}),
        label='Payment method',
    )
    payment_reference = forms.CharField(
        max_length=120,
        required=False,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'Bank or wallet transaction reference, if available',
        }),
        label='Transfer reference (optional)',
    )

    def clean_payment_date(self):
        payment_date = self.cleaned_data['payment_date']
        if payment_date > timezone.localdate():
            raise forms.ValidationError('A payment date cannot be in the future.')
        return payment_date

    def clean_payment_reference(self):
        return self.cleaned_data['payment_reference'].strip()


class TeacherEducationResultForm(forms.ModelForm):
    class Meta:
        model = EducationResult
        fields = ['child', 'course', 'term', 'score', 'remarks']
        widgets = {
            'child': forms.Select(attrs={'class': 'form-select'}),
            'course': forms.Select(attrs={'class': 'form-select'}),
            'term': forms.Select(attrs={'class': 'form-select'}),
            'score': forms.NumberInput(attrs={
                'class': 'form-control',
                'min': '0',
                'max': '100',
                'step': '0.01',
            }),
            'remarks': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
        }

    def __init__(self, *args, staff_member, **kwargs):
        self.staff_member = staff_member
        super().__init__(*args, **kwargs)
        from .coverage import education_records_for_teacher

        self.fields['child'].queryset = Child.objects.filter(
            pk__in=education_records_for_teacher(staff_member).values('child_id'),
        ).order_by('full_name')
        self.fields['course'].queryset = Course.objects.order_by('code')

    def clean_score(self):
        score = self.cleaned_data.get('score')
        if score is not None and not 0 <= score <= 100:
            raise forms.ValidationError('Enter a score between 0 and 100.')
        return score

    def save(self, commit=True):
        result = super().save(commit=False)
        result.teacher = self.staff_member
        if commit:
            result.save()
        return result


class StaffMemberForm(forms.ModelForm):
    """Form for creating and updating Staff Member records"""

    POSITION_CHOICES = [
        ('Doctor', 'Doctor'),
        ('Teacher', 'Teacher'),
        ('Caretaker', 'Caretaker'),
    ]
    ROLE_DETAILS = {
        'Doctor': {
            'title': 'Medical Details',
            'subtitle': "Enter the doctor's medical qualification and clinical experience.",
            'qualification_label': 'Medical Qualification',
            'qualification_placeholder': 'e.g., MBBS, FCPS, nursing qualification',
            'experience_label': 'Clinical Experience',
            'experience_placeholder': 'e.g., 5 years in child health',
        },
        'Teacher': {
            'title': 'Teaching Details',
            'subtitle': 'Enter the teacher’s education qualification and teaching experience.',
            'qualification_label': 'Teaching Qualification',
            'qualification_placeholder': 'e.g., B.Ed, M.Ed, subject qualification',
            'experience_label': 'Teaching Experience',
            'experience_placeholder': 'e.g., 4 years teaching primary classes',
        },
        'Caretaker': {
            'title': 'Care Details',
            'subtitle': 'Enter child-care training and relevant care experience.',
            'qualification_label': 'Care Training / Qualification',
            'qualification_placeholder': 'e.g., First aid or early-childhood training',
            'experience_label': 'Child-care Experience',
            'experience_placeholder': 'e.g., 3 years caring for children',
        },
    }

    position = forms.ChoiceField(
        choices=[('', 'Select a position'), *POSITION_CHOICES],
        widget=forms.Select(attrs={'class': 'form-select', 'data-staff-position': 'true'}),
    )
    
    class Meta:
        model = StaffMember
        fields = [
            'user', 'staff_id', 'photo', 'position', 'max_child_assignments', 'department', 'shift',
            'salary', 'joining_date', 'experience', 'qualification',
            'specialization', 'medical_license', 'employment_status'
        ]
        widgets = {
            'user': forms.Select(attrs={'class': 'form-control'}),
            'photo': forms.ClearableFileInput(attrs={
                'class': 'form-control',
                'accept': 'image/*',
            }),
            'staff_id': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'e.g., ST001'
            }),
            'max_child_assignments': forms.NumberInput(attrs={
                'class': 'form-control',
                'min': '1',
                'step': '1',
            }),
            'department': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'e.g., Child Care, Education, Administration'
            }),
            'shift': forms.Select(attrs={'class': 'form-select'}),
            'salary': forms.NumberInput(attrs={
                'class': 'form-control',
                'placeholder': 'Monthly salary in PKR',
                'min': '0',
                'step': '0.01'
            }),
            'joining_date': forms.DateInput(attrs={
                'class': 'form-control',
                'type': 'date'
            }),
            'experience': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'e.g., 5 years in child care'
            }),
            'qualification': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'e.g., Bachelor in Education'
            }),
            'specialization': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'e.g., Pediatrics'
            }),
            'medical_license': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Medical license number'
            }),
            'employment_status': forms.Select(attrs={'class': 'form-select'}),
        }
        labels = {
            'user': 'Select Staff User',
            'staff_id': 'Staff ID',
            'position': 'Position',
            'max_child_assignments': 'Maximum assigned children',
            'department': 'Department',
            'shift': 'Shift',
            'salary': 'Monthly Salary (PKR)',
            'joining_date': 'Joining Date',
            'experience': 'Experience',
            'qualification': 'Qualification',
            'specialization': 'Specialization',
            'medical_license': 'Medical License',
            'employment_status': 'Employment Status',
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['user'].required = True
        self.fields['photo'].required = self.instance.pk is None
        existing_staff_users = StaffMember.objects.filter(user__isnull=False)
        if self.instance.pk:
            existing_staff_users = existing_staff_users.exclude(pk=self.instance.pk)
        self.fields['user'].queryset = User.objects.filter(
            account_profile__role='staff',
            account_profile__cnic__gt='',
        ).exclude(id__in=existing_staff_users.values_list('user_id', flat=True))
        self.fields['user'].empty_label = "Select a staff user..."
        self.fields['user'].label = "Select Staff User (Only users with Staff role)"

        submitted_position = (
            self.data.get(self.add_prefix('position'))
            if self.is_bound
            else self.instance.position or self.initial.get('position', '')
        )
        selected_role = self._normalize_position(submitted_position)
        if not self.is_bound and selected_role:
            self.initial['position'] = selected_role

        self.selected_role = selected_role
        role_details = self.ROLE_DETAILS.get(selected_role, {})
        self.role_details_title = role_details.get('title', '')
        self.role_details_subtitle = role_details.get('subtitle', '')
        self.show_doctor_fields = selected_role == 'Doctor'
        capacity_field = self.fields['max_child_assignments']
        capacity_field.required = selected_role == 'Teacher'
        if selected_role == 'Teacher':
            capacity_field.label = 'Maximum class size (students)'
            capacity_field.help_text = (
                'Set this teacher-specific limit to the approved class size. '
                'The teacher cannot be assigned more students than this value.'
            )
        else:
            capacity_field.label = 'Maximum assigned children'
            capacity_field.help_text = (
                'Leave blank to use the role default of 5 for doctors and caretakers. '
                'Enter a value to override the default for this staff member.'
            )
        if role_details:
            for field_name in ('qualification', 'experience'):
                self.fields[field_name].label = role_details[f'{field_name}_label']
                self.fields[field_name].widget.attrs['placeholder'] = role_details[f'{field_name}_placeholder']

    @staticmethod
    def _normalize_position(position):
        value = ' '.join(str(position or '').strip().casefold().replace('_', ' ').replace('-', ' ').split())
        if 'doctor' in value or 'medical' in value or 'physician' in value:
            return 'Doctor'
        if 'teacher' in value or 'educator' in value:
            return 'Teacher'
        if 'caretaker' in value or 'care taker' in value or 'caregiver' in value or 'care giver' in value:
            return 'Caretaker'
        return ''

    def clean_staff_id(self):
        staff_id = self.cleaned_data.get('staff_id')
        if staff_id:
            staff_id = staff_id.strip().upper()
            if self.instance.pk:
                if StaffMember.objects.exclude(pk=self.instance.pk).filter(staff_id=staff_id).exists():
                    raise forms.ValidationError('A staff member with this ID already exists.')
            else:
                if StaffMember.objects.filter(staff_id=staff_id).exists():
                    raise forms.ValidationError('A staff member with this ID already exists.')
        return staff_id

    def clean_salary(self):
        salary = self.cleaned_data.get('salary')
        if salary and salary < 0:
            raise forms.ValidationError('Salary cannot be negative.')
        return salary

    def clean(self):
        cleaned_data = super().clean()
        if cleaned_data.get('position') != 'Doctor':
            cleaned_data['specialization'] = ''
            cleaned_data['medical_license'] = ''
        if (
            self._normalize_position(cleaned_data.get('position')) == 'Teacher'
            and cleaned_data.get('max_child_assignments') is None
        ):
            self.add_error(
                'max_child_assignments',
                'Set the maximum class size before saving a teacher.',
            )
        return cleaned_data


class StaffPhotoForm(forms.Form):
    photo = forms.ImageField(
        label='Profile picture',
        widget=forms.ClearableFileInput(attrs={
            'class': 'form-control',
            'accept': 'image/*',
        }),
    )
