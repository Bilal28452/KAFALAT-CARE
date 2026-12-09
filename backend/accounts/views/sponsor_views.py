import re
import calendar
from collections import Counter
from datetime import date, timedelta

from allauth.decorators import rate_limit

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.core.exceptions import ValidationError
from django.middleware.csrf import get_token
from django.db import IntegrityError, transaction
from django.db.models import Count, Exists, OuterRef, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache

from accounts.dashboard import record_audit_log
from core.pagination import paginate_queryset
from accounts.cnic import normalize_cnic
from accounts.forms import AdminLoginForm, AdminSignupForm
from accounts.models import AccountProfile
from accounts.approval import (
    ACCOUNT_APPROVAL_PENDING_MESSAGE,
    notify_admins_of_account_request,
)
from accounts.rate_limiting import (
    clear_login_failures,
    login_failure_is_limited,
    login_rate_limited_response,
    record_login_failure,
)
from children.models import Child
from meals.models import MealSchedule
from payments.models import Payment
from payments.services import (
    has_verified_sponsorship_payment,
    sponsorship_next_payment_due_date,
)
from sponsorships.forms import SponsorMessageForm
from sponsorships.models import ChildNeedsContribution, Sponsorship, SponsorshipConversation
from sponsorships.communication_context import communication_activity
from sponsorships.care_contacts import (
    caretaker_contact_for_sponsorship,
    sync_completed_caretaker_coverage_notifications,
)
from sponsorships.notifications import notify_users
from ai_service.sponsor_reports.models import MonthlyReport


def is_sponsor_user(user):
    return hasattr(user, 'account_profile') and user.account_profile.role == AccountProfile.ROLE_SPONSOR


class SponsorApplicationForm(forms.Form):
    monthly_amount = forms.DecimalField(max_digits=10, decimal_places=2, min_value=1, label='Maximum Monthly Sponsorship (PKR)', widget=forms.NumberInput(attrs={'class': 'form-control', 'min': '1', 'step': '0.01'}))
    support_interests = forms.MultipleChoiceField(
        choices=Child.SUPPORT_NEED_CHOICES,
        required=False,
        label='Support areas you are interested in',
        widget=forms.CheckboxSelectMultiple,
    )
    support_notes = forms.CharField(
        required=False,
        max_length=500,
        label='Other matching preferences',
        widget=forms.Textarea(attrs={
            'class': 'form-control',
            'rows': 3,
            'placeholder': 'Optional: describe the kinds of needs you hope to support.',
        }),
    )
    start_date = forms.DateField(initial=timezone.localdate, widget=forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}))
    phone = forms.CharField(max_length=30, label='Phone Number', widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': '+92 XXX XXXXXXX'}))
    cnic = forms.CharField(max_length=20, label='CNIC', widget=forms.TextInput(attrs={
        'class': 'form-control',
        'placeholder': '12345-1234567-1',
        'maxlength': '15',
        'pattern': r'[0-9]{5}-?[0-9]{7}-?[0-9]',
        'inputmode': 'numeric',
    }))
    terms_accepted = forms.BooleanField(
        required=True,
        label='I agree to the sponsorship terms and privacy policy',
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}),
    )

    def clean_cnic(self):
        value = self.cleaned_data['cnic'].strip()
        match = re.fullmatch(r'(\d{5})-?(\d{7})-?(\d)', value)
        if not match:
            raise forms.ValidationError('Enter a valid 13-digit CNIC.')
        return f'{match.group(1)}-{match.group(2)}-{match.group(3)}'

    def clean_phone(self):
        phone = self.cleaned_data['phone'].strip()
        if not re.fullmatch(r'\+?[\d\s()-]{7,30}', phone):
            raise forms.ValidationError('Enter a valid phone number.')
        digit_count = sum(character.isdigit() for character in phone)
        if not 7 <= digit_count <= 15:
            raise forms.ValidationError('Phone number must contain between 7 and 15 digits.')
        return phone

    def clean_start_date(self):
        start_date = self.cleaned_data['start_date']
        if start_date < timezone.localdate():
            raise forms.ValidationError('The sponsorship start date cannot be in the past.')
        return start_date


def add_calendar_month(value):
    month_index = value.month
    year = value.year + (month_index // 12)
    month = (month_index % 12) + 1
    return date(year, month, min(value.day, calendar.monthrange(year, month)[1]))


@never_cache
@rate_limit(action="signup")
def sponsor_signup(request):
    get_token(request)
    if request.method == 'POST':
        data = request.POST.copy()
        data['role'] = AccountProfile.ROLE_SPONSOR
        form = AdminSignupForm(data)
        if form.is_valid():
            user = form.save()
            notify_admins_of_account_request(user)
            messages.info(request, ACCOUNT_APPROVAL_PENDING_MESSAGE)
            return redirect('sponsor_login')
        messages.error(request, 'Please correct the errors below.')
    else:
        form = AdminSignupForm(initial={'role': AccountProfile.ROLE_SPONSOR})

    return render(request, 'accounts/sponsor_signup.html', {'form': form, 'selected_role': AccountProfile.ROLE_SPONSOR})


@never_cache
@rate_limit(action="login")
def sponsor_login(request):
    get_token(request)
    if request.method == 'POST':
        if login_failure_is_limited(request):
            return login_rate_limited_response(request)

        data = request.POST.copy()
        data['role'] = AccountProfile.ROLE_SPONSOR
        form = AdminLoginForm(request, data)
        if form.is_valid():
            clear_login_failures(request)
            login(request, form.user, backend='django.contrib.auth.backends.ModelBackend')
            request.session.set_expiry(
                settings.SESSION_COOKIE_AGE if form.cleaned_data.get('remember') else 0
            )
            messages.success(request, 'Signed in successfully.')
            return redirect('sponsor_dashboard')
        if not form.awaiting_approval:
            if record_login_failure(request):
                return login_rate_limited_response(request)
            messages.error(request, 'Invalid login credentials.')
    else:
        form = AdminLoginForm(initial={'role': AccountProfile.ROLE_SPONSOR})

    return render(request, 'accounts/sponsor_login.html', {'form': form, 'selected_role': AccountProfile.ROLE_SPONSOR})


def sponsor_logout(request):
    logout(request)
    messages.success(request, 'Signed out successfully.')
    return redirect('home')


def sponsor_dashboard_context(request):
    verified_payment = Payment.objects.filter(
        sponsorship_id=OuterRef('pk'),
        status=Payment.STATUS_PAID,
    )
    sponsorships = Sponsorship.objects.filter(sponsor=request.user).annotate(
        has_verified_payment=Exists(verified_payment),
        has_pending_payment=Exists(Payment.objects.filter(
            sponsorship_id=OuterRef('pk'),
            status=Payment.STATUS_PENDING,
        )),
    ).select_related('child').order_by('-start_date', '-created_at', '-pk')
    active = sponsorships.filter(status='active')
    can_request_sponsorship = not sponsorships.filter(
        status__in=['pending', 'active', 'paused'],
    ).exists()
    monthly_commitment = active.aggregate(total=Sum('monthly_amount'))['total'] or 0
    sponsor_name = request.user.get_full_name() or request.user.username
    initials = ''.join(part[0] for part in sponsor_name.split()[:2]).upper() or 'SP'

    active_section = request.GET.get('section', 'overview')
    if active_section == 'payments':
        active_section = 'monthly_payments'
    if active_section not in {'overview', 'my_sponsorships', 'monthly_payments', 'additional_support', 'support'}:
        active_section = 'overview'
    page_obj = None
    filter_query = ''

    nav_items = [
        {'id': 'overview', 'label': 'Overview', 'icon': 'bi bi-speedometer2', 'url': '/accounts/sponsor/dashboard/?section=overview'},
        {'id': 'my_sponsorships', 'label': 'My Sponsorships', 'icon': 'bi bi-heart', 'url': '/accounts/sponsor/dashboard/?section=my_sponsorships'},
        {
            'id': 'payments',
            'label': 'Payments',
            'icon': 'bi bi-credit-card',
            'is_active': active_section in {'monthly_payments', 'additional_support'},
            'subitems': [
                {
                    'id': 'monthly_payments',
                    'label': 'Monthly Payments',
                    'icon': 'bi bi-calendar-check',
                    'url': '/accounts/sponsor/dashboard/?section=monthly_payments',
                    'active': active_section == 'monthly_payments',
                },
                {
                    'id': 'additional_support',
                    'label': 'Additional Support',
                    'icon': 'bi bi-heart',
                    'url': '/accounts/sponsor/dashboard/?section=additional_support',
                    'active': active_section == 'additional_support',
                },
            ],
        },
        {'id': 'profile', 'label': 'Profile', 'icon': 'bi bi-person-circle', 'url': reverse('user_profile')},
        {'id': 'support', 'label': 'Contact Admin', 'icon': 'bi bi-life-preserver', 'url': reverse('support_ticket_list')},
    ]

    available_children = Child.objects.filter(sponsor_status='available').order_by('child_id')
    payment_transactions = Payment.objects.filter(
        Q(sponsorship__sponsor=request.user)
        | Q(child_contribution__sponsorship__sponsor=request.user)
    ).select_related(
        'sponsorship',
        'child_contribution__sponsorship',
    )
    monthly_payment_transactions = payment_transactions.filter(
        sponsorship__isnull=False,
    ).order_by('-created_at', '-pk')
    child_needs_contributions = ChildNeedsContribution.objects.filter(
        sponsorship__sponsor=request.user,
    ).select_related('sponsorship', 'sponsorship__child').prefetch_related(
        'payment_transactions',
    ).order_by('-created_at', '-pk')
    extra_contributions_waiting = child_needs_contributions.filter(
        sponsorship__status='active',
        status__in=[ChildNeedsContribution.STATUS_REQUESTED, ChildNeedsContribution.STATUS_PENDING],
    ).count()
    if active_section == 'my_sponsorships':
        page_obj, filter_query = paginate_queryset(request, sponsorships)
        sponsorships = page_obj.object_list
    elif active_section == 'monthly_payments':
        page_obj, filter_query = paginate_queryset(request, monthly_payment_transactions)
        monthly_payment_transactions = page_obj.object_list
    elif active_section == 'additional_support':
        page_obj, filter_query = paginate_queryset(request, child_needs_contributions)
        child_needs_contributions = page_obj.object_list
    paid_transactions = payment_transactions.filter(status=Payment.STATUS_PAID)
    paid_sponsorships = paid_transactions.filter(sponsorship__isnull=False).aggregate(
        total=Sum('amount'),
        count=Count('pk'),
    )
    paid_child_needs = paid_transactions.filter(child_contribution__isnull=False).aggregate(
        total=Sum('amount'),
        count=Count('child_contribution_id', distinct=True),
    )
    approved_sponsorship = active.filter(
        child__isnull=False,
        has_verified_payment=True,
    ).select_related('child').first()
    child_progress = None
    if approved_sponsorship:
        child = approved_sponsorship.child
        child_progress = {
            'sponsorship': approved_sponsorship,
            'child': child,
        }
        sync_completed_caretaker_coverage_notifications(request.user)
        sponsor_care_contact = caretaker_contact_for_sponsorship(approved_sponsorship)
    else:
        sponsor_care_contact = None

    current_sponsorship = active.select_related('child').first()
    pending_sponsorship_payment = None
    last_paid_sponsorship_payment = None
    next_payment_due_date = None
    monthly_payment_due = False
    if current_sponsorship:
        current_payments = current_sponsorship.payment_transactions.all()
        pending_sponsorship_payment = current_payments.filter(
            status=Payment.STATUS_PENDING,
        ).order_by('-created_at').first()
        last_paid_sponsorship_payment = current_payments.filter(
            status=Payment.STATUS_PAID,
        ).order_by('-paid_at', '-created_at').first()
        next_payment_due_date = sponsorship_next_payment_due_date(current_sponsorship)
        monthly_payment_due = (
            current_sponsorship.has_verified_payment
            and not pending_sponsorship_payment
            and (next_payment_due_date is None or timezone.localdate() >= next_payment_due_date)
        )

    can_make_extra_contribution = bool(
        current_sponsorship
        and current_sponsorship.child_id
        and current_sponsorship.has_verified_payment
    )
    active_nav_item = next(
        (subitem for item in nav_items for subitem in item.get('subitems', []) if subitem['id'] == active_section),
        next((item for item in nav_items if item['id'] == active_section), nav_items[0]),
    )

    return {
        'page_title': active_nav_item['label'],
        'sponsor_name': sponsor_name,
        'donor_name': sponsor_name,
        'admin_name': sponsor_name,
        'admin_role': 'Sponsor',
        'user_initials': initials[:2],
        'active_section': active_section,
        'active_nav_item': active_nav_item,
        'nav_items': nav_items,
        'show_dashboard_nav': True,
        'page_obj': page_obj,
        'filter_query': filter_query,
        'sponsorships': sponsorships,
        'active_sponsorships': active,
        'can_request_sponsorship': can_request_sponsorship,
        'child_progress': child_progress,
        'sponsor_care_contact': sponsor_care_contact,
        'payment_transactions': payment_transactions,
        'monthly_payment_transactions': monthly_payment_transactions,
        'child_needs_contributions': child_needs_contributions,
        'active_sponsorship': current_sponsorship,
        'can_make_extra_contribution': can_make_extra_contribution,
        'pending_sponsorship_payment': pending_sponsorship_payment,
        'last_paid_sponsorship_payment': last_paid_sponsorship_payment,
        'next_payment_due_date': next_payment_due_date,
        'monthly_payment_due': monthly_payment_due,
        'available_children': available_children,
        **communication_activity(request.user),
        'stats': {
            'monthly_commitment': monthly_commitment,
            'total_paid': (paid_sponsorships['total'] or 0) + (paid_child_needs['total'] or 0),
            'monthly_installments_paid': paid_sponsorships['count'],
            'monthly_installments_total': paid_sponsorships['total'] or 0,
            'extra_contributions_paid': paid_child_needs['count'],
            'extra_contributions_total': paid_child_needs['total'] or 0,
            'extra_contributions_waiting': extra_contributions_waiting,
        },
    }


@login_required(login_url='sponsor_login')
def sponsor_dashboard(request):
    if not is_sponsor_user(request.user):
        messages.error(request, 'Only sponsor accounts can access the sponsor dashboard.')
        return redirect('index')
    context = sponsor_dashboard_context(request)
    if context['active_section'] == 'additional_support':
        return render(request, 'accounts/sponsor_additional_support.html', context)
    return render(request, 'accounts/sponsor_dashboard.html', context)


@login_required(login_url='sponsor_login')
def sponsor_child_detail(request, pk):
    if not is_sponsor_user(request.user):
        return redirect('index')

    active_sponsorship = get_object_or_404(
        Sponsorship.objects.select_related('child'),
        sponsor=request.user,
        child_id=pk,
        status='active',
    )
    if not has_verified_sponsorship_payment(active_sponsorship):
        context = sponsor_dashboard_context(request)
        context.update({
            'active_section': 'monthly_payments',
            'active_sponsorship': active_sponsorship,
            'pending_initial_payment': Payment.objects.filter(
                sponsorship=active_sponsorship,
                status=Payment.STATUS_PENDING,
            ).exists(),
            'page_title': 'First Payment Required',
        })
        for nav_item in context['nav_items']:
            if nav_item.get('subitems'):
                nav_item['is_active'] = True
                for subitem in nav_item['subitems']:
                    subitem['active'] = subitem['id'] == 'monthly_payments'
        return render(request, 'accounts/sponsor_payment_required.html', context)

    child = active_sponsorship.child
    is_approved_sponsor = True
    conversations = active_sponsorship.conversations.select_related('staff__user')
    sponsor_care_contact = caretaker_contact_for_sponsorship(active_sponsorship)
    message_form = SponsorMessageForm(assigned_staff=sponsor_care_contact['staff'])

    context = sponsor_dashboard_context(request)
    today = timezone.localdate()
    context.update({
        'active_section': 'my_sponsorships',
        'child': child,
        'is_approved_sponsor': is_approved_sponsor,
        'active_sponsorship': active_sponsorship,
        'sponsor_care_contact': sponsor_care_contact,
        'has_verified_payment': True,
        'today': today,
        'conversations': conversations,
        'message_form': message_form,
        'child_match_score': active_sponsorship.ai_match_score,
        'page_title': 'Child Profile',
    })
    return render(request, 'accounts/sponsor_child_detail.html', context)


def _sponsor_tracking_page(request, child_id, tracking_section):
    sponsorship = get_object_or_404(
        Sponsorship.objects.select_related('child').filter(
            payment_transactions__status=Payment.STATUS_PAID,
        ).distinct(),
        sponsor=request.user,
        child_id=child_id,
        status='active',
    )
    child = sponsorship.child
    context = sponsor_dashboard_context(request)
    context.update({
        'active_section': 'my_sponsorships',
        'active_sponsorship': sponsorship,
        'child': child,
        'tracking_section': tracking_section,
    })

    if tracking_section == 'health':
        health_page, health_filter_query = paginate_queryset(
            request,
            child.health_records.order_by('-last_checkup', '-pk'),
            page_parameter='health_page',
        )
        context.update({
            'page_title': 'Health Tracking',
            'latest_health': child.health_records.order_by('-last_checkup', '-pk').first(),
            'health_records': health_page.object_list,
            'health_page': health_page,
            'health_filter_query': health_filter_query,
        })
    elif tracking_section == 'education':
        result_page, result_filter_query = paginate_queryset(
            request,
            child.education_results.select_related(
                'course',
                'teacher',
            ).order_by('-created_at', '-pk'),
            page_parameter='results_page',
        )
        attendance_page, attendance_filter_query = paginate_queryset(
            request,
            child.attendances.order_by('-date', '-pk'),
            page_parameter='attendance_page',
        )
        context.update({
            'page_title': 'Education Tracking',
            'education': getattr(child, 'education_record', None),
            'education_results': result_page.object_list,
            'results_page': result_page,
            'results_filter_query': result_filter_query,
            'attendances': attendance_page.object_list,
            'attendance_page': attendance_page,
            'attendance_filter_query': attendance_filter_query,
        })
    else:
        today = timezone.localdate()
        meal_period = request.GET.get('period', 'week')
        if meal_period == '30d':
            period_start = today - timedelta(days=29)
            period_label = 'Last 30 days'
        else:
            meal_period = 'week'
            period_start = today - timedelta(days=today.weekday())
            period_label = 'This week'

        schedules_by_weekday = {}
        for schedule in MealSchedule.objects.filter(is_active=True).order_by('day', 'meal_type'):
            schedules_by_weekday.setdefault(schedule.day, {})[schedule.meal_type] = schedule

        meal_order = {value: index for index, (value, _) in enumerate(MealSchedule.MEAL_CHOICES)}
        meal_labels = dict(MealSchedule.MEAL_CHOICES)
        records = list(
            child.meal_records.filter(date__gte=period_start, date__lte=today).order_by('-date')
        )
        records_by_date = {}
        status_counts = Counter()
        for record in records:
            records_by_date.setdefault(record.date, {})[record.meal_type] = record
            status_counts[record.status] += 1

        expected_meals = 0
        recorded_expected_meals = 0
        missing_meals = 0
        meal_days = []
        period_end = today
        day_count = (today - period_start).days + 1
        for offset in range(day_count - 1, -1, -1):
            meal_date = period_start + timedelta(days=offset)
            is_today = meal_date == today
            weekday = meal_date.strftime('%A').lower()
            scheduled_for_day = schedules_by_weekday.get(weekday, {})
            records_for_day = records_by_date.get(meal_date, {})

            if not is_today:
                expected_meals += len(scheduled_for_day)
                recorded_expected = sum(
                    1 for meal_type in scheduled_for_day if meal_type in records_for_day
                )
                recorded_expected_meals += recorded_expected
                missing_meals += max(len(scheduled_for_day) - recorded_expected, 0)

            meal_types = set(records_for_day)
            if not is_today:
                meal_types.update(scheduled_for_day)
            ordered_types = sorted(meal_types, key=lambda value: meal_order.get(value, 999))
            meal_rows = []
            for meal_type in ordered_types:
                record = records_for_day.get(meal_type)
                schedule = scheduled_for_day.get(meal_type)
                is_missing = bool(not is_today and schedule and not record)
                meal_rows.append({
                    'record': record,
                    'label': meal_labels.get(meal_type, meal_type.replace('_', ' ').title()),
                    'food': record.scheduled_food if record else getattr(schedule, 'food_items', ''),
                    'status': record.get_status_display() if record else 'Not recorded',
                    'status_code': record.status if record else 'missing',
                    'notes': record.activity_notes if record else '',
                    'updated_at': record.updated_at if record else None,
                    'is_missing': is_missing,
                })

            if meal_rows or is_today:
                day_expected = 0 if is_today else len(scheduled_for_day)
                day_recorded = sum(
                    1 for meal_type in scheduled_for_day if meal_type in records_for_day
                ) if not is_today else len(records_for_day)
                meal_days.append({
                    'date': meal_date,
                    'is_today': is_today,
                    'rows': meal_rows,
                    'expected': day_expected,
                    'recorded': day_recorded,
                    'missing': max(day_expected - day_recorded, 0),
                    'has_schedule': bool(scheduled_for_day),
                })

        # Build a small, accessible CSS bar chart. Weekly view uses daily bars;
        # the 30-day view groups complete days by calendar week.
        completed_dates = [
            period_start + timedelta(days=offset)
            for offset in range((today - period_start).days)
        ]
        if meal_period == 'week':
            trend_ranges = [(day, day) for day in completed_dates]
        else:
            trend_ranges = []
            cursor = period_start
            while cursor < today:
                bucket_end = min(cursor + timedelta(days=6 - cursor.weekday()), today - timedelta(days=1))
                trend_ranges.append((cursor, bucket_end))
                cursor = bucket_end + timedelta(days=1)

        meal_trend = []
        for range_start, range_end in trend_ranges:
            counts = Counter()
            bucket_expected = 0
            bucket_recorded_expected = 0
            cursor = range_start
            while cursor <= range_end:
                scheduled_for_day = schedules_by_weekday.get(cursor.strftime('%A').lower(), {})
                records_for_day = records_by_date.get(cursor, {})
                bucket_expected += len(scheduled_for_day)
                bucket_recorded_expected += sum(
                    1 for meal_type in scheduled_for_day if meal_type in records_for_day
                )
                for meal_type, record in records_for_day.items():
                    if meal_type in scheduled_for_day:
                        counts[record.status] += 1
                cursor += timedelta(days=1)
            if bucket_expected:
                denominator = bucket_expected
                segments = [
                    {'label': label, 'class': css_class, 'count': counts[status],
                     'percent': round(counts[status] * 100 / denominator, 1)}
                    for status, label, css_class in (
                        ('ate_fully', 'Ate fully', 'bg-success'),
                        ('partially_ate', 'Partially ate', 'bg-warning'),
                        ('refused', 'Refused', 'bg-danger'),
                        ('absent', 'Absent / sick', 'bg-secondary'),
                    )
                ]
                missing_in_bucket = max(bucket_expected - bucket_recorded_expected, 0)
                segments.append({
                    'label': 'Not recorded',
                    'class': 'bg-light',
                    'count': missing_in_bucket,
                    'percent': round(missing_in_bucket * 100 / denominator, 1),
                })
                meal_trend.append({
                    'label': range_start.strftime('%b %d').replace(' 0', ' ')
                    if range_start == range_end
                    else f"{range_start.strftime('%b %d').replace(' 0', ' ')} - {range_end.strftime('%b %d').replace(' 0', ' ')}",
                    'expected': bucket_expected,
                    'recorded': bucket_recorded_expected,
                    'segments': segments,
                })

        context.update({
            'page_title': 'Meal Tracking',
            'meal_period': meal_period,
            'meal_period_label': period_label,
            'meal_period_start': period_start,
            'meal_period_end': period_end,
            'meal_days': meal_days,
            'meal_trend': meal_trend,
            'meal_stats': {
                'logged': len(records),
                'expected': expected_meals,
                'recorded_expected': recorded_expected_meals,
                'missing': missing_meals,
                'coverage_percent': round(recorded_expected_meals * 100 / expected_meals)
                if expected_meals else None,
                'ate_fully': status_counts['ate_fully'],
                'partially_ate': status_counts['partially_ate'],
                'refused': status_counts['refused'],
                'absent': status_counts['absent'],
            },
            'has_meal_coverage': expected_meals > 0,
            'has_active_meal_schedule': bool(schedules_by_weekday),
        })
    return render(request, 'accounts/sponsor_tracking_page.html', context)


@login_required(login_url='sponsor_login')
def sponsor_child_reports(request):
    if not is_sponsor_user(request.user):
        return redirect('index')

    eligible_sponsorships = list(Sponsorship.objects.filter(
        sponsor=request.user,
        status='active',
        child__isnull=False,
        payment_transactions__status=Payment.STATUS_PAID,
    ).select_related('child').distinct().order_by('-start_date', '-created_at'))
    eligible_sponsorship = eligible_sponsorships[0] if eligible_sponsorships else None
    reports = MonthlyReport.objects.filter(
        sponsor=request.user,
        status=MonthlyReport.STATUS_APPROVED,
        child_id__in=[sponsorship.child_id for sponsorship in eligible_sponsorships],
    ).select_related('child').order_by('-month', 'child__full_name', '-created_at')

    context = sponsor_dashboard_context(request)
    context.update({
        'active_section': 'my_sponsorships',
        'tracking_section': 'reports',
        'active_sponsorship': eligible_sponsorship,
        'child': eligible_sponsorship.child if eligible_sponsorship else None,
        'monthly_sponsor_reports': reports,
        'page_title': 'Child Reports',
    })
    record_audit_log(request, 'VIEW', 'Child Reports', details='Viewed approved child reports')
    return render(request, 'accounts/sponsor_child_reports.html', context)


@login_required(login_url='sponsor_login')
def sponsor_health_tracking(request, pk):
    if not is_sponsor_user(request.user):
        return redirect('index')
    return _sponsor_tracking_page(request, pk, 'health')


@login_required(login_url='sponsor_login')
def sponsor_education_tracking(request, pk):
    if not is_sponsor_user(request.user):
        return redirect('index')
    return _sponsor_tracking_page(request, pk, 'education')


@login_required(login_url='sponsor_login')
def sponsor_meal_tracking(request, pk):
    if not is_sponsor_user(request.user):
        return redirect('index')
    return _sponsor_tracking_page(request, pk, 'meal')


@login_required(login_url='sponsor_login')
def sponsor_application(request):
    if not is_sponsor_user(request.user):
        return redirect('index')

    if Sponsorship.objects.filter(
        sponsor=request.user,
        status__in=['pending', 'active', 'paused'],
    ).exists():
        messages.info(request, 'Your account already has a pending or current sponsorship. One child may be sponsored per account at a time.')
        return redirect('sponsor_dashboard')

    if request.method == 'POST':
        form = SponsorApplicationForm(request.POST)
        if form.is_valid():
            code = f'SP-{timezone.localdate().year}-{Sponsorship.objects.count() + 1:04d}'
            while Sponsorship.objects.filter(sponsor_code=code).exists():
                code = f'SP-{timezone.localdate().year}-{Sponsorship.objects.count() + 10001:04d}'

            profile = request.user.account_profile
            profile.phone = form.cleaned_data['phone']
            profile.cnic = form.cleaned_data['cnic']
            try:
                with transaction.atomic():
                    profile.save(update_fields=['phone', 'cnic', 'updated_at'])
                    sponsorship = Sponsorship.objects.create(
                        sponsor=request.user,
                        sponsor_code=code,
                        sponsor_name=request.user.get_full_name() or request.user.username,
                        cnic=form.cleaned_data['cnic'],
                        phone=form.cleaned_data['phone'],
                        email=request.user.email,
                        child=None,
                        monthly_amount=form.cleaned_data['monthly_amount'],
                        support_interests=form.cleaned_data['support_interests'],
                        support_notes=form.cleaned_data['support_notes'].strip(),
                        start_date=form.cleaned_data['start_date'],
                        next_payment_date=form.cleaned_data['start_date'],
                        status='pending',
                        ai_match_score=0,
                        agreement_accepted_at=timezone.now(),
                        agreement_version='sponsor-terms-v1',
                        minimum_commitment_end_date=add_calendar_month(form.cleaned_data['start_date']),
                    )
            except IntegrityError:
                messages.warning(request, 'Your account already has a pending or current sponsorship. One child may be sponsored per account at a time.')
                return redirect('sponsor_dashboard')
            record_audit_log(request, 'CREATE', 'Sponsorship Requests', record_id=sponsorship.sponsor_code, details='Submitted budget-based sponsorship request')
            admins = request.user.__class__.objects.filter(account_profile__role=AccountProfile.ROLE_ADMIN)
            notify_users(
                [request.user],
                'Sponsorship request submitted',
                'A sponsorship request is awaiting review. Sign in to view the request status.',
                reverse('sponsor_dashboard'),
            )
            notify_users(
                admins,
                'Sponsorship request awaiting review',
                'A new sponsorship request is ready for admin review.',
                reverse('sponsorship_detail', kwargs={'pk': sponsorship.pk}),
            )
            messages.success(request, 'Your sponsorship request was sent to the admin for AI matching and approval.')
            return redirect('sponsor_dashboard')
        messages.error(request, 'Please correct the errors below.')
    else:
        form = SponsorApplicationForm(initial={
            'start_date': timezone.localdate(),
            'monthly_amount': 5000,
            'phone': request.user.account_profile.phone,
            'cnic': request.user.account_profile.cnic,
        })

    context = sponsor_dashboard_context(request)
    context.update({'form': form, 'active_section': 'overview', 'page_title': 'Request Sponsorship'})
    return render(request, 'accounts/sponsor_application.html', context)


@login_required(login_url='sponsor_login')
def sponsor_profile(request):
    if not is_sponsor_user(request.user):
        return redirect('index')

    if request.method == 'POST':
        try:
            cnic = normalize_cnic(request.POST.get('cnic'), required=True)
        except ValidationError as error:
            messages.error(request, error.messages[0])
            return redirect('sponsor_profile')

        request.user.first_name = request.POST.get('first_name', '')
        request.user.last_name = request.POST.get('last_name', '')
        request.user.email = request.POST.get('email', '')
        request.user.save()
        profile = request.user.account_profile
        profile.phone = request.POST.get('phone', '')
        profile.cnic = cnic
        profile.save()
        messages.success(request, 'Profile updated successfully.')
        return redirect('sponsor_profile')

    context = sponsor_dashboard_context(request)
    context.update({'active_section': 'profile', 'page_title': 'My Profile'})
    return render(request, 'accounts/sponsor_profile.html', context)


@login_required(login_url='sponsor_login')
def sponsor_change_password(request):
    if not is_sponsor_user(request.user):
        return redirect('index')
    if request.method == 'POST':
        form = PasswordChangeForm(request.user, request.POST)
        if form.is_valid():
            user = form.save()
            update_session_auth_hash(request, user)
            messages.success(request, 'Password changed successfully.')
            return redirect('sponsor_profile')
        messages.error(request, 'Please correct the password errors below.')
    else:
        form = PasswordChangeForm(request.user)
    context = sponsor_dashboard_context(request)
    context.update({'form': form, 'active_section': 'profile', 'page_title': 'Change Password'})
    return render(request, 'accounts/sponsor_change_password.html', context)
