from django.conf import settings
from django.db import models


class MonthlyReport(models.Model):
    STATUS_DRAFT = 'draft'
    STATUS_APPROVED = 'approved'
    STATUS_CHOICES = [
        (STATUS_DRAFT, 'Draft'),
        (STATUS_APPROVED, 'Approved'),
    ]
    SOURCE_GEMINI = 'gemini'
    SOURCE_FALLBACK = 'fallback'
    SOURCE_CHOICES = [
        (SOURCE_GEMINI, 'Gemini narrative'),
        (SOURCE_FALLBACK, 'Standard summary'),
    ]

    child = models.ForeignKey(
        'children.Child',
        on_delete=models.CASCADE,
        related_name='monthly_sponsor_reports',
    )
    sponsor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='monthly_sponsor_reports',
    )
    # Stored as the first calendar day of the report month.
    month = models.DateField()
    summary_text = models.TextField()
    summary_source = models.CharField(
        max_length=12,
        choices=SOURCE_CHOICES,
        default=SOURCE_FALLBACK,
    )
    status = models.CharField(
        max_length=12,
        choices=STATUS_CHOICES,
        default=STATUS_DRAFT,
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='approved_monthly_sponsor_reports',
    )
    is_demo = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-month', 'child__child_id']
        constraints = [
            models.UniqueConstraint(
                fields=('child', 'sponsor', 'month'),
                name='unique_monthly_report_child_sponsor_month',
            ),
        ]
        verbose_name = 'Monthly Sponsor Report'
        verbose_name_plural = 'AI Monthly Sponsor Reports'

    def __str__(self):
        return f'{self.month:%B %Y} sponsor report ({self.get_status_display()})'
