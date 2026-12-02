from django.contrib import admin

from .models import SupportMessage, SupportTicket


class SupportMessageInline(admin.TabularInline):
    model = SupportMessage
    extra = 0
    readonly_fields = ('sender', 'created_at', 'read_at')


@admin.register(SupportTicket)
class SupportTicketAdmin(admin.ModelAdmin):
    list_display = (
        'subject',
        'requester',
        'requester_role',
        'status',
        'priority',
        'urgent_flag',
        'assigned_admin',
        'updated_at',
    )
    list_filter = ('requester_role', 'category', 'status', 'priority', 'urgent_flag')
    search_fields = ('subject', 'requester__username', 'requester__email')
    inlines = (SupportMessageInline,)


@admin.register(SupportMessage)
class SupportMessageAdmin(admin.ModelAdmin):
    list_display = ('ticket', 'sender', 'is_internal_note', 'created_at', 'read_at')
    list_filter = ('is_internal_note', 'created_at')
    search_fields = ('ticket__subject', 'sender__username', 'body')
