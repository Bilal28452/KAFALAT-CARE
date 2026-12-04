from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponseBadRequest
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from accounts.views import is_admin_user, resolve_redirect
from accounts.dashboard import record_audit_log
from payments.models import Payment
from .models import Donation
from .forms import DonationForm
from .forecasting import make_forecast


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

    source = request.GET.get('source', 'demo')
    if source not in {'demo', 'actual'}:
        return HttpResponseBadRequest('Choose demo or actual donation data.')

    forecast = make_forecast(source)
    record_audit_log(
        request,
        'VIEW',
        'Donation Forecast',
        details=f'Viewed donation forecast using {source} data',
    )

    history = forecast['history']
    chart_labels = [item['month'].strftime('%b %Y') for item in history]
    chart_actual = [float(item['amount']) for item in history]
    chart_forecast = []
    if history:
        chart_labels.extend([
            forecast['current_month'].strftime('%b %Y'),
            forecast['forecast_month'].strftime('%b %Y'),
        ])
        chart_actual.extend([None, None])
        chart_forecast = [None] * (len(history) + 2)
        if forecast['can_forecast']:
            chart_forecast[-1] = float(forecast['forecast_amount'])

    amount_unit_label = 'dataset units (currency unspecified)' if forecast['is_demo'] else 'PKR'

    def format_forecast_amount(amount):
        if forecast['is_demo']:
            return f'{amount:,.2f} dataset units'
        return f'PKR {amount:,.0f}'

    for item in history:
        item['formatted_amount'] = format_forecast_amount(item['amount'])

    yearly_totals = {}
    for item in history:
        year = item['month'].year
        yearly_totals[year] = yearly_totals.get(year, 0) + item['amount']
    yearly_history = [
        {
            'year': year,
            'amount': amount,
            'formatted_amount': format_forecast_amount(amount),
        }
        for year, amount in sorted(yearly_totals.items(), reverse=True)
    ]

    confidence_color = {
        'Higher': 'success',
        'Moderate': 'warning',
        'Low': 'danger',
        'Insufficient data': 'secondary',
    }[forecast['confidence']]
    context = {
        **forecast,
        'confidence_color': confidence_color,
        'amount_unit_label': amount_unit_label,
        'yearly_history': yearly_history,
        'chart_data': {
            'labels': chart_labels,
            'actual': chart_actual,
            'forecast': chart_forecast,
        },
        'forecast_amount_display': (
            format_forecast_amount(forecast['forecast_amount'])
            if forecast['can_forecast'] else ''
        ),
        'lower_bound_display': (
            format_forecast_amount(forecast['lower_bound'])
            if forecast['can_forecast'] else ''
        ),
        'upper_bound_display': (
            format_forecast_amount(forecast['upper_bound'])
            if forecast['can_forecast'] else ''
        ),
        'recent_average_display': (
            format_forecast_amount(forecast['recent_average'])
            if forecast['can_forecast'] else ''
        ),
        'source_url': reverse('donation_forecast'),
    }
    return render(request, 'donations/donation_forecast.html', context)
