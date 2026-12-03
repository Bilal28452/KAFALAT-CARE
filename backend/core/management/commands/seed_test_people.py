from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from accounts.cnic import normalize_cnic
from accounts.models import AccountProfile
from children.models import Child, EducationRecord, HealthRecord
from staff_management.models import StaffMember


CHILD_NAMES = [
    ('Muhammad Ayan Siddiqui', 'male'),
    ('Ayesha Noor Ahmed', 'female'),
    ('Ibrahim Hassan Malik', 'male'),
    ('Fatima Zahra Khan', 'female'),
    ('Yusuf Ali Qureshi', 'male'),
    ('Maryam Huda Sheikh', 'female'),
    ('Omar Farooq Abbasi', 'male'),
    ('Zainab Iqra Shah', 'female'),
    ('Hamza Bilal Chaudhry', 'male'),
    ('Hafsa Amna Javed', 'female'),
    ('Usman Tariq Butt', 'male'),
    ('Khadija Sana Raza', 'female'),
    ('Ismail Rehan Mirza', 'male'),
    ('Noor Fatima Siddiqui', 'female'),
    ('Abdullah Saad Malik', 'male'),
    ('Mariam Areeba Khan', 'female'),
    ('Zayd Musa Qureshi', 'male'),
    ('Safa Hira Sheikh', 'female'),
    ('Bilal Ahmed Abbasi', 'male'),
    ('Amina Yusra Shah', 'female'),
    ('Talha Imran Chaudhry', 'male'),
    ('Ruqayyah Mahnoor Javed', 'female'),
    ('Yahya Salman Butt', 'male'),
    ('Sumayya Noor Raza', 'female'),
    ('Mustafa Haris Mirza', 'male'),
    ('Khadija Maryam Siddiqui', 'female'),
    ('Sulaiman Zain Malik', 'male'),
    ('Hania Ayesha Khan', 'female'),
    ('Adnan Kareem Qureshi', 'male'),
    ('Asma Iman Sheikh', 'female'),
    ('Rayan Dawood Abbasi', 'male'),
    ('Nadia Hiba Shah', 'female'),
    ('Hassan Rafi Chaudhry', 'male'),
    ('Aqsa Meher Javed', 'female'),
    ('Yunus Hamid Butt', 'male'),
    ('Sadia Noor Raza', 'female'),
]

NEED_PROFILES = [
    (['education'], 'Needs school books, stationery, and support with regular school attendance.', 'routine'),
    (['nutrition'], 'Needs reliable access to balanced meals and basic nutrition support.', 'high'),
    (['clothing', 'daily_living'], 'Needs seasonal clothing, shoes, and everyday personal-care essentials.', 'standard'),
    (['health_support'], 'Needs help arranging routine clinic visits and basic health supplies.', 'high'),
    (['education', 'daily_living'], 'Needs school supplies and help with transport to attend classes consistently.', 'standard'),
    (['nutrition', 'clothing'], 'Needs food support and suitable clothing for the school term.', 'urgent'),
    (['education', 'nutrition'], 'Needs learning materials and regular meals to support school participation.', 'high'),
    (['other'], 'Needs general support for age-appropriate learning and daily activities.', 'routine'),
    (['health_support', 'nutrition'], 'Needs routine wellbeing support and access to nutritious meals.', 'urgent'),
    (['clothing'], 'Needs a school uniform, weather-appropriate clothing, and sturdy shoes.', 'standard'),
    (['education', 'health_support'], 'Needs school materials and assistance keeping routine appointments.', 'high'),
    (['daily_living'], 'Needs help with everyday essentials and reliable access to basic supplies.', 'standard'),
]

TEACHERS = [
    ('Amina Farooq', 'B.Ed, Primary Education'),
    ('Usman Khalid', 'M.Ed, Mathematics'),
    ('Sana Iqbal', 'B.Ed, Urdu and Social Studies'),
    ('Bilal Mahmood', 'B.Sc, General Science'),
    ('Hira Jamil', 'B.Ed, English'),
    ('Imran Yousaf', 'M.Ed, Educational Leadership'),
    ('Nadia Akram', 'B.Ed, Early Childhood Education'),
    ('Faisal Rauf', 'B.Sc, Mathematics'),
    ('Rabia Masood', 'B.Ed, Primary Education'),
    ('Kashif Nadeem', 'M.A, Urdu Literature'),
]

CARETAKERS = [
    ('Shabana Bibi', 'Certificate, Child Care'),
    ('Rashid Mehmood', 'Diploma, Community Care'),
    ('Nusrat Parveen', 'Certificate, First Aid and Child Care'),
    ('Javed Iqbal', 'Diploma, Social Care'),
    ('Farzana Younis', 'Certificate, Early Childhood Care'),
    ('Akbar Hussain', 'Certificate, Child Safeguarding'),
    ('Saima Riaz', 'Diploma, Community Health Support'),
    ('Naveed Anwar', 'Certificate, Child Care'),
    ('Bushra Latif', 'Certificate, First Aid'),
    ('Sajid Ali', 'Diploma, Residential Care'),
]

DOCTORS = [
    ('Ayesha Rahman', 'MBBS, General Practice'),
    ('Owais Siddiqui', 'MBBS, Pediatrics'),
    ('Madiha Noor', 'MBBS, Community Medicine'),
    ('Zubair Ahmed', 'MBBS, General Practice'),
    ('Saira Khalid', 'MBBS, Pediatrics'),
    ('Hamid Raza', 'MBBS, Family Medicine'),
    ('Naila Javed', 'MBBS, Community Medicine'),
    ('Khalid Bashir', 'MBBS, General Practice'),
    ('Amna Asif', 'MBBS, Pediatrics'),
    ('Tariq Hussain', 'MBBS, Family Medicine'),
]


class Command(BaseCommand):
    help = (
        'Create repeatable synthetic child and staff records for local testing. '
        'Does not delete or modify non-demo records.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--password',
            help='Optional password for newly created demo staff accounts. '
                 'Without it, accounts are created with unusable passwords.',
        )

    @transaction.atomic
    def handle(self, *args, **options):
        password = options.get('password')
        teachers = self._create_staff(TEACHERS, 'teacher', 'Teacher', 'Education', password)
        caretakers = self._create_staff(CARETAKERS, 'caretaker', 'Caretaker', 'Child Care', password)
        doctors = self._create_staff(DOCTORS, 'doctor', 'Doctor', 'Health', password)

        today = timezone.localdate()
        grades = [value for value, _label in EducationRecord.GRADE_LEVEL_CHOICES]
        health_statuses = [value for value, _label in Child.HEALTH_CHOICES]
        vaccinations = [value for value, _label in HealthRecord.VACCINATION_CHOICES]

        created_children = 0
        existing_children = 0
        for index, (full_name, gender) in enumerate(CHILD_NAMES, start=1):
            child_code = f'DEMO-CH-{index:03d}'
            need_categories, needs_summary, priority = NEED_PROFILES[(index - 1) % len(NEED_PROFILES)]
            birth_year = 2010 + ((index - 1) % 13)
            date_of_birth = date(birth_year, ((index + 1) % 12) + 1, min(1 + (index * 2), 28))
            admission_date = today - timedelta(days=100 + index * 17)
            monthly_need = Decimal(str(2500 + ((index * 725) % 7500))).quantize(Decimal('0.01'))
            defaults = {
                'full_name': full_name,
                'date_of_birth': date_of_birth,
                'gender': gender,
                'health_status': health_statuses[(index - 1) % len(health_statuses)],
                'education_level': f'class_{((index - 1) % 10) + 1}',
                'priority_level': priority,
                'support_needs': need_categories,
                'needs_summary': needs_summary,
                'monthly_support_need': monthly_need,
                'sponsor_status': 'available',
                'emergency_contact': '',
                'admission_date': admission_date,
            }
            child, created = Child.objects.get_or_create(child_id=child_code, defaults=defaults)
            created_children += int(created)
            existing_children += int(not created)

            teacher = teachers[(index - 1) % len(teachers)]
            caretaker = caretakers[(index - 1) % len(caretakers)]
            doctor = doctors[(index - 1) % len(doctors)]
            if created:
                child.caretakers.add(caretaker)
            child.doctors.add(doctor)
            if not child.primary_doctor_id:
                child.primary_doctor = doctor
                child.save(update_fields=['primary_doctor'])

            grade = grades[(index - 1) % len(grades)]
            grade_number = int(grade.removeprefix('class_'))
            EducationRecord.objects.get_or_create(
                child=child,
                defaults={
                    'grade_level': grade,
                    'roll_number': f'DEMO-R{index:03d}',
                    'class_teacher': teacher,
                    'admission_date_to_school': admission_date,
                    'academic_year': '2026-2027',
                    'attendance_percent': Decimal(str(78 + ((index * 7) % 22))).quantize(Decimal('0.01')),
                },
            )

            checkup_date = today - timedelta(days=5 + ((index * 11) % 75))
            HealthRecord.objects.get_or_create(
                child=child,
                last_checkup=checkup_date,
                defaults={
                    'record_type': 'checkup',
                    'next_checkup': checkup_date + timedelta(days=90),
                    'blood_type': ['A+', 'B+', 'O+', 'AB+', 'A-', 'O-'][index % 6],
                    'weight': f'{18 + (index % 15)} kg',
                    'height': f'{108 + (index % 38)} cm',
                    'vaccinations': vaccinations[(index - 1) % len(vaccinations)],
                    'current_medications': '',
                    'allergies': '',
                    'medical_history': 'Synthetic demo record; no diagnosis recorded.',
                    'doctor_name': doctor.user.get_full_name(),
                    'status': child.health_status,
                    'visit_number': 1,
                    'priority_level': 'routine',
                    'follow_up_status': 'pending',
                    'symptoms': '',
                    'diagnosis': '',
                    'treatment_plan': '',
                    'notes_for_guardian': 'Synthetic data for local testing only.',
                },
            )

        self.stdout.write(self.style.SUCCESS(
            f'Test people seeded: {created_children} children created, '
            f'{existing_children} demo children already present, '
            f'{len(TEACHERS)} teachers, {len(CARETAKERS)} caretakers, and {len(DOCTORS)} doctors.'
        ))
        self.stdout.write('Demo child IDs: DEMO-CH-001 through DEMO-CH-036 (all available for matching).')
        self.stdout.write('Demo staff usernames use demo_teacher_XX, demo_caretaker_XX, and demo_doctor_XX.')
        if not password:
            self.stdout.write('Demo staff accounts have unusable passwords; pass --password only if you need staff logins.')

    def _create_staff(self, people, role_key, position, department, password):
        User = get_user_model()
        staff_members = []
        today = timezone.localdate()
        role_cnic_prefix = {'teacher': 1_000_000, 'caretaker': 2_000_000, 'doctor': 3_000_000}[role_key]
        for index, (full_name, qualification) in enumerate(people, start=1):
            first_name, last_name = full_name.split(' ', 1)
            username = f'demo_{role_key}_{index:02d}'
            email = f'{username}@example.invalid'
            user, created = User.objects.get_or_create(
                username=username,
                defaults={
                    'first_name': first_name,
                    'last_name': last_name,
                    'email': email,
                    'is_active': True,
                    'is_staff': False,
                },
            )
            if not created and user.email != email:
                raise CommandError(f'Username {username} already exists and is not a demo account; refusing to modify it.')
            if created:
                if password:
                    user.set_password(password)
                else:
                    user.set_unusable_password()
                user.save()
            elif password:
                user.set_password(password)
                user.save(update_fields=['password'])

            profile, _ = AccountProfile.objects.get_or_create(
                user=user,
                defaults={
                    'role': AccountProfile.ROLE_STAFF,
                    'cnic': f'99999-{role_cnic_prefix + index:07d}-{index % 10}',
                },
            )
            if profile.role != AccountProfile.ROLE_STAFF:
                raise CommandError(f'Demo username {username} already has a non-staff account role.')
            demo_cnic = f'99999-{role_cnic_prefix + index:07d}-{index % 10}'
            try:
                normalized_cnic = normalize_cnic(profile.cnic, required=True)
            except ValidationError:
                normalized_cnic = demo_cnic
            if profile.cnic != normalized_cnic:
                profile.cnic = normalized_cnic
                profile.save(update_fields=['cnic', 'updated_at'])

            staff_id = f'DEMO-ST-{role_key[:3].upper()}-{index:03d}'
            salary_base = {'teacher': 65000, 'caretaker': 48000, 'doctor': 115000}[role_key]
            staff_member, _ = StaffMember.objects.get_or_create(
                staff_id=staff_id,
                defaults={
                    'user': user,
                    'position': position,
                    'department': department,
                    'shift': StaffMember.SHIFT_CHOICES[(index - 1) % len(StaffMember.SHIFT_CHOICES)][0],
                    'salary': Decimal(salary_base + index * 1250),
                    'joining_date': today - timedelta(days=250 + index * 41),
                    'experience': f'{2 + (index % 9)} years',
                    'qualification': qualification,
                    'employment_status': 'active',
                },
            )
            staff_members.append(staff_member)
        return staff_members
