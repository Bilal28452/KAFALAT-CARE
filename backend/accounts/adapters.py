from allauth.account.adapter import DefaultAccountAdapter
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
