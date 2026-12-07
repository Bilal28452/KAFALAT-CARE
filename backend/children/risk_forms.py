from django import forms

from .models import ChildRiskReview


class ChildRiskReviewForm(forms.Form):
    recommended_level = forms.ChoiceField(
        choices=ChildRiskReview.RISK_LEVEL_CHOICES,
        label='Staff recommendation for the administrator',
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    override_reason = forms.CharField(
        required=False,
        max_length=500,
        label='Reason for a recommendation different from the AI suggestion',
        widget=forms.Textarea(attrs={
            'class': 'form-control',
            'rows': 3,
            'maxlength': 500,
        }),
    )
    reviewer_notes = forms.CharField(
        required=False,
        max_length=1000,
        label='Review notes',
        widget=forms.Textarea(attrs={
            'class': 'form-control',
            'rows': 3,
            'maxlength': 1000,
        }),
    )

    def __init__(self, *args, suggested_level, **kwargs):
        self.suggested_level = suggested_level
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned_data = super().clean()
        if (
            cleaned_data.get('recommended_level') != self.suggested_level
            and not cleaned_data.get('override_reason', '').strip()
        ):
            self.add_error(
                'override_reason',
                'Add a reason when recommending a level different from the AI suggestion.',
            )
        return cleaned_data


class ChildRiskAdminDecisionForm(forms.Form):
    DECISION_CHOICES = [
        ('approve', 'Approve recommendation'),
        ('reject', 'Reject recommendation'),
    ]

    decision = forms.ChoiceField(
        choices=DECISION_CHOICES,
        label='Administrator decision',
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    final_level = forms.ChoiceField(
        choices=ChildRiskReview.RISK_LEVEL_CHOICES,
        required=False,
        label='Final level if approved',
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    admin_reason = forms.CharField(
        required=False,
        max_length=1000,
        label='Reason for changing or rejecting the recommendation',
        widget=forms.Textarea(attrs={
            'class': 'form-control',
            'rows': 3,
            'maxlength': 1000,
        }),
    )
    admin_notes = forms.CharField(
        required=False,
        max_length=1000,
        label='Administrator notes',
        widget=forms.Textarea(attrs={
            'class': 'form-control',
            'rows': 3,
            'maxlength': 1000,
        }),
    )

    def __init__(self, *args, staff_recommended_level, **kwargs):
        self.staff_recommended_level = staff_recommended_level
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned_data = super().clean()
        decision = cleaned_data.get('decision')
        final_level = cleaned_data.get('final_level')
        reason = cleaned_data.get('admin_reason', '').strip()
        if decision == 'reject' and not reason:
            self.add_error('admin_reason', 'Give a reason when rejecting the recommendation.')
        elif decision == 'approve' and not final_level:
            self.add_error('final_level', 'Choose the final level to approve.')
        elif (
            decision == 'approve'
            and final_level != self.staff_recommended_level
            and not reason
        ):
            self.add_error(
                'admin_reason',
                'Give a reason when changing the staff recommendation.',
            )
        return cleaned_data


class ChildRiskClinicalReviewForm(forms.Form):
    clinical_follow_up = forms.CharField(
        max_length=1000,
        label='Clinical follow-up decision',
        help_text='Record the next step you judge appropriate, or state that no additional clinical follow-up is needed.',
        widget=forms.Textarea(attrs={
            'class': 'form-control',
            'rows': 3,
            'maxlength': 1000,
        }),
    )
    clinical_review_notes = forms.CharField(
        required=False,
        max_length=1000,
        label='Clinical review notes',
        widget=forms.Textarea(attrs={
            'class': 'form-control',
            'rows': 3,
            'maxlength': 1000,
        }),
    )
