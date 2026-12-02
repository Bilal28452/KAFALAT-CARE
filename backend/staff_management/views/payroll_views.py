from decimal import Decimal
from calendar import month_name

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from accounts.dashboard import record_audit_log
from accounts.views.auth_views import is_admin_user
from sponsorships.notifications import notify_users

from ..access import get_active_staff_member
from ..forms import SalaryRecordForm
from ..models import SalaryRecord, StaffMember
from .staff_portal import staff_workspace_context


def _admin_payroll_context(request):
    from accounts.views.dashboard_views import dashboard_context

    context = dashboard_context(request)
    context.update({
        'is_staff_portal': False,
        'section': 'staff',
        'page_title': 'Salary & Payroll',
    })
    return context


def _notify_salary_record(salary, title):
    if not salary.staff.user_id:
        return
    period = f'{salary.month:02d}/{salary.year}'
    body = (
        f'Your salary record for {period} has been updated. '
        f'Net salary: PKR {salary.net_salary:,.2f}. '
        f'Status: {salary.get_payment_status_display()}.'
    )
    if salary.amount_paid is not None:
        body += f' Amount recorded as paid: PKR {salary.amount_paid:,.2f}.'
    if salary.payment_date:
        body += f' Payment date: {salary.payment_date:%b %d, %Y}.'
    if salary.payment_reference:
        body += f' Reference: {salary.payment_reference}.'
    notify_users([salary.staff.user], title, body, reverse('staff_payroll'))


def _salary_form_context(request, form, salary=None):
    context = _admin_payroll_context(request)
    context.update({
        'form': form,
        'salary': salary,
        'action': 'Edit' if salary else 'Create',
        'page_title': 'Edit Salary Record' if salary else 'Record Staff Salary',
    })
    return context


@login_required(login_url='admin_login')
def staff_payroll(request):
    if not is_admin_user(request.user):
        staff_member = get_active_staff_member(request.user)
        if staff_member is None:
            messages.error(request, 'Only active staff accounts can view salary records.')
            return redirect('index')

        salaries = list(
            SalaryRecord.objects.filter(staff=staff_member)
            .select_related('staff__user')
            .order_by('-year', '-month')
        )
        total_paid = sum(
            (salary.amount_paid or Decimal('0.00') for salary in salaries),
            Decimal('0.00'),
        )
        known_balances = [
            salary.remaining_balance
            for salary in salaries
            if salary.remaining_balance is not None
        ]
        latest_salary = salaries[0] if salaries else None
        context = staff_workspace_context(request, staff_member, 'staff_payroll')
        context.update({
            'salaries': salaries,
            'latest_salary': latest_salary,
            'total_paid': total_paid,
            'total_net_salary': sum((salary.net_salary for salary in salaries), Decimal('0.00')),
            'total_balance_due': sum(known_balances, Decimal('0.00')),
            'unconfirmed_payment_count': sum(
                salary.payment_status == 'partial' and salary.amount_paid is None
                for salary in salaries
            ),
        })
        return render(request, 'staff_management/staff_payroll.html', context)

    month_filter = request.GET.get('month', '')
    year_filter = request.GET.get('year', '')
    staff_search = request.GET.get('staff_search', '')
    payment_status_filter = request.GET.get('payment_status', '')

    month_filter_int = int(month_filter) if month_filter.isdigit() and 1 <= int(month_filter) <= 12 else None
    year_filter_int = int(year_filter) if year_filter.isdigit() and 2000 <= int(year_filter) <= 2100 else None
    salaries = SalaryRecord.objects.select_related('staff__user').all()
    if month_filter_int:
        salaries = salaries.filter(month=month_filter_int)
    if year_filter_int:
        salaries = salaries.filter(year=year_filter_int)
    if payment_status_filter in {'pending', 'partial', 'paid'}:
        salaries = salaries.filter(payment_status=payment_status_filter)

    staff_salary_history = None
    staff_name = None
    selected_staff = None
    if staff_search:
        matching_staff = StaffMember.objects.filter(
            Q(staff_id__icontains=staff_search)
            | Q(user__first_name__icontains=staff_search)
            | Q(user__last_name__icontains=staff_search)
            | Q(user__username__icontains=staff_search)
        ).select_related('user')
        selected_staff = matching_staff.first()
        if selected_staff:
            staff_name = (
                selected_staff.user.get_full_name() or selected_staff.user.username
                if selected_staff.user_id else selected_staff.staff_id
            )
            staff_salary_history = SalaryRecord.objects.filter(staff=selected_staff).order_by('-year', '-month')
            salaries = salaries.filter(staff=selected_staff)

    staff_without_salary = []
    if month_filter_int and year_filter_int:
        staff_with_salary_ids = SalaryRecord.objects.filter(
            month=month_filter_int,
            year=year_filter_int,
        ).values_list('staff_id', flat=True)
        staff_without_salary = StaffMember.objects.filter(
            employment_status='active',
            user__is_active=True,
            user__account_profile__role='staff',
        ).exclude(pk__in=staff_with_salary_ids).select_related('user')

    current_year = timezone.localdate().year
    known_years = list(
        SalaryRecord.objects.order_by()
        .values_list('year', flat=True)
        .distinct()
    )
    years = sorted(set(known_years + [current_year]), reverse=True)
    months = [(month, month_name[month]) for month in range(1, 13)]

    context = _admin_payroll_context(request)
    context.update({
        'salaries': salaries.order_by('-year', '-month', 'staff__staff_id'),
        'staff_without_salary': staff_without_salary,
        'month_filter': month_filter,
        'year_filter': year_filter,
        'staff_search': staff_search,
        'payment_status_filter': payment_status_filter,
        'staff_salary_history': staff_salary_history,
        'staff_name': staff_name,
        'selected_staff': selected_staff,
        'months': months,
        'years': years,
    })
    return render(request, 'staff_management/staff_payroll.html', context)


@login_required(login_url='admin_login')
def staff_payroll_create(request):
    if not is_admin_user(request.user):
        messages.error(request, 'Only administrators can create salary records.')
        return redirect('index')

    today = timezone.localdate()
    initial = {
        'month': today.month,
        'year': today.year,
        'base_salary': '0.00',
        'amount_paid': '0.00',
    }
    staff_id = request.GET.get('staff')
    if staff_id and staff_id.isdigit():
        initial_staff = StaffMember.objects.filter(
            pk=staff_id,
            user__is_active=True,
            user__account_profile__role='staff',
        ).first()
        if initial_staff:
            initial['staff'] = initial_staff.pk
            initial['base_salary'] = initial_staff.salary
    month = request.GET.get('month')
    year = request.GET.get('year')
    if month and month.isdigit() and 1 <= int(month) <= 12:
        initial['month'] = int(month)
    if year and year.isdigit() and 2000 <= int(year) <= 2100:
        initial['year'] = int(year)

    form = SalaryRecordForm(request.POST or None, initial=initial)
    if request.method == 'POST' and form.is_valid():
        salary = form.save()
        record_audit_log(
            request,
            'CREATE',
            'Staff Payroll',
            record_id=str(salary.pk),
            details=f'Created salary record for {salary.staff.staff_id} for {salary.month:02d}/{salary.year}.',
        )
        _notify_salary_record(salary, 'Salary statement available')
        messages.success(request, f'Salary record created for {salary.staff.staff_id}.')
        return redirect('staff_payroll')

    return render(request, 'staff_management/staff_payroll_form.html', _salary_form_context(request, form))


@login_required(login_url='admin_login')
def staff_payroll_edit(request, pk):
    if not is_admin_user(request.user):
        messages.error(request, 'Only administrators can edit salary records.')
        return redirect('index')

    salary = get_object_or_404(SalaryRecord.objects.select_related('staff__user'), pk=pk)
    old_payment_details = (
        salary.payment_status,
        salary.amount_paid,
        salary.payment_date,
        salary.payment_method,
        salary.payment_reference,
    )
    form = SalaryRecordForm(request.POST or None, instance=salary)
    if request.method == 'POST' and form.is_valid():
        salary = form.save()
        record_audit_log(
            request,
            'UPDATE',
            'Staff Payroll',
            record_id=str(salary.pk),
            details=f'Updated salary/payment details for {salary.staff.staff_id} for {salary.month:02d}/{salary.year}.',
        )
        new_payment_details = (
            salary.payment_status,
            salary.amount_paid,
            salary.payment_date,
            salary.payment_method,
            salary.payment_reference,
        )
        if new_payment_details != old_payment_details:
            _notify_salary_record(salary, 'Salary payment status updated')
        messages.success(request, 'Salary record updated.')
        return redirect('staff_payroll')

    return render(
        request,
        'staff_management/staff_payroll_form.html',
        _salary_form_context(request, form, salary),
    )
