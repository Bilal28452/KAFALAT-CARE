from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from accounts.models import AccountProfile
from .models import Child, HealthRecord, EducationRecord, Course, EducationResult, EDUCATION_LEVEL_CHOICES


def add_unavailable_staff_assignment_errors(form, field_name, staff_members, existing_staff_ids=()):
    from staff_management.coverage import is_staff_unavailable

    existing_staff_ids = set(existing_staff_ids)
    for staff_member in staff_members:
        if (
            staff_member
            and staff_member.pk not in existing_staff_ids
            and is_staff_unavailable(staff_member)
        ):
            form.add_error(
                field_name,
                f'{staff_member.staff_id} is currently on leave today. '
                'Choose another staff member; temporary leave cover must be assigned through Staff Coverage.',
            )


def add_staff_capacity_errors(
    form,
    field_name,
    staff_members,
    role,
    existing_staff_ids=(),
    child_id=None,
):
    from staff_management.coverage import child_assignment_capacity_error

    existing_staff_ids = set(existing_staff_ids)
    seen_staff_ids = set()
    for staff_member in staff_members:
        if not staff_member or staff_member.pk in seen_staff_ids:
            continue
        seen_staff_ids.add(staff_member.pk)
        error = child_assignment_capacity_error(
            staff_member,
            role,
            child_id=child_id,
            already_assigned=staff_member.pk in existing_staff_ids,
        )
        if error:
            form.add_error(field_name, error)


class ChildForm(forms.ModelForm):
    """Form for creating and updating Child records"""

    education_level = forms.ChoiceField(
        label='Class / Education Level',
        required=False,
        choices=[('', 'Select a class or level')] + EDUCATION_LEVEL_CHOICES,
        widget=forms.Select(attrs={'class': 'form-select'}),
    )

    create_portal_account = forms.BooleanField(
        required=False,
        label='Create a new portal login for this child',
    )
    portal_username = forms.CharField(max_length=150, required=False, label='Login username')
    portal_email = forms.EmailField(max_length=254, required=False, label='Login email')
    portal_password = forms.CharField(
        required=False,
        strip=False,
        label='Login password',
        widget=forms.PasswordInput(attrs={'autocomplete': 'new-password'}),
    )
    portal_password_confirm = forms.CharField(
        required=False,
        strip=False,
        label='Confirm login password',
        widget=forms.PasswordInput(attrs={'autocomplete': 'new-password'}),
    )

    support_needs = forms.MultipleChoiceField(
        choices=Child.SUPPORT_NEED_CHOICES,
        required=False,
        widget=forms.CheckboxSelectMultiple,
        label='Support need categories',
    )
    
    class Meta:
        model = Child
        fields = [
            'child_id', 'full_name', 'photo', 'date_of_birth', 'gender',
            'portal_user',
            'health_status', 'priority_level', 'support_needs', 'needs_summary',
            'monthly_support_need', 'education_level', 'sponsor_status',
            'emergency_contact', 'admission_date', 'primary_doctor', 'doctors', 'caretakers',
        ]
        widgets = {
            'child_id': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'e.g., CH001'
            }),
            'full_name': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Enter full name'
            }),
            'photo': forms.ClearableFileInput(attrs={
                'class': 'form-control',
                'accept': 'image/*'
            }),
            'date_of_birth': forms.DateInput(attrs={
                'class': 'form-control',
                'type': 'date'
            }),
            'gender': forms.Select(attrs={
                'class': 'form-select'
            }),
            'health_status': forms.Select(attrs={
                'class': 'form-select'
            }),
            'priority_level': forms.Select(attrs={'class': 'form-select'}),
            'needs_summary': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 4,
                'placeholder': 'Describe the current support need in non-identifying terms.',
            }),
            'monthly_support_need': forms.NumberInput(attrs={
                'class': 'form-control',
                'min': '0',
                'step': '0.01',
                'placeholder': 'Optional monthly estimate in PKR',
            }),
            'education_level': forms.Select(attrs={'class': 'form-select'}),
            'sponsor_status': forms.Select(attrs={
                'class': 'form-select'
            }),
            'emergency_contact': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Emergency contact number'
            }),
            'admission_date': forms.DateInput(attrs={
                'class': 'form-control',
                'type': 'date'
            }),
            'primary_doctor': forms.Select(attrs={'class': 'form-select'}),
            'doctors': forms.SelectMultiple(attrs={
                'class': 'form-select',
                'size': 5,
            }),
            'caretakers': forms.SelectMultiple(attrs={
                'class': 'form-select',
                'size': 5,
            }),
        }
        labels = {
            'child_id': 'Child ID',
            'full_name': 'Full Name',
            'date_of_birth': 'Date of Birth',
            'gender': 'Gender',
            'health_status': 'Health Status',
            'priority_level': 'Support Priority',
            'needs_summary': 'Support Needs Summary',
            'monthly_support_need': 'Estimated Monthly Support (PKR)',
            'education_level': 'Education Level',
            'sponsor_status': 'Sponsorship Status',
            'emergency_contact': 'Emergency Contact',
            'admission_date': 'Admission Date',
            'primary_doctor': 'Primary Doctor',
            'doctors': 'Assigned Doctors',
            'caretakers': 'Assigned Care Takers',
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['portal_user'].queryset = get_user_model().objects.filter(
            account_profile__role=AccountProfile.ROLE_CHILD,
        ).filter(
            Q(child_portal_profile__isnull=True)
            | Q(pk=self.instance.portal_user_id if self.instance.pk else None),
        ).order_by('username')
        self.fields['portal_user'].required = False
        self.fields['portal_user'].label = 'Child Portal Account'
        self.fields['portal_user'].help_text = 'Select a Child-role account to let it sign in and view this child’s school information.'
        self.fields['portal_user'].widget.attrs.update({'class': 'form-select'})
        existing_level = self.instance.education_level if self.instance.pk else ''
        valid_levels = {value for value, _ in EDUCATION_LEVEL_CHOICES}
        if existing_level and existing_level not in valid_levels:
            # Keep older free-text values selectable while new admissions use the shared list.
            self.fields['education_level'].choices = list(self.fields['education_level'].choices) + [
                (existing_level, f'{existing_level} (existing value)'),
            ]
        self.fields['create_portal_account'].widget.attrs.update({'class': 'form-check-input'})
        for field_name in ('portal_username', 'portal_email', 'portal_password', 'portal_password_confirm'):
            self.fields[field_name].widget.attrs.update({'class': 'form-control'})
        from staff_management.models import StaffMember
        self.fields['doctors'].queryset = StaffMember.objects.filter(
            position__icontains='doctor',
            employment_status='active',
        ).order_by('staff_id')
        primary_doctor_choices = Q(
            position__icontains='doctor',
            employment_status='active',
            user__is_active=True,
            user__account_profile__role='staff',
        )
        if self.instance.pk and self.instance.primary_doctor_id:
            primary_doctor_choices |= Q(pk=self.instance.primary_doctor_id)
        self.fields['primary_doctor'].queryset = StaffMember.objects.filter(
            primary_doctor_choices,
        ).select_related('user').order_by('staff_id')
        self.fields['primary_doctor'].empty_label = 'Select a primary doctor'
        self.fields['caretakers'].queryset = StaffMember.objects.filter(
            Q(position__icontains='caretaker')
            | Q(position__icontains='care taker')
            | Q(position__icontains='caregiver'),
            employment_status='active',
        ).order_by('staff_id')
        from staff_management.coverage import staff_assignment_option_labels
        from staff_management.models import StaffCoverage

        for field_name, role in (
            ('primary_doctor', StaffCoverage.ROLE_DOCTOR),
            ('doctors', StaffCoverage.ROLE_DOCTOR),
            ('caretakers', StaffCoverage.ROLE_CARETAKER),
        ):
            labels = staff_assignment_option_labels(self.fields[field_name].queryset, role)
            self.fields[field_name].label_from_instance = lambda staff, labels=labels: labels[staff.pk]

    def clean_child_id(self):
        child_id = self.cleaned_data.get('child_id')
        if child_id:
            child_id = child_id.strip().upper()
            if self.instance.pk:
                if Child.objects.exclude(pk=self.instance.pk).filter(child_id=child_id).exists():
                    raise forms.ValidationError('A child with this ID already exists.')
            else:
                if Child.objects.filter(child_id=child_id).exists():
                    raise forms.ValidationError('A child with this ID already exists.')
        return child_id

    def clean(self):
        cleaned_data = super().clean()
        primary_doctor = cleaned_data.get('primary_doctor')
        add_unavailable_staff_assignment_errors(
            self,
            'primary_doctor',
            [primary_doctor] if primary_doctor else [],
            {self.instance.primary_doctor_id} if self.instance.pk and self.instance.primary_doctor_id else set(),
        )
        from staff_management.models import StaffCoverage

        existing_doctor_ids = set(self.instance.doctors.values_list('pk', flat=True)) if self.instance.pk else set()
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
        add_unavailable_staff_assignment_errors(
            self,
            'doctors',
            cleaned_data.get('doctors') or [],
            existing_doctor_ids,
        )
        add_staff_capacity_errors(
            self,
            'doctors',
            cleaned_data.get('doctors') or [],
            StaffCoverage.ROLE_DOCTOR,
            existing_doctor_ids,
            self.instance.pk,
        )
        existing_caretaker_ids = (
            set(self.instance.caretakers.values_list('pk', flat=True))
            if self.instance.pk else set()
        )
        add_unavailable_staff_assignment_errors(
            self,
            'caretakers',
            cleaned_data.get('caretakers') or [],
            existing_caretaker_ids,
        )
        add_staff_capacity_errors(
            self,
            'caretakers',
            cleaned_data.get('caretakers') or [],
            StaffCoverage.ROLE_CARETAKER,
            existing_caretaker_ids,
            self.instance.pk,
        )
        if not cleaned_data.get('create_portal_account'):
            return cleaned_data

        if cleaned_data.get('portal_user'):
            self.add_error('portal_user', 'Choose an existing account or create a new one, not both.')
        username = (cleaned_data.get('portal_username') or '').strip()
        email = (cleaned_data.get('portal_email') or '').strip().lower()
        password = cleaned_data.get('portal_password') or ''
        confirmation = cleaned_data.get('portal_password_confirm') or ''
        User = get_user_model()

        if not username:
            self.add_error('portal_username', 'Enter a login username.')
        elif User.objects.filter(username__iexact=username).exists():
            self.add_error('portal_username', 'This username is already in use.')
        if not email:
            self.add_error('portal_email', 'Enter a login email address.')
        elif User.objects.filter(email__iexact=email).exists():
            self.add_error('portal_email', 'An account with this email already exists.')
        if not password:
            self.add_error('portal_password', 'Enter a login password.')
        elif password != confirmation:
            self.add_error('portal_password_confirm', 'The passwords do not match.')
        elif username and email:
            candidate = User(username=username, email=email, first_name=cleaned_data.get('full_name', ''))
            try:
                validate_password(password, user=candidate)
            except ValidationError as error:
                self.add_error('portal_password', error)

        cleaned_data['portal_username'] = username
        cleaned_data['portal_email'] = email
        return cleaned_data

    def save(self, commit=True):
        child = super().save(commit=False)
        if child.sponsor_status == 'sponsored':
            child.has_been_sponsored = True
        if not commit:
            return child

        with transaction.atomic():
            if self.cleaned_data.get('create_portal_account'):
                User = get_user_model()
                portal_user = User.objects.create_user(
                    username=self.cleaned_data['portal_username'],
                    email=self.cleaned_data['portal_email'],
                    password=self.cleaned_data['portal_password'],
                    first_name=child.full_name,
                    is_active=False,
                )
                AccountProfile.objects.create(
                    user=portal_user,
                    role=AccountProfile.ROLE_CHILD,
                )
                child.portal_user = portal_user
            child.save()
            self.save_m2m()
        return child


class HealthRecordForm(forms.ModelForm):
    """Form for creating and updating Health Records"""

    def clean_temperature_c(self):
        temperature = self.cleaned_data.get('temperature_c')
        if temperature is not None and not 30 <= temperature <= 45:
            raise forms.ValidationError('Enter a temperature between 30 and 45 °C.')
        return temperature
    
    class Meta:
        model = HealthRecord
        fields = [
            'child', 'record_type', 'last_checkup', 'next_checkup', 'doctor_name',
            'symptoms', 'diagnosis', 'blood_type', 'weight', 'height',
            'temperature_c',
            'vaccinations', 'current_medications', 'allergies', 'treatment_plan',
            'medical_history', 'status', 'priority_level', 'follow_up_due',
            'follow_up_status', 'notes_for_guardian'
        ]
        widgets = {
            'child': forms.Select(attrs={
                'class': 'form-select'
            }),
            'record_type': forms.Select(attrs={
                'class': 'form-select'
            }),
            'last_checkup': forms.DateInput(attrs={
                'class': 'form-control',
                'type': 'date'
            }),
            'next_checkup': forms.DateInput(attrs={
                'class': 'form-control',
                'type': 'date'
            }),
            'doctor_name': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': "Doctor's name"
            }),
            'blood_type': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'e.g., A+, B-, O+'
            }),
            'weight': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'e.g., 35 kg'
            }),
            'temperature_c': forms.NumberInput(attrs={
                'class': 'form-control',
                'placeholder': 'e.g., 37.0',
                'min': '30',
                'max': '45',
                'step': '0.1'
            }),
            'height': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'e.g., 140 cm'
            }),
            'symptoms': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 3,
                'placeholder': 'Describe symptoms or chief complaint'
            }),
            'diagnosis': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 3,
                'placeholder': "Doctor's diagnosis"
            }),
            'vaccinations': forms.Select(attrs={
                'class': 'form-select'
            }),
            'current_medications': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 2,
                'placeholder': 'List current medications'
            }),
            'allergies': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 2,
                'placeholder': 'List any allergies'
            }),
            'treatment_plan': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 3,
                'placeholder': 'Recommended treatment plan'
            }),
            'medical_history': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 3,
                'placeholder': 'Relevant medical history'
            }),
            'status': forms.Select(attrs={
                'class': 'form-select'
            }),
            'priority_level': forms.Select(attrs={
                'class': 'form-select'
            }),
            'follow_up_due': forms.DateInput(attrs={
                'class': 'form-control',
                'type': 'date'
            }),
            'follow_up_status': forms.Select(attrs={
                'class': 'form-select'
            }),
            'notes_for_guardian': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 2,
                'placeholder': 'Notes to share with guardian/parent'
            }),
        }
        labels = {
            'child': 'Select Child',
            'record_type': 'Record Type',
            'last_checkup': 'Checkup Date',
            'next_checkup': 'Next Checkup Date',
            'doctor_name': 'Doctor Name',
            'blood_type': 'Blood Type',
            'weight': 'Weight',
            'temperature_c': 'Temperature (°C)',
            'height': 'Height',
            'symptoms': 'Chief Complaint/Symptoms',
            'diagnosis': 'Diagnosis',
            'vaccinations': 'Vaccination Status',
            'current_medications': 'Current Medications',
            'allergies': 'Allergies',
            'treatment_plan': 'Treatment Plan',
            'medical_history': 'Medical History',
            'status': 'Health Status',
            'priority_level': 'Priority Level',
            'follow_up_due': 'Follow-up Due Date',
            'follow_up_status': 'Follow-up Status',
            'notes_for_guardian': 'Notes for Guardian',
        }


class DoctorHealthRecordForm(HealthRecordForm):
    class Meta(HealthRecordForm.Meta):
        fields = [
            'record_type', 'last_checkup', 'next_checkup', 'symptoms', 'diagnosis',
            'blood_type', 'weight', 'height', 'temperature_c', 'vaccinations',
            'current_medications', 'allergies', 'medical_history', 'status',
            'priority_level', 'follow_up_due', 'follow_up_status', 'treatment_plan',
            'notes_for_guardian',
        ]


class EducationRecordForm(forms.ModelForm):
    """Form for basic education information - ONE record per child"""
    
    class Meta:
        model = EducationRecord
        fields = [
            'child',
            'grade_level',
            'roll_number',
            'class_teacher',
            'admission_date_to_school',
            'academic_year',
        ]
        widgets = {
            'child': forms.Select(attrs={
                'class': 'form-select'
            }),
            'grade_level': forms.Select(attrs={
                'class': 'form-select'
            }),
            'roll_number': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'e.g., 101'
            }),
            'class_teacher': forms.Select(attrs={
                'class': 'form-select'
            }),
            'admission_date_to_school': forms.DateInput(attrs={
                'class': 'form-control',
                'type': 'date'
            }),
            'academic_year': forms.Select(attrs={
                'class': 'form-select'
            }),
        }
        labels = {
            'child': 'Child',
            'grade_level': 'Grade Level',
            'roll_number': 'Roll Number',
            'class_teacher': 'Class Teacher',
            'admission_date_to_school': 'Admission Date',
            'academic_year': 'Academic Year',
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Only show staff members who are teachers
        from staff_management.models import StaffMember
        self.fields['class_teacher'].queryset = StaffMember.objects.filter(
            Q(
                position__icontains='teacher',
                employment_status='active',
                user__is_active=True,
                user__account_profile__role=AccountProfile.ROLE_STAFF,
            )
            | Q(pk=self.instance.class_teacher_id if self.instance.pk else None)
        ).select_related('user').order_by('staff_id')
        from staff_management.coverage import staff_assignment_option_labels
        from staff_management.models import StaffCoverage

        labels = staff_assignment_option_labels(
            self.fields['class_teacher'].queryset,
            StaffCoverage.ROLE_TEACHER,
        )
        self.fields['class_teacher'].label_from_instance = lambda staff: labels[staff.pk]
        # Add empty label
        self.fields['class_teacher'].empty_label = "Select a teacher"

    def clean(self):
        cleaned_data = super().clean()
        class_teacher = cleaned_data.get('class_teacher')
        from staff_management.models import StaffCoverage

        add_unavailable_staff_assignment_errors(
            self,
            'class_teacher',
            [class_teacher] if class_teacher else [],
            {self.instance.class_teacher_id} if self.instance.pk and self.instance.class_teacher_id else set(),
        )
        add_staff_capacity_errors(
            self,
            'class_teacher',
            [class_teacher] if class_teacher else [],
            StaffCoverage.ROLE_TEACHER,
            {self.instance.class_teacher_id} if self.instance.pk and self.instance.class_teacher_id else set(),
            self.instance.child_id if self.instance.pk else None,
        )
        return cleaned_data


class CourseForm(forms.ModelForm):
    class Meta:
        model = Course
        fields = ['title', 'code', 'description']
        widgets = {
            'title': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Course title'}),
            'code': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Course code'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': 'Course description'}),
        }
        labels = {
            'title': 'Course Title',
            'code': 'Course Code',
            'description': 'Description',
        }


# TeacherForm is REMOVED because Teacher is now handled by StaffMember model


class EducationResultForm(forms.ModelForm):
    class Meta:
        model = EducationResult
        fields = ['child', 'course', 'teacher', 'term', 'score', 'remarks']
        widgets = {
            'child': forms.Select(attrs={'class': 'form-select'}),
            'course': forms.Select(attrs={'class': 'form-select'}),
            'teacher': forms.Select(attrs={'class': 'form-select'}),
            'term': forms.Select(attrs={'class': 'form-select'}),
            'score': forms.NumberInput(attrs={
                'class': 'form-control', 
                'placeholder': '0-100', 
                'min': '0', 
                'max': '100', 
                'step': '0.01'
            }),
            'remarks': forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': 'Optional remarks'}),
        }
        labels = {
            'child': 'Child',
            'course': 'Course',
            'teacher': 'Teacher who recorded this result',
            'term': 'Term',
            'score': 'Score (0-100)',
            'remarks': 'Remarks',
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Only show staff members who are teachers
        from staff_management.models import StaffMember
        self.fields['teacher'].queryset = StaffMember.objects.filter(
            position__icontains='teacher',
        ).select_related('user').order_by('staff_id')
        self.fields['teacher'].empty_label = "Select a teacher"
        self.fields['teacher'].help_text = 'Select the teacher responsible for this result.'

    def clean_score(self):
        score = self.cleaned_data.get('score')
        if score is not None and (score < 0 or score > 100):
            raise forms.ValidationError('Enter a score between 0 and 100.')
        return score
