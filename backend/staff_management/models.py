from decimal import Decimal
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone

from accounts.cnic import normalize_cnic


class StaffMember(models.Model):
    STATUS_CHOICES = [
        ('active', 'Active'),
        ('probation', 'Probation'),
        ('inactive', 'Inactive'),
    ]
    SHIFT_CHOICES = [
        ('morning', 'Morning'),
        ('evening', 'Evening'),
        ('night', 'Night'),
        ('rotating', 'Rotating'),
    ]

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    staff_id = models.CharField(max_length=30, unique=True)
    photo = models.ImageField(upload_to='staff/photos/', blank=True, null=True)
    position = models.CharField(max_length=100)
    department = models.CharField(max_length=100)
    shift = models.CharField(max_length=20, choices=SHIFT_CHOICES, default='morning')
    salary = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    joining_date = models.DateField(default=timezone.localdate)
    experience = models.CharField(max_length=80, blank=True)
    qualification = models.CharField(max_length=120, blank=True)
    specialization = models.CharField(max_length=120, blank=True)
    medical_license = models.CharField(max_length=100, blank=True)
    employment_status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='active')
    max_child_assignments = models.PositiveIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1)],
        help_text='Maximum direct child assignments. Leave blank for the role default; teachers must have a class-size limit.',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['staff_id']

    def clean(self):
        super().clean()
        if not self.user_id:
            raise ValidationError({'user': 'Link this staff record to a staff account with a valid CNIC.'})

        profile = getattr(self.user, 'account_profile', None)
        if profile is None or profile.role != 'staff':
            raise ValidationError({'user': 'Select a staff account with a valid CNIC.'})
        try:
            normalize_cnic(profile.cnic, required=True)
        except ValidationError as error:
            raise ValidationError({'user': error})

    def __str__(self):
        return f'{self.staff_id} - {self.full_name}'

    @property
    def full_name(self):
        if not self.user_id:
            return self.staff_id
        return self.user.get_full_name().strip() or self.user.get_username()


class StaffAttendance(models.Model):
    STATUS_CHOICES = [
        ('present', 'Present'),
        ('absent', 'Absent'),
        ('late', 'Late'),
        ('leave', 'On Leave'),
        ('half_day', 'Half Day'),
    ]

    staff = models.ForeignKey(StaffMember, on_delete=models.CASCADE, related_name='attendances')
    date = models.DateField(default=timezone.localdate)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='present')
    check_in_time = models.TimeField(null=True, blank=True)
    check_out_time = models.TimeField(null=True, blank=True)
    remarks = models.TextField(blank=True)
    marked_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ['staff', 'date']
        ordering = ['-date']

    def __str__(self):
        return f"{self.staff.staff_id} - {self.date} - {self.get_status_display()}"


class LeaveRequest(models.Model):
    LEAVE_TYPES = [
        ('sick', 'Sick Leave'),
        ('casual', 'Casual Leave'),
        ('annual', 'Annual Leave'),
        ('emergency', 'Emergency Leave'),
        ('unpaid', 'Unpaid Leave'),
    ]

    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
        ('cancelled', 'Withdrawn'),
    ]

    staff = models.ForeignKey(StaffMember, on_delete=models.CASCADE, related_name='leave_requests')
    leave_type = models.CharField(max_length=20, choices=LEAVE_TYPES)
    start_date = models.DateField()
    end_date = models.DateField()
    reason = models.TextField()
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='approved_leaves')
    approved_at = models.DateTimeField(null=True, blank=True)
    remarks = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.staff.staff_id} - {self.get_leave_type_display()} ({self.start_date} to {self.end_date})"

    @property
    def days_count(self):
        delta = self.end_date - self.start_date
        return delta.days + 1


class StaffCoverage(models.Model):
    ROLE_CARETAKER = 'caretaker'
    ROLE_DOCTOR = 'doctor'
    ROLE_TEACHER = 'teacher'
    ROLE_CHOICES = [
        (ROLE_CARETAKER, 'Caretaker'),
        (ROLE_DOCTOR, 'Doctor'),
        (ROLE_TEACHER, 'Teacher'),
    ]

    STATUS_OPEN = 'open'
    STATUS_ASSIGNED = 'assigned'
    STATUS_CANCELLED = 'cancelled'
    STATUS_CHOICES = [
        (STATUS_OPEN, 'Needs coverage'),
        (STATUS_ASSIGNED, 'Covered'),
        (STATUS_CANCELLED, 'Cancelled'),
    ]

    leave_request = models.ForeignKey(
        LeaveRequest,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='coverage_records',
    )
    staff_attendance = models.ForeignKey(
        StaffAttendance,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='coverage_records',
    )
    absent_staff = models.ForeignKey(
        StaffMember,
        on_delete=models.CASCADE,
        related_name='coverage_absences',
    )
    cover_staff = models.ForeignKey(
        StaffMember,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='temporary_coverages',
    )
    child = models.ForeignKey(
        'children.Child',
        on_delete=models.CASCADE,
        related_name='staff_coverages',
    )
    role = models.CharField(max_length=20, choices=ROLE_CHOICES)
    start_date = models.DateField()
    end_date = models.DateField()
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default=STATUS_OPEN,
    )
    override_reason = models.TextField(blank=True)
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='assigned_staff_coverages',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['start_date', 'child__full_name', 'role']
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(leave_request__isnull=False, staff_attendance__isnull=True)
                    | models.Q(leave_request__isnull=True, staff_attendance__isnull=False)
                ),
                name='staffcoverage_exactly_one_source',
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(status='assigned', cover_staff__isnull=False)
                    | models.Q(status='open', cover_staff__isnull=True)
                    | models.Q(status='cancelled')
                ),
                name='staffcoverage_status_matches_cover',
            ),
            models.UniqueConstraint(
                fields=('leave_request', 'child', 'role'),
                condition=models.Q(leave_request__isnull=False),
                name='unique_leave_child_role_coverage',
            ),
            models.UniqueConstraint(
                fields=('staff_attendance', 'child', 'role'),
                condition=models.Q(staff_attendance__isnull=False),
                name='unique_attendance_child_role_coverage',
            ),
        ]

    def __str__(self):
        return f'{self.get_role_display()} coverage for {self.child}'


class SalaryRecord(models.Model):
    PAYMENT_STATUS = [
        ('paid', 'Paid'),
        ('pending', 'Pending'),
        ('partial', 'Partially Paid'),
    ]
    PAYMENT_METHOD_CHOICES = [
        ('bank_transfer', 'Bank transfer'),
        ('mobile_wallet', 'Mobile wallet'),
        ('cash', 'Cash'),
        ('cheque', 'Cheque'),
        ('other', 'Other'),
    ]

    staff = models.ForeignKey(StaffMember, on_delete=models.CASCADE, related_name='salaries')
    month = models.IntegerField()
    year = models.IntegerField()
    base_salary = models.DecimalField(max_digits=10, decimal_places=2)
    attendance_bonus = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    overtime_pay = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    deductions = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    advances = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    net_salary = models.DecimalField(max_digits=10, decimal_places=2, editable=False)
    payment_status = models.CharField(max_length=20, choices=PAYMENT_STATUS, default='pending')
    amount_paid = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    payment_date = models.DateField(null=True, blank=True)
    payment_method = models.CharField(max_length=24, choices=PAYMENT_METHOD_CHOICES, blank=True)
    payment_reference = models.CharField(max_length=120, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ['staff', 'month', 'year']
        ordering = ['-year', '-month']

    def __str__(self):
        return f"{self.staff.staff_id} - {self.month}/{self.year}"

    def save(self, *args, **kwargs):
        # Convert to Decimal if they are strings
        base = Decimal(str(self.base_salary)) if self.base_salary else Decimal('0')
        bonus = Decimal(str(self.attendance_bonus)) if self.attendance_bonus else Decimal('0')
        overtime = Decimal(str(self.overtime_pay)) if self.overtime_pay else Decimal('0')
        deductions = Decimal(str(self.deductions)) if self.deductions else Decimal('0')
        advances = Decimal(str(self.advances)) if self.advances else Decimal('0')

        self.net_salary = base + bonus + overtime - deductions - advances
        if self.pk is None and self.amount_paid is None:
            self.amount_paid = Decimal('0.00')
        if self.amount_paid is not None:
            paid = Decimal(str(self.amount_paid))
            if paid <= 0:
                self.payment_status = 'pending'
            elif paid >= self.net_salary:
                self.payment_status = 'paid'
            else:
                self.payment_status = 'partial'
        super().save(*args, **kwargs)

    @property
    def remaining_balance(self):
        if self.amount_paid is None:
            return None
        return max(Decimal('0.00'), self.net_salary - self.amount_paid)


class DailyCareLog(models.Model):
    HYGIENE_CHOICES = [
        ('completed', 'Completed'),
        ('assistance_needed', 'Assistance Needed'),
        ('not_completed', 'Not Completed'),
    ]
    REST_CHOICES = [
        ('rested_well', 'Rested Well'),
        ('restless', 'Restless'),
        ('no_rest', 'Did Not Rest'),
    ]
    MOOD_CHOICES = [
        ('happy', 'Happy'),
        ('calm', 'Calm'),
        ('upset', 'Upset'),
        ('unwell', 'Unwell'),
        ('other', 'Other'),
    ]

    child = models.ForeignKey(
        'children.Child',
        on_delete=models.CASCADE,
        related_name='daily_care_logs',
    )
    caretaker = models.ForeignKey(
        StaffMember,
        on_delete=models.SET_NULL,
        null=True,
        related_name='daily_care_logs',
    )
    date = models.DateField(default=timezone.localdate)
    shift = models.CharField(max_length=20, choices=StaffMember.SHIFT_CHOICES, default='morning')
    hygiene_status = models.CharField(max_length=24, choices=HYGIENE_CHOICES)
    rest_status = models.CharField(max_length=20, choices=REST_CHOICES)
    mood = models.CharField(max_length=12, choices=MOOD_CHOICES)
    notes = models.TextField(blank=True)
    handover_notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-date', 'shift', 'child__full_name']
        constraints = [
            models.UniqueConstraint(
                fields=['child', 'date', 'shift'],
                name='unique_child_care_log_per_shift',
            ),
        ]

    def __str__(self):
        return f'{self.child.full_name} - {self.date} - {self.get_shift_display()} care'


class CareIncident(models.Model):
    CATEGORY_CHOICES = [
        ('injury', 'Injury'),
        ('illness', 'Illness'),
        ('behavior', 'Behavior Concern'),
        ('safety', 'Safety Concern'),
        ('other', 'Other'),
    ]
    SEVERITY_CHOICES = [
        ('low', 'Low'),
        ('moderate', 'Moderate'),
        ('high', 'High'),
        ('urgent', 'Urgent'),
    ]
    STATUS_CHOICES = [
        ('open', 'Needs Review'),
        ('reviewed', 'Reviewed'),
        ('resolved', 'Resolved'),
        ('withdrawn', 'Withdrawn'),
    ]

    child = models.ForeignKey(
        'children.Child',
        on_delete=models.CASCADE,
        related_name='care_incidents',
    )
    reported_by = models.ForeignKey(
        StaffMember,
        on_delete=models.SET_NULL,
        null=True,
        related_name='reported_care_incidents',
    )
    assigned_doctor = models.ForeignKey(
        StaffMember,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='assigned_care_incidents',
        limit_choices_to={'position__icontains': 'doctor'},
    )
    reviewed_by = models.ForeignKey(
        StaffMember,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='reviewed_care_incidents',
    )
    category = models.CharField(max_length=20, choices=CATEGORY_CHOICES)
    severity = models.CharField(max_length=12, choices=SEVERITY_CHOICES, default='low')
    description = models.TextField()
    immediate_action = models.TextField(blank=True)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default='open')
    review_notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.child.full_name} - {self.get_category_display()} ({self.get_status_display()})'
