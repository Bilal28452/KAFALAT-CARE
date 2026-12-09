from decimal import Decimal
from calendar import month_name

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, F, Q, Sum, Value
from django.db.models.functions import Greatest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from accounts.dashboard import record_audit_log
from accounts.views.auth_views import is_admin_user
from core.pagination import paginate_queryset
from sponsorships.notifications import notify_users

from ..access import get_active_staff_member
from ..forms import SalaryPaymentConfirmationForm, SalaryRecordForm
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
    if salary.amount_paid is not None and salary.amount_paid > 0:
        body += f' Amount recorded as paid: PKR {salary.amount_paid:,.2f}.'
    if salary.payment_date:
        body += f' Payment date: {salary.payment_date:%b %d, %Y}.'
    if salary.payment_reference:
        body += f' Reference: {salary.payment_reference}.'
    notify_users([salary.staff.user], title, body, reverse('staff_payroll'))


def _salary_amount_due(salary):
    remaining = salary.remaining_balance
    return remaining if remaining is not None else salary.net_salary


def _salary_form_context(request, form, salary=None):
    context = _admin_payroll_context(request)
    context.update({
        'form': form,
        'salary': salary,
        'action': 'Edit' if salary else 'Create',
        'page_title': 'Salary & Payroll',
        'staff_salary_by_id': {
            str(staff_id): str(amount)
            for staff_id, amount in form.fields['staff'].queryset.values_list('pk', 'salary')
        },
    })
    return context


@login_required(login_url='admin_login')
def staff_payroll(request):
    if not is_admin_user(request.user):
        staff_member = get_active_staff_member(request.user)
        if staff_member is None:
            messages.error(request, 'Only active staff accounts can view salary records.')
            return redirect('index')

        salaries = (
            SalaryRecord.objects.filter(staff=staff_member)
            .select_related('staff__user')
            .order_by('-year', '-month', '-pk')
        )
        totals = salaries.aggregate(
            total_paid=Sum('amount_paid'),
            total_net_salary=Sum('net_salary'),
            total_balance_due=Sum(
                Greatest(F('net_salary') - F('amount_paid'), Value(Decimal('0.00'))),
                filter=Q(amount_paid__isnull=False),
            ),
            unconfirmed_payment_count=Count(
                'pk',
                filter=Q(payment_status='partial', amount_paid__isnull=True),
            ),
        )
        latest_salary = salaries.first()
        total_salary_records = salaries.count()
        page_obj, filter_query = paginate_queryset(request, salaries)
        context = staff_workspace_context(request, staff_member, 'staff_payroll')
        context.update({
            'salaries': page_obj.object_list,
            'page_obj': page_obj,
            'filter_query': filter_query,
            'total_salary_records': total_salary_records,
            'latest_salary': latest_salary,
            'total_paid': totals['total_paid'] or Decimal('0.00'),
            'total_net_salary': totals['total_net_salary'] or Decimal('0.00'),
            'total_balance_due': totals['total_balance_due'] or Decimal('0.00'),
            'unconfirmed_payment_count': totals['unconfirmed_payment_count'],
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
            staff_salary_history = SalaryRecord.objects.filter(staff=selected_staff).order_by(
                '-year', '-month', '-pk',
            )
            salaries = salaries.filter(staff=selected_staff)

    staff_without_salary = StaffMember.objects.none()
    if month_filter_int and year_filter_int:
        staff_with_salary_ids = SalaryRecord.objects.filter(
            month=month_filter_int,
            year=year_filter_int,
        ).values_list('staff_id', flat=True)
        staff_without_salary = StaffMember.objects.filter(
            employment_status='active',
            user__is_active=True,
            user__account_profile__role='staff',
        ).exclude(pk__in=staff_with_salary_ids).select_related('user').order_by(
            '-created_at', '-pk',
        )
    missing_salary_page_obj = None
    missing_salary_filter_query = ''
    if staff_without_salary.exists():
        missing_salary_page_obj, missing_salary_filter_query = paginate_queryset(
            request,
            staff_without_salary,
            page_parameter='missing_salary_page',
        )
        staff_without_salary = missing_salary_page_obj.object_list

    current_year = timezone.localdate().year
    known_years = list(
        SalaryRecord.objects.order_by()
        .values_list('year', flat=True)
        .distinct()
    )
    years = sorted(set(known_years + [current_year]), reverse=True)
    months = [(month, month_name[month]) for month in range(1, 13)]

    context = _admin_payroll_context(request)
    salaries = salaries.order_by('-year', '-month', '-pk')
    page_obj, filter_query = paginate_queryset(request, salaries)
    context.update({
        'salaries': page_obj.object_list,
        'page_obj': page_obj,
        'filter_query': filter_query,
        'staff_without_salary': staff_without_salary,
        'missing_salary_page_obj': missing_salary_page_obj,
        'missing_salary_filter_query': missing_salary_filter_query,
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
    if salary.payment_status == 'paid':
        messages.info(request, 'This salary is already paid and cannot be edited.')
        return redirect('staff_payroll')

    form = SalaryRecordForm(request.POST or None, instance=salary)
    if request.method == 'POST' and form.is_valid():
        salary = form.save()
        record_audit_log(
            request,
            'UPDATE',
            'Staff Payroll',
            record_id=str(salary.pk),
            details=f'Updated salary details for {salary.staff.staff_id} for {salary.month:02d}/{salary.year}.',
        )
        messages.success(request, 'Salary record updated.')
        return redirect('staff_payroll')

    return render(
        request,
        'staff_management/staff_payroll_form.html',
        _salary_form_context(request, form, salary),
    )


@login_required(login_url='admin_login')
def staff_payroll_mark_paid(request, pk):
    if not is_admin_user(request.user):
        messages.error(request, 'Only administrators can confirm salary payments.')
        return redirect('index')

    salary = get_object_or_404(
        SalaryRecord.objects.select_related('staff__user'),
        pk=pk,
    )
    if salary.payment_status == 'paid':
        messages.info(request, 'Salary for this month is already paid.')
        return redirect('staff_payroll')
    if salary.net_salary <= 0:
        messages.error(request, 'A salary with a zero net amount cannot be marked paid.')
        return redirect('staff_payroll')

    form = SalaryPaymentConfirmationForm(
        request.POST or None,
        initial={'expected_amount': _salary_amount_due(salary)},
    )
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            salary = SalaryRecord.objects.select_for_update().get(pk=pk)
            if salary.payment_status == 'paid':
                messages.info(request, 'Salary for this month is already paid.')
                return redirect('staff_payroll')
            if salary.net_salary <= 0:
                messages.error(request, 'A salary with a zero net amount cannot be marked paid.')
                return redirect('staff_payroll')

            remaining_amount = _salary_amount_due(salary)
            if form.cleaned_data['expected_amount'] != remaining_amount:
                messages.warning(request, 'This salary amount changed. Review the updated amount before confirming it as paid.')
                return redirect('staff_payroll_mark_paid', pk=pk)
            salary.amount_paid = salary.net_salary
            salary.payment_date = form.cleaned_data['payment_date']
            salary.payment_method = form.cleaned_data['payment_method']
            salary.payment_reference = form.cleaned_data['payment_reference']
            salary.payment_status = 'paid'
            salary.save(update_fields=[
                'amount_paid',
                'payment_date',
                'payment_method',
                'payment_reference',
                'payment_status',
                'net_salary',
                'updated_at',
            ])

        record_audit_log(
            request,
            'UPDATE',
            'Staff Payroll',
            record_id=str(salary.pk),
            details=(
                f'Confirmed salary transfer of PKR {remaining_amount:,.2f}; '
                f'total paid is PKR {salary.net_salary:,.2f} '
                f'for {salary.staff.staff_id} for {salary.month:02d}/{salary.year} '
                f'by {salary.get_payment_method_display()}.'
            ),
        )
        _notify_salary_record(salary, 'Salary marked as paid')
        messages.success(
            request,
            f'Salary for {salary.staff.staff_id} ({salary.month:02d}/{salary.year}) marked paid.',
        )
        return redirect('staff_payroll')

    context = _admin_payroll_context(request)
    context.update({
        'salary': salary,
        'form': form,
        'remaining_amount': _salary_amount_due(salary),
        'page_title': 'Confirm salary payment',
    })
    return render(request, 'staff_management/staff_payroll_mark_paid.html', context)
