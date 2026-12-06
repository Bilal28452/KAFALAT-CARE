from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from accounts.views import is_admin_user, resolve_redirect
from accounts.dashboard import record_audit_log
from payments.models import Payment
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
