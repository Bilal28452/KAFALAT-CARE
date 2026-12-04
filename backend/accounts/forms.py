from django import forms
from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.forms import UserCreationForm
from django.core.exceptions import ValidationError

from .cnic import CNIC_REQUIRED_ROLES, normalize_cnic
from .models import AccountProfile
from .approval import ACCOUNT_APPROVAL_PENDING_MESSAGE


User = get_user_model()


class AdminSignupForm(UserCreationForm):
    first_name = forms.CharField(max_length=150)
    email = forms.EmailField()
    role = forms.ChoiceField(choices=AccountProfile.ROLE_CHOICES)
    phone = forms.CharField(max_length=30, required=False)
    cnic = forms.CharField(max_length=20, required=False)

    class Meta:
        model = User
        fields = ('first_name', 'username', 'email', 'role', 'phone', 'cnic', 'password1', 'password2')

    def clean_email(self):
        email = self.cleaned_data['email'].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError('An account with this email already exists.')
        return email

    def clean(self):
        cleaned_data = super().clean()
        role = cleaned_data.get('role')
        try:
            cleaned_data['cnic'] = normalize_cnic(
                cleaned_data.get('cnic'),
                required=role in CNIC_REQUIRED_ROLES,
            )
        except ValidationError as error:
            self.add_error('cnic', error)
        return cleaned_data

    def save(self, commit=True):
        user = super().save(commit=False)
        user.email = self.cleaned_data['email']
        user.first_name = self.cleaned_data['first_name']
        user.is_staff = self.cleaned_data['role'] == AccountProfile.ROLE_ADMIN
        user.is_active = False

        if commit:
            user.save()
            AccountProfile.objects.create(
                user=user,
                role=self.cleaned_data['role'],
                phone=self.cleaned_data.get('phone', ''),
                cnic=self.cleaned_data.get('cnic', ''),
            )

        return user


class UserProfileForm(forms.Form):
    first_name = forms.CharField(
        max_length=150,
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control'}),
    )
    last_name = forms.CharField(
        max_length=150,
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control'}),
    )
    email = forms.EmailField(
        widget=forms.EmailInput(attrs={'class': 'form-control'}),
    )
    phone = forms.CharField(
        max_length=30,
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control'}),
    )
    cnic = forms.CharField(
        max_length=20,
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control'}),
    )

    def __init__(self, *args, user, **kwargs):
        self.user = user
        initial = kwargs.pop('initial', {})
        initial.update({
            'first_name': user.first_name,
            'last_name': user.last_name,
            'email': user.email,
            'phone': user.account_profile.phone,
            'cnic': user.account_profile.cnic,
        })
        super().__init__(*args, initial=initial, **kwargs)

    def clean_email(self):
        email = self.cleaned_data['email'].strip()
        if User.objects.filter(email__iexact=email).exclude(pk=self.user.pk).exists():
            raise forms.ValidationError('An account with this email already exists.')
        return email


class AdminLoginForm(forms.Form):
    email = forms.EmailField(label='Email Address')
    role = forms.ChoiceField(choices=AccountProfile.ROLE_CHOICES)
    password = forms.CharField(widget=forms.PasswordInput)
    remember = forms.BooleanField(required=False)

    def __init__(self, request=None, *args, allow_child=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.request = request
        self.user = None
        self.awaiting_approval = False
        if allow_child:
            self.fields['role'].choices = [(AccountProfile.ROLE_CHILD, 'Child')]
        else:
            self.fields['role'].choices = [
                choice for choice in AccountProfile.ROLE_CHOICES
                if choice[0] != AccountProfile.ROLE_CHILD
            ]

    def clean(self):
        cleaned_data = super().clean()
        email = cleaned_data.get('email')
        role = cleaned_data.get('role')
        password = cleaned_data.get('password')

        if not email or not role or not password:
            return cleaned_data

        users = User.objects.filter(email__iexact=email.strip())
        if not users.exists():
            raise forms.ValidationError('Invalid email or password.')

        self.user = None
        for user in users:
            if not user.is_active:
                if user.last_login is None and user.check_password(password):
                    profile = AccountProfile.objects.filter(user=user).first()
                    if profile and profile.role == role:
                        self.awaiting_approval = True
                continue

            authenticated = authenticate(
                self.request,
                username=user.get_username(),
                password=password,
            )
            if authenticated is not None:
                self.user = authenticated
                break

        if self.user is None:
            if self.awaiting_approval:
                raise forms.ValidationError(ACCOUNT_APPROVAL_PENDING_MESSAGE)
            raise forms.ValidationError('Invalid email or password.')

        profile = AccountProfile.objects.filter(user=self.user).first()
        if profile is None and self.user.is_superuser and role == AccountProfile.ROLE_ADMIN:
            profile = AccountProfile.objects.create(
                user=self.user,
                role=AccountProfile.ROLE_ADMIN,
            )
        if profile is None:
            raise forms.ValidationError('This account does not have an assigned role.')

        if profile.role != role:
            raise forms.ValidationError('The selected role does not match this account.')

        if role == AccountProfile.ROLE_CHILD:
            from children.models import Child

            if not Child.objects.filter(portal_user=self.user).exists():
                raise forms.ValidationError('This child login has not been linked to a child record yet. Please contact the administrator.')

        if role == AccountProfile.ROLE_STAFF:
            from staff_management.access import get_active_staff_member

            if get_active_staff_member(self.user) is None:
                raise forms.ValidationError('An active staff profile must be linked to this account.')

        return cleaned_data
