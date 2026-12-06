import random
from calendar import monthrange
from datetime import date
from decimal import Decimal

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from donations.models import Donation


DONATION_COUNT = 100
DEMO_PAYMENT_METHOD = 'Demo data only; no payment'
DONOR_NAMES = [
    'Muhammad Ayan Siddiqui',
    'Ayesha Noor Ahmed',
    'Ibrahim Hassan Malik',
    'Fatima Zahra Khan',
    'Yusuf Ali Qureshi',
    'Maryam Huda Sheikh',
    'Omar Farooq Abbasi',
    'Zainab Iqra Shah',
    'Hamza Bilal Chaudhry',
    'Hafsa Amna Javed',
    'Usman Tariq Butt',
    'Khadija Sana Raza',
    'Ismail Rehan Mirza',
    'Noor Fatima Siddiqui',
    'Abdullah Saad Malik',
    'Mariam Areeba Khan',
    'Zayd Musa Qureshi',
    'Safa Hira Sheikh',
    'Bilal Ahmed Abbasi',
    'Amina Yusra Shah',
    'Talha Imran Chaudhry',
    'Ruqayyah Mahnoor Javed',
    'Yahya Salman Butt',
    'Sumayya Noor Raza',
    'Mustafa Haris Mirza',
    'Hania Ayesha Khan',
    'Adnan Kareem Qureshi',
    'Asma Iman Sheikh',
    'Rayan Dawood Abbasi',
    'Nadia Hiba Shah',
    'Hassan Rafi Chaudhry',
    'Aqsa Meher Javed',
    'Yunus Hamid Butt',
    'Sadia Noor Raza',
]
ALLOCATIONS = [
    'DEMO - Education Fund',
    'DEMO - Health Support',
    'DEMO - General Fund',
    'DEMO - Child Welfare',
]


def _month_from_offset(start_month, offset):
    month_index = start_month.year * 12 + start_month.month - 1 + offset
    year, month_index = divmod(month_index, 12)
    return date(year, month_index + 1, 1)


class Command(BaseCommand):
    help = (
        'Create 100 clearly labeled synthetic completed donations for local demos. '
        'This does not represent real payments.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--confirm-demo-data',
            action='store_true',
            help='Confirm that these synthetic records are for a local development/demo database.',
        )

    @transaction.atomic
    def handle(self, *args, **options):
        if not options['confirm_demo_data']:
            raise CommandError(
                'Refusing to seed donations without explicit confirmation. '
                'Use --confirm-demo-data only on a local demo database.'
            )
        self._check_local_demo_settings()

        today = timezone.localdate()
        first_month = _month_from_offset(today.replace(day=1), -23)
        rng = random.Random(20261204)
        high_value_indices = set(rng.sample(range(DONATION_COUNT), 15))
        created_count = 0
        existing_count = 0

        for index in range(DONATION_COUNT):
            transaction_id = f'DEMO-DON-{index + 1:04d}'
            matches = Donation.objects.filter(transaction_id=transaction_id)
            if matches.count() > 1:
                raise CommandError(
                    f'Multiple donations use {transaction_id}; refusing to modify any records.'
                )
            if matches.exists():
                if not self._is_seeded_demo(matches.first()):
                    raise CommandError(
                        f'{transaction_id} is already used by a non-demo donation; '
                        'no records were changed.'
                    )
                existing_count += 1
                continue

            month_offset = index * 24 // DONATION_COUNT
            month_start = _month_from_offset(first_month, month_offset)
            last_day = monthrange(month_start.year, month_start.month)[1]
            if month_start.year == today.year and month_start.month == today.month:
                last_day = min(last_day, today.day)
            donated_at = month_start.replace(
                day=rng.randint(1, last_day),
            )
            if index in high_value_indices:
                amount = Decimal(rng.randint(200_000, 300_000))
            else:
                amount = Decimal(rng.randint(30_000, 100_000))

            Donation.objects.create(
                donor_name=f'DEMO - {rng.choice(DONOR_NAMES)}',
                donor_type='individual',
                amount=amount,
                donation_type=rng.choice(['one_time', 'monthly', 'quarterly', 'zakat']),
                payment_method=DEMO_PAYMENT_METHOD,
                transaction_id=transaction_id,
                donated_at=donated_at,
                allocated_to=rng.choice(ALLOCATIONS),
                receipt_number=f'DEMO-RCPT-{index + 1:04d}',
                status='completed',
            )
            created_count += 1

        self.stdout.write(self.style.SUCCESS(
            f'Demo donations ready: {DONATION_COUNT} completed synthetic records '
            f'({created_count} created, {existing_count} already present). '
            'No payments were made.'
        ))

    @staticmethod
    def _is_seeded_demo(donation):
        return (
            donation.donor_name.startswith('DEMO - ')
            and donation.transaction_id.startswith('DEMO-DON-')
            and donation.receipt_number.startswith('DEMO-RCPT-')
            and donation.payment_method == DEMO_PAYMENT_METHOD
        )

    @staticmethod
    def _check_local_demo_settings():
        database_engine = settings.DATABASES['default']['ENGINE']
        if not settings.DEBUG:
            raise CommandError('Demo donation seeding is disabled when DEBUG is False.')
        if database_engine != 'django.db.backends.sqlite3':
            raise CommandError('Demo donation seeding is restricted to a local SQLite database.')
        if getattr(settings, 'SAFEPAY_ENV', '').lower() == 'production':
            raise CommandError('Demo donation seeding is disabled when SafePay is in production mode.')
