from django import forms
from django.core.exceptions import ValidationError
from django.db.models import Q
from accounts.cnic import normalize_cnic
from accounts.models import AccountProfile
from staff_management.access import is_caretaker
from staff_management.models import StaffMember

from .models import ChildNeedsContribution, Sponsorship
from children.models import Child


class SponsorshipForm(forms.ModelForm):
    """Form for creating and updating Sponsorship records"""

    cnic = forms.CharField(
        max_length=20,
        required=True,
        label='CNIC',
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'CNIC (e.g., 12345-1234567-1)',
            'required': 'required',
            'maxlength': '15',
            'inputmode': 'numeric',
        }),
    )

    support_interests = forms.MultipleChoiceField(
        choices=Child.SUPPORT_NEED_CHOICES,
        required=False,
        label='Sponsor support interests',
        widget=forms.CheckboxSelectMultiple,
    )

    status_change_reason = forms.CharField(
        required=False,
        max_length=150,
        label='Reason for status change',
        widget=forms.Textarea(attrs={
            'class': 'form-control',
            'rows': 3,
            'placeholder': 'Explain why the sponsorship status is changing. The sponsor will be notified.',
        }),
    )
    
    class Meta:
        model = Sponsorship
        fields = [
            'sponsor_code', 'sponsor_name', 'cnic', 'phone', 'email',
            'child', 'support_interests', 'support_notes', 'monthly_amount', 'start_date', 'payment_method',
            'last_payment_date', 'next_payment_date', 'status', 'status_change_reason'
        ]
        widgets = {
            'sponsor_code': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'e.g., SP001'
            }),
            'sponsor_name': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Sponsor full name'
            }),
            'cnic': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'CNIC (e.g., 12345-1234567-1)'
            }),
            'phone': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Phone number'
            }),
            'email': forms.EmailInput(attrs={
                'class': 'form-control',
                'placeholder': 'Email address'
            }),
            'child': forms.Select(attrs={
                'class': 'form-select'
            }),
            'monthly_amount': forms.NumberInput(attrs={
                'class': 'form-control',
                'placeholder': 'Monthly amount in PKR',
                'min': '0',
                'step': '0.01'
            }),
            'start_date': forms.DateInput(attrs={
                'class': 'form-control',
                'type': 'date'
            }),
            'payment_method': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'e.g., Bank Transfer, JazzCash'
            }),
            'last_payment_date': forms.DateInput(attrs={
                'class': 'form-control',
                'type': 'date'
            }),
            'next_payment_date': forms.DateInput(attrs={
                'class': 'form-control',
                'type': 'date'
            }),
            'status': forms.Select(attrs={
                'class': 'form-select'
            }),
        }
        labels = {
            'sponsor_code': 'Sponsor Code',
            'sponsor_name': 'Sponsor Name',
            'cnic': 'CNIC',
            'phone': 'Phone Number',
            'email': 'Email Address',
            'child': 'Sponsored Child',
            'monthly_amount': 'Monthly Amount (PKR)',
            'start_date': 'Start Date',
            'payment_method': 'Payment Method',
            'last_payment_date': 'Last Payment Date',
            'next_payment_date': 'Next Payment Date',
            'status': 'Status',
        }
        help_texts = {
            'support_notes': 'Optional. Describe support preferences only; do not include private or identifying information.',
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.pk:
            self.fields['child'].queryset = Child.objects.filter(
                sponsor_status='available',
                has_been_sponsored=False,
            )
        else:
            self.fields['child'].queryset = Child.objects.filter(
                Q(pk=self.instance.child_id)
                | Q(sponsor_status='available', has_been_sponsored=False)
            )

    def clean_cnic(self):
        try:
            return normalize_cnic(self.cleaned_data.get('cnic'), required=True)
        except ValidationError as error:
            raise forms.ValidationError(error.messages)

    def clean_sponsor_code(self):
        sponsor_code = self.cleaned_data.get('sponsor_code')
        if sponsor_code:
            sponsor_code = sponsor_code.strip().upper()
            # Check for duplicate only if creating new or changing code
            if self.instance.pk:
                if Sponsorship.objects.exclude(pk=self.instance.pk).filter(sponsor_code=sponsor_code).exists():
                    raise forms.ValidationError('A sponsorship with this code already exists.')
            else:
                if Sponsorship.objects.filter(sponsor_code=sponsor_code).exists():
                    raise forms.ValidationError('A sponsorship with this code already exists.')
        return sponsor_code

    def clean_monthly_amount(self):
        amount = self.cleaned_data.get('monthly_amount')
        if amount and amount <= 0:
            raise forms.ValidationError('Monthly amount must be greater than zero.')
        return amount

    def clean_child(self):
        child = self.cleaned_data.get('child')
        if child:
            if child.has_been_sponsored and child != self.instance.child:
                raise forms.ValidationError('This child has already been sponsored and cannot be selected again.')
            if self.instance.pk:
                if child.sponsor_status == 'sponsored' and child != self.instance.child:
                    raise forms.ValidationError('This child is already sponsored by someone else.')
            else:
                if child.sponsor_status == 'sponsored':
                    raise forms.ValidationError('This child is already sponsored.')
        return child

    def clean(self):
        cleaned_data = super().clean()
        active_statuses = ['pending', 'active', 'paused']
        new_status = cleaned_data.get('status')
        reason = cleaned_data.get('status_change_reason', '').strip()
        if (
            self.instance.pk
            and new_status
            and new_status != self.instance.status
            and 'status_change_reason' in cleaned_data
            and len(reason) < 5
        ):
            self.add_error('status_change_reason', 'Enter a reason of at least 5 characters so the sponsor understands this change.')

        if (
            self.instance.pk
            and self.instance.sponsor_id
            and new_status in active_statuses
            and Sponsorship.objects.filter(
                sponsor_id=self.instance.sponsor_id,
                status__in=active_statuses,
            ).exclude(pk=self.instance.pk).exists()
        ):
            self.add_error('status', 'This sponsor account already has a pending or current sponsorship.')
        return cleaned_data


class SponsorMessageForm(forms.Form):
    staff = forms.ModelChoiceField(
        queryset=StaffMember.objects.none(),
        label='Choose an active staff member',
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    body = forms.CharField(
        max_length=4000,
        label='Message',
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
    )

    def __init__(self, *args, assigned_staff=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['staff'].queryset = StaffMember.objects.none()
        self.fields['staff'].required = False
        if (
            assigned_staff
            and is_caretaker(assigned_staff)
            and assigned_staff.employment_status == 'active'
            and assigned_staff.user_id
            and assigned_staff.user.is_active
        ):
            self.fields['staff'].required = True
            self.fields['staff'].queryset = StaffMember.objects.filter(
                employment_status='active',
                user__isnull=False,
                user__account_profile__role=AccountProfile.ROLE_STAFF,
                pk=assigned_staff.pk,
            ).select_related('user').order_by('staff_id')
            self.fields['staff'].initial = assigned_staff.pk
            self.fields['staff'].label = 'Your current caretaker contact'
        else:
            self.fields['staff'].label = 'Caretaker contact unavailable'
            self.fields['staff'].help_text = (
                'A caretaker is on leave and no active cover is available. Contact the care team administrator.'
            )

    def clean_body(self):
        body = self.cleaned_data['body'].strip()
        if not body:
            raise forms.ValidationError('Enter a message.')
        return body


class ChildNeedsContributionForm(forms.ModelForm):
    class Meta:
        model = ChildNeedsContribution
        fields = ['title', 'details', 'amount']
        widgets = {
            'title': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'For example, school books or winter clothing',
                'maxlength': '120',
            }),
            'details': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 3,
                'placeholder': 'Describe what this contribution will support',
                'maxlength': '1000',
            }),
            'amount': forms.NumberInput(attrs={
                'class': 'form-control',
                'min': '100',
                'step': '0.01',
                'placeholder': 'Amount in PKR',
            }),
        }
        labels = {
            'title': 'Purpose',
            'details': 'Details',
            'amount': 'One-time amount (PKR)',
        }
        help_texts = {
            'amount': 'Minimum online contribution: PKR 100. This is a one-time payment.',
        }

    def clean_title(self):
        title = self.cleaned_data['title'].strip()
        if not title:
            raise forms.ValidationError('Enter what the contribution will support.')
        return title

    def clean_details(self):
        details = self.cleaned_data['details'].strip()
        if not details:
            raise forms.ValidationError('Add a short explanation for this contribution.')
        return details

    def clean_amount(self):
        amount = self.cleaned_data['amount']
        if amount < 100:
            raise forms.ValidationError('The minimum online contribution is PKR 100.')
        return amount
