from calendar import monthrange
from datetime import datetime, timedelta
from decimal import Decimal

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from children.models import Attendance, Child, EducationRecord, EducationResult


DEMO_CHILD_PREFIX = 'DEMO-CH-'
DEMO_MARKER = 'DEMO-PROGRESS:'
HISTORY_DAYS = 180
SCORE_MONTHS = 6


class Command(BaseCommand):
    help = (
        'Create synthetic attendance and dated score history for DEMO-CH- children '
        'on a local demo database.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--confirm-demo-data',
            action='store_true',
            help='Confirm this is a local development/demo database.',
        )

    @transaction.atomic
    def handle(self, *args, **options):
        if not options['confirm_demo_data']:
            raise CommandError(
                'Refusing to seed progress records without explicit confirmation. '
                'Use --confirm-demo-data only on a local demo database.'
            )
        self._check_local_demo_settings()

        children = list(
            Child.objects.filter(child_id__startswith=DEMO_CHILD_PREFIX)
            .order_by('child_id')
        )
        if not children:
            self.stdout.write('No DEMO-CH- children found; no records were created.')
            return

        today = timezone.localdate()
        attendance_count = self._seed_attendance(children, today)
        score_count = self._seed_scores(children, today)
        self.stdout.write(
            self.style.SUCCESS(
                f'Created {attendance_count} attendance record(s) and '
                f'{score_count} dated score record(s) for DEMO-CH- children.'
            )
        )

    @staticmethod
    def _check_local_demo_settings():
        if not settings.DEBUG:
            raise CommandError('Progress demo seeding is disabled when DEBUG is False.')
        if settings.DATABASES['default']['ENGINE'] != 'django.db.backends.sqlite3':
            raise CommandError('Progress demo seeding is restricted to local SQLite.')
        if (getattr(settings, 'SAFEPAY_ENV', '') or '').lower() == 'production':
            raise CommandError(
                'Progress demo seeding is disabled when SafePay is in production mode.'
            )

    @staticmethod
    def _seed_attendance(children, today):
        start_date = today - timedelta(days=HISTORY_DAYS - 1)
        child_ids = [child.pk for child in children]
        existing_keys = set(
            Attendance.objects.filter(
                child_id__in=child_ids,
                date__range=(start_date, today),
            ).values_list('child_id', 'date')
        )
        records = []
        for index, child in enumerate(children, start=1):
            current_date = start_date
            while current_date <= today:
                if current_date.weekday() < 5:
                    key = (child.pk, current_date)
                    if key not in existing_keys:
                        cycle = (index * 7 + current_date.toordinal()) % 20
                        status = (
                            'leave' if cycle == 0
                            else 'absent' if cycle in {1, 2}
                            else 'late' if cycle == 3
                            else 'present'
                        )
                        records.append(Attendance(
                            child=child,
                            date=current_date,
                            status=status,
                            remarks=f'{DEMO_MARKER}synthetic attendance for UI testing',
                            marked_by='Demo data',
                        ))
                        existing_keys.add(key)
                current_date += timedelta(days=1)
        Attendance.objects.bulk_create(records, ignore_conflicts=True, batch_size=1000)
        return len(records)

    @staticmethod
    def _score_sample_dates(today):
        current_month = today.year * 12 + today.month - 1
        samples = []
        for offset in range(SCORE_MONTHS - 1, -1, -1):
            year, month_zero_based = divmod(current_month - offset, 12)
            month = month_zero_based + 1
            day = min(15, today.day) if offset == 0 else min(15, monthrange(year, month)[1])
            samples.append((
                f'{year:04d}-{month:02d}',
                datetime(year, month, day, 12, 0),
            ))
        return samples

    @classmethod
    def _seed_scores(cls, children, today):
        sample_dates = cls._score_sample_dates(today)
        child_ids = [child.pk for child in children]
        existing_keys = set(
            EducationResult.objects.filter(
                child_id__in=child_ids,
                remarks__startswith=DEMO_MARKER,
            ).values_list('child_id', 'remarks')
        )
        education_records = {
            record.child_id: record
            for record in EducationRecord.objects.filter(child_id__in=child_ids)
            .select_related('class_teacher')
        }
        results = []
        recorded_at_by_key = {}
        for index, child in enumerate(children, start=1):
            education_record = education_records.get(child.pk)
            teacher = education_record.class_teacher if education_record else None
            for month_index, (month_key, sample_datetime) in enumerate(sample_dates):
                marker = f'{DEMO_MARKER}{month_key}'
                key = (child.pk, marker)
                if key in existing_keys:
                    continue
                score = Decimal(
                    52 + ((index * 11 + month_index * ((index % 5) - 2) + 37) % 46)
                ).quantize(Decimal('0.01'))
                result = EducationResult(
                    child=child,
                    teacher=teacher,
                    term='term_1',
                    score=score,
                    remarks=marker,
                )
                results.append(result)
                recorded_at_by_key[key] = timezone.make_aware(
                    sample_datetime,
                    timezone.get_current_timezone(),
                )
                existing_keys.add(key)

        EducationResult.objects.bulk_create(results, batch_size=1000)
        for result in results:
            result.created_at = recorded_at_by_key[
                (result.child_id, result.remarks)
            ]
        if results:
            EducationResult.objects.bulk_update(results, ['created_at'], batch_size=1000)
        return len(results)
