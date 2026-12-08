from datetime import timedelta

from allauth.decorators import rate_limit

from django.contrib import messages
from django.conf import settings
from django.contrib.auth import login
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.db.models import Count, Q
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from accounts.rate_limiting import (
    clear_login_failures,
    login_failure_is_limited,
    login_rate_limited_response,
    record_login_failure,
)
from accounts.dashboard import record_audit_log
from accounts.forms import AdminLoginForm
from accounts.models import AccountProfile
from children.models import Attendance, Child, EducationResult, HealthRecord
from meals.models import ChildAllergy, MealRecord


def child_notification_portal_url(notification, portal_url=None):
    portal_url = portal_url or (reverse('child_portal_dashboard') + '?section=')
    source = f'{notification.url} {notification.title} {notification.body}'.casefold()
    child_portal_sections = {
        'checkups': ('checkup', 'vaccin'),
        'health_summary': ('health', 'medical'),
        'attendance': ('attendance',),
        'results': ('result', 'grade', 'exam', 'score'),
        'dietary_notes': ('diet', 'allerg', 'nutrition'),
        'my_class': ('class', 'education', 'school'),
        'meal_history': ('meal', 'food'),
    }
    matching_section = next(
        (
            section
            for section, keywords in child_portal_sections.items()
            if any(keyword in source for keyword in keywords)
        ),
        None,
    )
    return f'{portal_url}{matching_section}' if matching_section else ''


def child_portal_nav_items():
    portal_url = reverse('child_portal_dashboard') + '?section='
    return [
        {'id': 'overview', 'label': 'Dashboard', 'icon': 'bi bi-speedometer2', 'url': f'{portal_url}overview'},
        {
            'id': 'education', 'label': 'Education', 'icon': 'bi bi-book',
            'url': f'{portal_url}my_class',
            'subitems': [
                {'id': 'my_class', 'label': 'My Class', 'icon': 'bi bi-mortarboard', 'url': f'{portal_url}my_class'},
                {'id': 'results', 'label': 'My Results', 'icon': 'bi bi-award', 'url': f'{portal_url}results'},
                {'id': 'attendance', 'label': 'My Attendance', 'icon': 'bi bi-calendar-check', 'url': f'{portal_url}attendance'},
            ],
        },
        {
            'id': 'health', 'label': 'Health', 'icon': 'bi bi-heart-pulse',
            'url': f'{portal_url}health_summary',
            'subitems': [
                {'id': 'health_summary', 'label': 'Health Summary', 'icon': 'bi bi-clipboard2-pulse', 'url': f'{portal_url}health_summary'},
                {'id': 'checkups', 'label': 'Check-up History', 'icon': 'bi bi-calendar2-heart', 'url': f'{portal_url}checkups'},
            ],
        },
        {
            'id': 'meals', 'label': 'Meals', 'icon': 'bi bi-egg-fried',
            'url': f'{portal_url}meal_history',
            'subitems': [
                {'id': 'meal_history', 'label': 'Meal History', 'icon': 'bi bi-journal-text', 'url': f'{portal_url}meal_history'},
                {'id': 'dietary_notes', 'label': 'Dietary Notes', 'icon': 'bi bi-card-text', 'url': f'{portal_url}dietary_notes'},
            ],
        },
        {'id': 'profile_details', 'label': 'My Profile', 'icon': 'bi bi-person-circle', 'url': reverse('user_profile')},
        {'id': 'change_password', 'label': 'Change Password', 'icon': 'bi bi-key', 'url': reverse('user_change_password')},
    ]


@rate_limit(action="login")
def child_portal_login(request):
    if request.user.is_authenticated:
        profile = getattr(request.user, 'account_profile', None)
        if profile and profile.role == AccountProfile.ROLE_CHILD:
            return redirect('child_portal_dashboard')

    if request.method == 'POST':
        if login_failure_is_limited(request):
            return login_rate_limited_response(request)

        data = request.POST.copy()
        data['role'] = AccountProfile.ROLE_CHILD
        form = AdminLoginForm(request, data, allow_child=True)
        if form.is_valid():
            clear_login_failures(request)
            login(request, form.user, backend='django.contrib.auth.backends.ModelBackend')
            request.session.set_expiry(
                settings.SESSION_COOKIE_AGE if form.cleaned_data.get('remember') else 0
            )
            messages.success(request, 'Signed in to the Child Portal.')
            return redirect('child_portal_dashboard')
        if not form.awaiting_approval:
            if record_login_failure(request):
                return login_rate_limited_response(request)
            messages.error(request, 'Please check your email and password.')
    else:
        form = AdminLoginForm(
            request,
            initial={'role': AccountProfile.ROLE_CHILD},
            allow_child=True,
        )
    return render(request, 'accounts/child_login.html', {'form': form})


@login_required(login_url='/accounts/child/login/')
def child_portal_dashboard(request):
    profile = getattr(request.user, 'account_profile', None)
    if not profile or profile.role != AccountProfile.ROLE_CHILD:
        messages.error(request, 'Only child portal accounts can access this page.')
        return redirect('index')

    child = Child.objects.select_related('education_record').filter(
        portal_user=request.user,
    ).first()
    if child is None:
        messages.error(request, 'Your child portal account is not linked yet. Please contact the administrator.')
        return redirect('index')

    today = timezone.localdate()
    week_start = today - timedelta(days=today.weekday())
    portal_url = reverse('child_portal_dashboard') + '?section='
    nav_items = child_portal_nav_items()
    valid_sections = {
        'overview', 'my_class', 'results', 'attendance', 'health_summary', 'checkups',
        'meal_history', 'dietary_notes', 'profile_details', 'change_password',
    }
    active_section = request.GET.get('section', 'overview')
    if active_section not in valid_sections:
        active_section = 'overview'

    password_form = None
    if active_section == 'change_password':
        password_form = PasswordChangeForm(
            request.user,
            request.POST if request.method == 'POST' else None,
        )
        for field in password_form.fields.values():
            field.widget.attrs.update({'class': 'form-control'})
        if request.method == 'POST' and password_form.is_valid():
            user = password_form.save()
            update_session_auth_hash(request, user)
            messages.success(request, 'Your password has been changed.')
            return redirect(f'{portal_url}change_password')

    attendance = Attendance.objects.filter(child=child)
    attendance_totals = attendance.aggregate(
        total=Count('pk'),
        attended=Count('pk', filter=Q(status__in=['present', 'late'])),
    )
    attendance_percent = round(
        attendance_totals['attended'] * 100 / attendance_totals['total'],
    ) if attendance_totals['total'] else 0

    meal_records = MealRecord.objects.filter(child=child)
    week_meals = meal_records.filter(date__gte=week_start, date__lte=today)
    results = EducationResult.objects.filter(child=child).select_related(
        'course', 'teacher__user',
    )
    health_records = HealthRecord.objects.filter(child=child).order_by('-last_checkup')
    allergy_info = ChildAllergy.objects.filter(child=child).first()
    education = getattr(child, 'education_record', None)
    child_name = child.full_name
    context = {
        'child': child,
        'education': education,
        'child_name': child_name,
        'user_initials': ''.join(part[0] for part in child_name.split()[:2]).upper() or 'ST',
        'admin_name': child_name,
        'admin_role': 'Child Portal',
        'show_dashboard_nav': True,
        'active_section': active_section,
        'nav_items': nav_items,
        'password_form': password_form,
        'latest_health_record': health_records.first(),
        'upcoming_checkups': health_records.filter(next_checkup__gte=today).order_by('next_checkup')[:8],
        'checkup_history': health_records[:12],
        'allergy_info': allergy_info,
        'attendance_percent': attendance_percent,
        'attendance_count': attendance_totals['total'],
        'present_count': attendance_totals['attended'],
        'result_count': results.count(),
        'meal_week_count': week_meals.count(),
        'meals_completed_week': week_meals.filter(status__in=['ate_fully', 'partially_ate']).count(),
        'recent_results': results[:8],
        'recent_attendance': attendance[:10],
        'recent_meals': meal_records[:10],
        'page_title': 'Dashboard',
    }
    context['active_nav_item'] = next(
        (subitem for item in nav_items for subitem in item.get('subitems', []) if subitem['id'] == active_section),
        next((item for item in nav_items if item['id'] == active_section), nav_items[0]),
    )
    if active_section == 'profile_details':
        context['active_nav_item'] = {'id': 'profile_details', 'label': 'My Profile'}
    elif active_section == 'change_password':
        context['active_nav_item'] = {'id': 'change_password', 'label': 'Change Password'}
    for item in nav_items:
        item['is_active'] = item['id'] == active_section or any(
            subitem['id'] == active_section for subitem in item.get('subitems', [])
        )
    context['page_title'] = context['active_nav_item']['label']

    record_audit_log(request, 'VIEW', 'Child Portal', record_id=child.child_id, details='Viewed child portal dashboard')
    return render(request, 'accounts/child_portal_dashboard.html', context)
