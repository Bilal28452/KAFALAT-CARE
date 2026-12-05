from calendar import month_name
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Sum
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from accounts.views import dashboard_context, is_admin_user, resolve_redirect
from accounts.dashboard import record_audit_log
from payments.models import Payment
from forecasting.django_adapter import get_forecast
from .forecast_notifications import notify_admins_of_forecast
from .models import Donation
from .forms import DonationForm


# ==================== DONATION CRUD VIEWS ====================

@login_required(login_url='admin_login')
def donation_list(request):
    """List all donations with search and filter"""
    if not is_admin_user(request.user):
        messages.error(request, 'Access denied.')
        return redirect('index')
    
    record_audit_log(request, 'VIEW', 'Donations', details='Viewed donations list')
    return redirect(f"{reverse('dashboard')}?section=donations")


@login_required(login_url='admin_login')
def donation_create(request):
    """Create a new donation record"""
    if not is_admin_user(request.user):
        messages.error(request, 'Access denied.')
        return redirect('index')
    
    if request.method == 'POST':
        form = DonationForm(request.POST)
        if form.is_valid():
            donation = form.save(commit=False)
            # Link to logged-in user if they have an account
            if request.user.is_authenticated:
                donation.donor = request.user
            donation.save()
            
            record_audit_log(
                request, 'CREATE', 'Donations',
                record_id=str(donation.pk),
                details=f'Created donation record: {donation.donor_name} - PKR {donation.amount}'
            )
            messages.success(request, f'Donation from {donation.donor_name} recorded successfully.')
            return redirect(resolve_redirect(request, reverse('donation_detail', kwargs={'pk': donation.pk})))
        else:
            messages.error(request, 'Please correct the errors below.')
    else:
        form = DonationForm()
    
    context = {'form': form, 'action': 'Create'}
    return render(request, 'donations/donation_form.html', context)


@login_required(login_url='admin_login')
def donation_detail(request, pk):
    """View detailed donation information"""
    if not is_admin_user(request.user):
        messages.error(request, 'Access denied.')
        return redirect('index')
    
    donation = get_object_or_404(Donation, pk=pk)
    
    record_audit_log(
        request, 'VIEW', 'Donations',
        record_id=str(donation.pk),
        details=f'Viewed donation details: {donation.donor_name}'
    )
    
    receipt_payment = donation.payment_transactions.filter(
        status=Payment.STATUS_PAID,
    ).order_by('-paid_at', '-created_at').first()
    context = {'donation': donation, 'receipt_payment': receipt_payment}
    return render(request, 'donations/donation_detail.html', context)


@login_required(login_url='admin_login')
def donation_update(request, pk):
    """Retain the legacy URL while making donation records read-only."""
    if not is_admin_user(request.user):
        messages.error(request, 'Access denied.')
        return redirect('index')
    
    donation = get_object_or_404(Donation, pk=pk)
    messages.info(request, 'Donation records are read-only after they are recorded.')
    return redirect('donation_detail', pk=donation.pk)


@login_required(login_url='admin_login')
def donation_delete(request, pk):
    """Retain the legacy URL while preventing donation deletion."""
    if not is_admin_user(request.user):
        messages.error(request, 'Access denied.')
        return redirect('index')
    
    donation = get_object_or_404(Donation, pk=pk)
    messages.info(request, 'Donation records cannot be deleted.')
    return redirect('donation_detail', pk=donation.pk)


@login_required(login_url='admin_login')
def donation_forecast(request):
    if not is_admin_user(request.user):
        messages.error(request, 'Access denied.')
        return redirect('index')

    requested_source = request.GET.get('source', '')
    source = requested_source if requested_source in {'demo', 'real'} else 'auto'
    forecast = get_forecast(source)
    forecast_alerts = notify_admins_of_forecast(forecast)
    selected_source = (
        'demo' if forecast.get('mode') == 'synthetic'
        else 'real' if forecast.get('mode') == 'real'
        else source if source in {'demo', 'real'}
        else 'demo'
    )

    completed_donations = Donation.objects.filter(status='completed')
    years = [
        item.year
        for item in completed_donations.dates('donated_at', 'year', order='DESC')
    ]
    year_filter = request.GET.get('year', '')
    month_filter = request.GET.get('month', '')
    year_value = int(year_filter) if year_filter.isdigit() and int(year_filter) in years else None
    month_value = int(month_filter) if month_filter.isdigit() and 1 <= int(month_filter) <= 12 else None

    filtered_donations = completed_donations
    if year_value:
        filtered_donations = filtered_donations.filter(donated_at__year=year_value)
    if month_value:
        filtered_donations = filtered_donations.filter(donated_at__month=month_value)

    daily_history = (
        filtered_donations.values('donated_at')
        .annotate(donation_count=Count('pk'), amount=Sum('amount'))
        .order_by('-donated_at')
    )
    page_obj = Paginator(daily_history, 25).get_page(request.GET.get('page'))
    filter_params = request.GET.copy()
    filter_params.pop('page', None)

    record_audit_log(
        request,
        'VIEW',
        'Donation Forecast',
        details=f'Viewed donation forecast using {selected_source} data',
    )

    context = dashboard_context(
        request,
        active_section='ai',
        load_management_section=False,
    )
    context.update({
        'page_title': 'Donation Forecasting',
        'forecast': forecast,
        'forecast_alerts': forecast_alerts,
        'selected_source': selected_source,
        'chart_data': forecast.get('chart_data', {}),
        'forecast_available': forecast.get('forecast_available', False),
        'forecast_total': sum(item['amount'] for item in forecast.get('forecast', [])),
        'history_total': sum(item['amount'] for item in forecast.get('history', [])),
        'donation_count': completed_donations.count(),
        'page_obj': page_obj,
        'years': years,
        'months': [(number, month_name[number]) for number in range(1, 13)],
        'year_filter': str(year_value) if year_value else '',
        'month_filter': str(month_value) if month_value else '',
        'filter_query': filter_params.urlencode(),
    })
    return render(request, 'donations/donation_forecast.html', context)
