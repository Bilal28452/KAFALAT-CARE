import secrets
from datetime import timedelta

from allauth.decorators import rate_limit

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import check_password, make_password
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.forms import PasswordChangeForm, PasswordResetForm, SetPasswordForm
from django.core.mail import EmailMultiAlternatives
from django.shortcuts import redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from ..forms import AdminLoginForm, AdminSignupForm, UserProfileForm
from ..models import AccountProfile
from ..approval import (
    ACCOUNT_APPROVAL_PENDING_MESSAGE,
    account_login_url,
    notify_admins_of_account_request,
)
from ..rate_limiting import (
    clear_login_failures,
    login_failure_is_limited,
    login_rate_limited_response,
    record_login_failure,
)


PASSWORD_RESET_CHALLENGE_KEY = 'password_reset_code_challenge'
PASSWORD_RESET_CODE_TTL = timedelta(minutes=10)
PASSWORD_RESET_CODE_MAX_ATTEMPTS = 5


class PasswordResetCodeForm(SetPasswordForm):
    verification_code = forms.RegexField(
        regex=r'^[0-9]{6}$',
        label='Verification code',
        error_messages={'invalid': 'Enter the six-digit verification code.'},
    )

    def __init__(self, user, *args, **kwargs):
        super().__init__(user, *args, **kwargs)
        self.order_fields(['verification_code', 'new_password1', 'new_password2'])


@never_cache
def password_reset(request):
    if request.method == 'POST':
        form = PasswordResetForm(request.POST)
        if form.is_valid():
            users = list(
                get_user_model()._default_manager.filter(
                    email__iexact=form.cleaned_data['email'],
                    is_active=True,
                )
            )
            user = users[0] if len(users) == 1 else None
            code = f'{secrets.randbelow(1_000_000):06d}'

            if user:
                context = {'code': code}
                subject = render_to_string(
                    'accounts/password_reset_subject.txt',
                    context,
                ).strip()
                message = render_to_string(
                    'accounts/password_reset_email.txt',
                    context,
                )
                email = EmailMultiAlternatives(
                    subject,
                    message,
                    settings.DEFAULT_FROM_EMAIL,
                    [user.email],
                )
                email.attach_alternative(
                    render_to_string('accounts/password_reset_email.html', context),
                    'text/html',
                )
                email.send()

            request.session[PASSWORD_RESET_CHALLENGE_KEY] = {
                'user_id': user.pk if user else None,
                'email': user.email if user else '',
                'code_hash': make_password(code),
                'expires_at': int(
                    (timezone.now() + PASSWORD_RESET_CODE_TTL).timestamp()
                ),
                'attempts': 0,
            }
            return redirect('password_reset_verify')
    else:
        form = PasswordResetForm()

    return render(request, 'accounts/password_reset_form.html', {'form': form})


@never_cache
def password_reset_verify(request):
    challenge = request.session.get(PASSWORD_RESET_CHALLENGE_KEY)
    if not isinstance(challenge, dict):
        messages.error(request, 'Request a new verification code to reset your password.')
        return redirect('password_reset')

    try:
        expires_at = int(challenge['expires_at'])
    except (KeyError, TypeError, ValueError):
        request.session.pop(PASSWORD_RESET_CHALLENGE_KEY, None)
        messages.error(request, 'Request a new verification code to reset your password.')
        return redirect('password_reset')

    if int(timezone.now().timestamp()) >= expires_at:
        request.session.pop(PASSWORD_RESET_CHALLENGE_KEY, None)
        messages.error(request, 'That verification code expired. Request a new one.')
        return redirect('password_reset')

    user = None
    user_id = challenge.get('user_id')
    if user_id is not None:
        user = get_user_model()._default_manager.filter(pk=user_id).first()
        if (
            user is None
            or not user.is_active
            or user.email != challenge.get('email')
        ):
            request.session.pop(PASSWORD_RESET_CHALLENGE_KEY, None)
            messages.error(request, 'Request a new verification code to reset your password.')
            return redirect('password_reset')

    form = PasswordResetCodeForm(user or get_user_model()(), request.POST or None)
    if request.method == 'POST':
        code = request.POST.get('verification_code', '')
        if len(code) != 6 or any(character not in '0123456789' for character in code):
            form.add_error('verification_code', 'Enter the six-digit verification code.')
        elif not check_password(code, challenge.get('code_hash', '')) or user is None:
            attempts = challenge.get('attempts', 0)
            if not isinstance(attempts, int):
                attempts = 0
            attempts += 1
            if attempts >= PASSWORD_RESET_CODE_MAX_ATTEMPTS:
                request.session.pop(PASSWORD_RESET_CHALLENGE_KEY, None)
                messages.error(request, 'Too many incorrect attempts. Request a new code.')
                return redirect('password_reset')
            challenge['attempts'] = attempts
            request.session[PASSWORD_RESET_CHALLENGE_KEY] = challenge
            form.add_error('verification_code', 'That code is incorrect. Check your email and try again.')
        elif form.is_valid():
            form.save()
            request.session.pop(PASSWORD_RESET_CHALLENGE_KEY, None)
            messages.success(request, 'Password updated. Sign in with your new password.')
            return redirect('login')

    return render(request, 'accounts/password_reset_verify.html', {'form': form})


def get_requested_role(request):
    role = request.GET.get('role')
    valid_roles = {
        value for value, _ in AccountProfile.ROLE_CHOICES
        if value != AccountProfile.ROLE_CHILD
    }
    return role if role in valid_roles else AccountProfile.ROLE_ADMIN


@require_GET
@never_cache
@rate_limit(action='signup')
def social_signup_start(request, provider):
    provider = provider.casefold()
    if provider not in {'google', 'github', 'microsoft'}:
        return redirect('index')
    role = get_requested_role(request)
    request.session['kafalat_social_signup_role'] = role

    from allauth.socialaccount.models import SocialApp

    if not SocialApp.objects.filter(provider=provider, sites__id=settings.SITE_ID).exists():
        messages.warning(
            request,
            f'{provider.title()} sign-in is not configured yet. You can sign up with the form or ask an administrator to configure this provider.',
        )
        if request.GET.get('flow') == 'signup':
            if role == AccountProfile.ROLE_DONOR:
                return redirect('donor_signup')
            if role == AccountProfile.ROLE_SPONSOR:
                return redirect('sponsor_signup')
            return redirect(f"{reverse('admin_signup')}?role={role}")
        return redirect(account_login_url(role))

    return redirect(reverse(f'{provider}_login'))


def index(request):
    return render(request, 'accounts/index.html')


@never_cache
@rate_limit(action="signup")
def register(request):
    # Allow logged-in users to see signup page too
    # if request.user.is_authenticated:
    #     return redirect('dashboard')  # ← Commented out

    if request.method == 'POST':
        form = AdminSignupForm(request.POST)
        form.fields['role'].choices = [
            choice for choice in AccountProfile.ROLE_CHOICES
            if choice[0] != AccountProfile.ROLE_CHILD
        ]
        if form.is_valid():
            user = form.save()
            role = user.account_profile.role
            notify_admins_of_account_request(user)
            messages.info(request, ACCOUNT_APPROVAL_PENDING_MESSAGE)
            return redirect(account_login_url(role))
        messages.error(request, 'Please correct the errors below.')
    else:
        form = AdminSignupForm(initial={'role': get_requested_role(request)})
        form.fields['role'].choices = [
            choice for choice in AccountProfile.ROLE_CHOICES
            if choice[0] != AccountProfile.ROLE_CHILD
        ]

    return render(request, 'accounts/admin_signup.html', {
        'form': form,
        'role_choices': form.fields['role'].choices,
        'selected_role': form['role'].value() or AccountProfile.ROLE_ADMIN,
    })


@never_cache
@rate_limit(action="login")
def user_login(request):
    # Allow logged-in users to see login page too
    # if request.user.is_authenticated:
    #     return redirect('dashboard')  # ← Commented out

    if request.method == 'POST':
        if login_failure_is_limited(request):
            return login_rate_limited_response(request)

        form = AdminLoginForm(request, request.POST)
        if form.is_valid():
            clear_login_failures(request)
            # Specify backend to avoid multiple backends error
            login(request, form.user, backend='django.contrib.auth.backends.ModelBackend')
            request.session.set_expiry(
                settings.SESSION_COOKIE_AGE if form.cleaned_data.get('remember') else 0
            )
            messages.success(request, 'Signed in successfully.')
            role = form.user.account_profile.role
            if role == AccountProfile.ROLE_DONOR:
                return redirect('donor_dashboard')
            if role == AccountProfile.ROLE_SPONSOR:
                return redirect('sponsor_dashboard')
            if role == AccountProfile.ROLE_ADMIN:
                from staff_management.leave_alerts import sync_uncovered_leave_notifications

                leave_alerts = sync_uncovered_leave_notifications(form.user)
                uncovered_count = sum(
                    item['uncovered_count'] for item in leave_alerts['gaps']
                )
                if uncovered_count:
                    messages.warning(
                        request,
                        f'{uncovered_count} approved-leave responsibility task(s) still need coverage. Assign a cover before the leave period is handled.',
                    )
                return redirect('dashboard')
            if role == AccountProfile.ROLE_STAFF:
                from staff_management.access import (
                    get_active_staff_member,
                    is_caretaker,
                    is_doctor,
                    is_teacher,
                )

                staff_member = get_active_staff_member(form.user)
                if is_teacher(staff_member):
                    return redirect('teacher_dashboard')
                if is_doctor(staff_member):
                    return redirect('doctor_dashboard')
                if is_caretaker(staff_member):
                    return redirect('caretaker_dashboard')
                messages.info(request, 'A dashboard for this staff position is not available yet.')
                return redirect('index')
            return redirect('dashboard')
        elif not form.awaiting_approval:
            if record_login_failure(request):
                return login_rate_limited_response(request)
            messages.error(request, 'Invalid login credentials.')
    else:
        form = AdminLoginForm(initial={'role': get_requested_role(request)})

    return render(request, 'accounts/admin_login.html', {
        'form': form,
        'role_choices': form.fields['role'].choices,
        'selected_role': form['role'].value() or AccountProfile.ROLE_ADMIN,
    })


def user_logout(request):
    logout(request)
    messages.success(request, 'Signed out successfully.')
    return redirect('login')


def is_admin_user(user):
    """Check if user is admin (superuser or has admin role)"""
    if user.is_superuser:
        return True
    return hasattr(user, 'account_profile') and user.account_profile.role == AccountProfile.ROLE_ADMIN


def resolve_redirect(request, default_url):
    """Get next URL from request or return default"""
    next_url = request.POST.get('next') or request.GET.get('next')
    if next_url and next_url.startswith('/'):
        return next_url
    return default_url




def _account_settings_context(request, profile, section):
    role = profile.role
    page_title = 'My Profile' if section == 'profile' else 'Change Password'
    employee_card_available = False
    if role == AccountProfile.ROLE_STAFF:
        from staff_management.models import StaffMember
        from staff_management.views.staff_portal import staff_workspace_context

        staff_member = StaffMember.objects.filter(
            user=request.user,
        ).first()
        context = staff_workspace_context(
            request,
            staff_member,
            'user_profile' if section == 'profile' else 'user_change_password',
        )
        employee_card_available = context['employee_card_available']
        profile_home_url = context['profile_home_url']
    elif role == AccountProfile.ROLE_DONOR:
        from .donor_views import donor_dashboard_context

        context = donor_dashboard_context(request)
        context['active_section'] = 'profile'
        profile_home_url = reverse('donor_dashboard')
    elif role == AccountProfile.ROLE_SPONSOR:
        from .sponsor_views import sponsor_dashboard_context

        context = sponsor_dashboard_context(request)
        context['active_section'] = 'profile'
        profile_home_url = reverse('sponsor_dashboard')
    elif role == AccountProfile.ROLE_CHILD:
        from .child_portal_views import child_portal_nav_items

        context = {
            'nav_items': child_portal_nav_items(),
            'active_section': (
                'profile_details' if section == 'profile' else 'change_password'
            ),
            'admin_name': request.user.get_full_name() or request.user.username,
            'admin_role': 'Child Portal',
            'user_initials': (
                ''.join(
                    part[0] for part in
                    (request.user.get_full_name() or request.user.username).split()[:2]
                ).upper()
                or 'ST'
            ),
            'show_dashboard_nav': True,
        }
        profile_home_url = reverse('child_portal_dashboard')
    else:
        from .nav_views import get_dashboard_nav_items

        context = {
            'nav_items': get_dashboard_nav_items(request),
            'active_section': 'profile',
        }
        profile_home_url = reverse('dashboard')

    context.update({
        'account_role': role,
        'profile_role_title': {
            AccountProfile.ROLE_ADMIN: 'Administrator',
            AccountProfile.ROLE_STAFF: 'Staff Member',
            AccountProfile.ROLE_SPONSOR: 'Sponsor',
            AccountProfile.ROLE_DONOR: 'Donor',
            AccountProfile.ROLE_CHILD: 'Child',
        }.get(role, profile.get_role_display()),
        'profile_home_url': profile_home_url,
        'employee_card_available': employee_card_available,
        'page_title': page_title,
        'section': 'profile',
    })
    if role in (AccountProfile.ROLE_DONOR, AccountProfile.ROLE_SPONSOR):
        context['active_nav_item'] = next(
            (item for item in context['nav_items'] if item['id'] == 'profile'),
            None,
        )
    elif role == AccountProfile.ROLE_CHILD:
        context['active_nav_item'] = {
            'id': 'profile_details' if section == 'profile' else 'change_password',
            'label': page_title,
        }
    return context


def _get_account_profile(user):
    profile = getattr(user, 'account_profile', None)
    if profile is None and user.is_superuser:
        profile, _ = AccountProfile.objects.get_or_create(
            user=user,
            defaults={'role': AccountProfile.ROLE_ADMIN},
        )
    return profile


@login_required(login_url='admin_login')
def user_profile(request):
    profile = _get_account_profile(request.user)
    if profile is None:
        messages.error(request, 'Your account profile is not available.')
        return redirect('index')

    if request.method == 'POST':
        user = request.user
        form = UserProfileForm(request.POST, user=user)
        if form.is_valid():
            user.first_name = form.cleaned_data['first_name']
            user.last_name = form.cleaned_data['last_name']
            user.email = form.cleaned_data['email']
            user.save(update_fields=['first_name', 'last_name', 'email'])
            profile.phone = form.cleaned_data['phone']
            profile.cnic = form.cleaned_data['cnic']
            profile.save(update_fields=['phone', 'cnic', 'updated_at'])
            messages.success(request, 'Profile updated successfully.')
            return redirect('user_profile')
    else:
        form = UserProfileForm(user=request.user)

    context = _account_settings_context(request, profile, 'profile')
    context.update({
        'user': request.user,
        'form': form,
    })
    return render(request, 'accounts/user_profile.html', context)


@login_required(login_url='admin_login')
def user_change_password(request):
    profile = _get_account_profile(request.user)
    if profile is None:
        messages.error(request, 'Your account profile is not available.')
        return redirect('index')

    if request.method == 'POST':
        form = PasswordChangeForm(request.user, request.POST)
        if form.is_valid():
            user = form.save()
            update_session_auth_hash(request, user)
            messages.success(request, 'Password changed successfully.')
            return redirect('user_profile')
    else:
        form = PasswordChangeForm(request.user)

    for field in form.fields.values():
        field.widget.attrs.update({'class': 'form-control'})
    context = _account_settings_context(request, profile, 'change_password')
    context['form'] = form
    return render(request, 'accounts/user_change_password.html', context)
