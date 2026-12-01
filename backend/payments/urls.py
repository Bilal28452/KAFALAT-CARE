from django.urls import path

from . import views


urlpatterns = [
    path('webhook/', views.safepay_webhook, name='safepay_webhook'),
    path('return/', views.payment_return, name='payment_return'),
    path('cancel/', views.payment_cancel, name='payment_cancel'),
    path('status/', views.payment_status, name='payment_status'),
    path('receipts/<int:payment_id>/download/', views.payment_receipt_download, name='payment_receipt_download'),
    path('history/donations/', views.admin_donation_payment_history, name='admin_donation_payment_history'),
    path('history/sponsorships/', views.admin_sponsorship_payment_history, name='admin_sponsorship_payment_history'),
    path('donations/<int:donation_id>/checkout/', views.donation_checkout, name='donation_checkout'),
    path('sponsorships/<int:sponsorship_id>/checkout/', views.sponsorship_checkout, name='sponsorship_checkout'),
    path('child-needs/sponsorships/<int:sponsorship_id>/create/', views.sponsor_child_needs_contribution_create, name='sponsor_child_needs_contribution_create'),
    path('child-needs/contributions/<int:contribution_id>/checkout/', views.sponsor_child_needs_contribution_checkout, name='sponsor_child_needs_contribution_checkout'),
]
