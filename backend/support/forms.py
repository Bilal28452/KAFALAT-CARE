from django import forms

from donations.models import Donation
from sponsorships.models import Sponsorship

from .constants import (
    ALL_CATEGORY_CHOICES,
    ADMIN_ROLE_FILTER_CHOICES,
    CATEGORY_CHOICES_BY_ROLE,
    PRIORITY_CHOICES,
    STATUS_CHOICES,
)
from .models import SupportTicket
from .permissions import admin_user_queryset


class SupportTicketCreateForm(forms.Form):
    subject = forms.CharField(
        max_length=160,
        widget=forms.TextInput(attrs={'class': 'form-control'}),
    )
    category = forms.ChoiceField(
        choices=(),
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    related_donation = forms.ModelChoiceField(
        queryset=Donation.objects.none(),
        required=False,
        label='Related donation (optional)',
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    related_sponsorship = forms.ModelChoiceField(
        queryset=Sponsorship.objects.none(),
        required=False,
        label='Related sponsorship (optional)',
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    body = forms.CharField(
        max_length=4000,
        label='Message',
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 5}),
    )
    urgent_flag = forms.BooleanField(
        required=False,
        label='Flag this ticket as urgent',
        help_text='An admin will review the priority. This flag does not set the ticket priority.',
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}),
    )

    def __init__(self, *args, requester_role, requester, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['category'].choices = CATEGORY_CHOICES_BY_ROLE[requester_role]
        if requester_role == 'donor':
            self.fields['related_donation'].queryset = Donation.objects.filter(
                donor=requester,
            ).order_by('-created_at')
            self.fields.pop('related_sponsorship')
        elif requester_role == 'sponsor':
            self.fields['related_sponsorship'].queryset = Sponsorship.objects.filter(
                sponsor=requester,
            ).order_by('-created_at')
            self.fields.pop('related_donation')
        else:
            self.fields.pop('related_donation')
            self.fields.pop('related_sponsorship')

    def clean_subject(self):
        subject = self.cleaned_data['subject'].strip()
        if not subject:
            raise forms.ValidationError('Enter a subject.')
        return subject

    def clean_body(self):
        body = self.cleaned_data['body'].strip()
        if not body:
            raise forms.ValidationError('Enter a message.')
        return body


class SupportReplyForm(forms.Form):
    body = forms.CharField(
        max_length=4000,
        label='Reply',
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 4}),
    )

    def clean_body(self):
        body = self.cleaned_data['body'].strip()
        if not body:
            raise forms.ValidationError('Enter a reply.')
        return body


class SupportUrgencyForm(forms.Form):
    urgent_flag = forms.BooleanField(
        required=False,
        label='Flag this ticket as urgent',
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}),
    )


class SupportAdminMessageForm(forms.Form):
    body = forms.CharField(
        max_length=4000,
        label='Message',
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 4}),
    )
    is_internal_note = forms.BooleanField(
        required=False,
        label='Internal note (visible only to admins)',
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}),
    )

    def clean_body(self):
        body = self.cleaned_data['body'].strip()
        if not body:
            raise forms.ValidationError('Enter a message or internal note.')
        return body


class SupportAdminTicketForm(forms.ModelForm):
    assigned_admin = forms.ModelChoiceField(
        queryset=admin_user_queryset(),
        required=False,
        empty_label='Unassigned',
        widget=forms.Select(attrs={'class': 'form-select'}),
    )

    class Meta:
        model = SupportTicket
        fields = ('status', 'priority', 'assigned_admin')
        widgets = {
            'status': forms.Select(attrs={'class': 'form-select'}),
            'priority': forms.Select(attrs={'class': 'form-select'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['priority'].help_text = (
            'A requester urgent flag starts the priority at Urgent. Saving this form confirms the admin priority.'
        )


class SupportTicketFilterForm(forms.Form):
    role = forms.ChoiceField(
        required=False,
        choices=(('', 'All roles'), *ADMIN_ROLE_FILTER_CHOICES),
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    category = forms.ChoiceField(
        required=False,
        choices=(('', 'All categories'), *ALL_CATEGORY_CHOICES),
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    status = forms.ChoiceField(
        required=False,
        choices=(('', 'All statuses'), *STATUS_CHOICES),
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    priority = forms.ChoiceField(
        required=False,
        choices=(('', 'All priorities'), *PRIORITY_CHOICES),
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    search = forms.CharField(
        required=False,
        max_length=100,
        widget=forms.SearchInput(attrs={'class': 'form-control', 'placeholder': 'Search tickets or senders'}),
    )
    unread = forms.BooleanField(
        required=False,
        label='Unread only',
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}),
    )
