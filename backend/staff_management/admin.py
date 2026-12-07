from django.contrib import admin
from .models import CareIncident, DailyCareLog, StaffCoverage, StaffMember


@admin.register(StaffMember)
class StaffMemberAdmin(admin.ModelAdmin):
    list_display = (
        'staff_id', 'get_user_name', 'position', 'specialization',
        'department', 'shift', 'max_child_assignments', 'employment_status',
    )
    list_filter = ('department', 'shift', 'employment_status', 'joining_date')
    search_fields = (
        'staff_id', 'user__first_name', 'user__last_name', 'user__username',
        'position', 'specialization', 'medical_license',
    )
    
    def get_user_name(self, obj):
        if obj.user:
            return obj.user.get_full_name() or obj.user.username
        return 'No User Linked'
    get_user_name.short_description = 'Full Name'


@admin.register(DailyCareLog)
class DailyCareLogAdmin(admin.ModelAdmin):
    list_display = ('child', 'date', 'shift', 'caretaker', 'hygiene_status', 'rest_status', 'mood')
    list_filter = ('date', 'shift', 'hygiene_status', 'rest_status', 'mood')
    search_fields = ('child__full_name', 'child__child_id', 'caretaker__staff_id')


@admin.register(CareIncident)
class CareIncidentAdmin(admin.ModelAdmin):
    list_display = ('child', 'category', 'severity', 'status', 'assigned_doctor', 'reported_by', 'created_at')
    list_filter = ('category', 'severity', 'status', 'assigned_doctor', 'created_at')
    search_fields = ('child__full_name', 'child__child_id', 'description', 'assigned_doctor__staff_id')
    readonly_fields = ('reported_by', 'created_at', 'updated_at')


@admin.register(StaffCoverage)
class StaffCoverageAdmin(admin.ModelAdmin):
    list_display = (
        'child',
        'role',
        'absent_staff',
        'cover_staff',
        'start_date',
        'end_date',
        'status',
    )
    list_filter = ('role', 'status', 'start_date', 'end_date')
    search_fields = (
        'child__full_name',
        'child__child_id',
        'absent_staff__staff_id',
        'cover_staff__staff_id',
    )
    readonly_fields = ('created_at', 'updated_at')
