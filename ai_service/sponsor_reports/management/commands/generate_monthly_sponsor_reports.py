from datetime import date, datetime

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from sponsorships.models import Sponsorship

from ai_service.sponsor_reports.models import MonthlyReport
from ai_service.sponsor_reports.services.monthly_reports import (
    collect_monthly_data,
    generate_monthly_summary_with_source,
)


class Command(BaseCommand):
    help = 'Generate AI Monthly Sponsor Reports as drafts for a calendar month.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--month',
            required=True,
            help='Report month in YYYY-MM format.',
        )
        parser.add_argument(
            '--demo',
            action='store_true',
            help='Generate only for DEMO-CH- children and label reports as Demo data.',
        )

    def handle(self, *args, **options):
        try:
            parsed_month = datetime.strptime(options['month'], '%Y-%m').date()
        except ValueError as error:
            raise CommandError('--month must use YYYY-MM format, for example 2026-03.') from error
        month = date(parsed_month.year, parsed_month.month, 1)
        is_demo = options['demo']

        sponsorships = Sponsorship.objects.filter(
            status='active',
            sponsor__isnull=False,
            child__isnull=False,
        ).select_related('sponsor', 'child').order_by('sponsor_id', 'child_id')
        if is_demo:
            sponsorships = sponsorships.filter(child__child_id__startswith='DEMO-CH-')
        else:
            sponsorships = sponsorships.exclude(child__child_id__startswith='DEMO-CH-')

        created = refreshed = approved_skipped = 0
        for sponsorship in sponsorships.iterator():
            safe_data = collect_monthly_data(sponsorship.child, month)
            summary, summary_source = generate_monthly_summary_with_source(safe_data)
            with transaction.atomic():
                report, was_created = MonthlyReport.objects.get_or_create(
                    child=sponsorship.child,
                    sponsor=sponsorship.sponsor,
                    month=month,
                    defaults={
                        'summary_text': summary,
                        'summary_source': summary_source,
                        'status': MonthlyReport.STATUS_DRAFT,
                        'is_demo': is_demo,
                    },
                )
                if was_created:
                    created += 1
                elif report.status == MonthlyReport.STATUS_APPROVED:
                    approved_skipped += 1
                else:
                    report.summary_text = summary
                    report.summary_source = summary_source
                    report.is_demo = is_demo
                    report.save(update_fields=('summary_text', 'summary_source', 'is_demo', 'updated_at'))
                    refreshed += 1

        mode = 'demo' if is_demo else 'non-demo'
        self.stdout.write(self.style.SUCCESS(
            f'AI Monthly Sponsor Reports for {month:%B %Y} ({mode}): '
            f'{created} created, {refreshed} draft(s) refreshed, '
            f'{approved_skipped} approved report(s) left unchanged.'
        ))
