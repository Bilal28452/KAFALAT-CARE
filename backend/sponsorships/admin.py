from django.contrib import admin

from .models import ChildNeedsContribution, Sponsorship


@admin.register(Sponsorship)
class SponsorshipAdmin(admin.ModelAdmin):
    list_display = ('sponsor_code', 'sponsor_name', 'child', 'assigned_staff', 'monthly_amount', 'start_date', 'status', 'match_decision_source')
    list_filter = ('status', 'match_decision_source', 'start_date', 'payment_method')
    search_fields = ('sponsor_code', 'sponsor_name', 'cnic', 'phone', 'email', 'child__full_name')


@admin.register(ChildNeedsContribution)
class ChildNeedsContributionAdmin(admin.ModelAdmin):
    list_display = ('title', 'sponsorship', 'amount', 'source', 'status', 'created_at', 'paid_at')
    list_filter = ('source', 'status', 'created_at')
    search_fields = ('title', 'details', 'sponsorship__sponsor_code', 'sponsorship__sponsor_name')
    readonly_fields = tuple(field.name for field in ChildNeedsContribution._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
