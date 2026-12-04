from django import forms

from .models import ChildRiskReview


class ChildRiskReviewForm(forms.Form):
    final_level = forms.ChoiceField(
        choices=ChildRiskReview.RISK_LEVEL_CHOICES,
        label='Staff-reviewed level',
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    override_reason = forms.CharField(
        required=False,
        max_length=500,
        label='Reason for changing the suggested level',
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
            cleaned_data.get('final_level') != self.suggested_level
            and not cleaned_data.get('override_reason', '').strip()
        ):
            self.add_error(
                'override_reason',
                'Add a reason when changing the suggested level.',
            )
        return cleaned_data
