from allauth.account.adapter import DefaultAccountAdapter
from allauth.account.models import EmailAddress
from allauth.socialaccount.adapter import DefaultSocialAccountAdapter
from allauth.socialaccount.models import SocialApp
from allauth.core.exceptions import ImmediateHttpResponse
from django.contrib import messages
from django.shortcuts import redirect

from .approval import ACCOUNT_APPROVAL_PENDING_MESSAGE, account_login_url
from .models import AccountProfile


class ApprovalAccountAdapter(DefaultAccountAdapter):
    def respond_user_inactive(self, request, user):
        role = AccountProfile.objects.filter(user=user).values_list('role', flat=True).first()
        role = role or AccountProfile.ROLE_DONOR
        messages.info(request, ACCOUNT_APPROVAL_PENDING_MESSAGE)
        return redirect(account_login_url(role))


class KafalatSocialAccountAdapter(DefaultSocialAccountAdapter):
    def get_app(self, request, provider, client_id=None):
        try:
            return super().get_app(request, provider, client_id=client_id)
        except SocialApp.DoesNotExist:
            role = request.session.get('kafalat_social_signup_role', 'donor')
            if role not in {'admin', 'staff', 'sponsor', 'donor'}:
                role = 'donor'
            messages.warning(
                request,
                f'{str(provider).title()} sign-in is not configured yet. You can use the regular signup form for now.',
            )
            raise ImmediateHttpResponse(redirect(account_login_url(role)))

    def pre_social_login(self, request, sociallogin):
        role = request.session.get('kafalat_social_signup_role')
        if role in {'admin', 'staff', 'sponsor', 'donor'}:
            sociallogin.state['kafalat_role'] = role

    def is_auto_signup_allowed(self, request, sociallogin):
        # Let the student/user complete required KafalatCare fields first.
        return False

    def save_user(self, request, sociallogin, form=None):
        if form and form.cleaned_data.get('email'):
            email = form.cleaned_data['email'].strip().lower()
            provider_email = next(
                (
                    address for address in sociallogin.email_addresses
                    if address.email.casefold() == email.casefold()
                ),
                None,
            )
            if provider_email is None:
                sociallogin.email_addresses = [
                    EmailAddress(email=email, verified=False, primary=True)
                ]
            else:
                provider_email.email = email
                provider_email.primary = True
                sociallogin.email_addresses = [provider_email]
        return super().save_user(request, sociallogin, form=form)
