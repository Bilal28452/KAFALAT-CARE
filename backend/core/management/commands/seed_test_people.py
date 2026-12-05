import random
from calendar import monthrange
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from accounts.cnic import normalize_cnic
from accounts.models import AccountProfile
from children.models import (
    Attendance,
    Child,
    ChildRiskReview,
    Course,
    EducationRecord,
    EducationResult,
    HealthRecord,
)
from donations.models import Donation
from meals.models import ChildAllergy, MealRecord, MealSchedule
from payments.models import Payment
from sponsorships.models import (
    ChildNeedsContribution,
    Notification,
    Sponsorship,
    SponsorshipConversation,
    SponsorshipMessage,
)
from staff_management.models import (
    CareIncident,
    DailyCareLog,
    LeaveRequest,
    SalaryRecord,
    StaffAttendance,
    StaffCoverage,
    StaffMember,
)
from support.constants import CATEGORY_CHOICES_BY_ROLE
from support.models import SupportMessage, SupportTicket


DEMO_CHILD_COUNT = 100
ATTENDANCE_HISTORY_DAYS = 730
DEMO_MARKER = 'DEMO-SEED:'

FIRST_NAMES = [
    'Muhammad', 'Ayesha', 'Ibrahim', 'Fatima', 'Yusuf',
    'Maryam', 'Omar', 'Zainab', 'Hamza', 'Hafsa',
    'Usman', 'Khadija', 'Ismail', 'Noor', 'Abdullah',
    'Mariam', 'Zayd', 'Safa', 'Bilal', 'Amina',
]
FAMILY_NAMES = [
    'Siddiqui', 'Ahmed', 'Malik', 'Khan', 'Qureshi',
    'Sheikh', 'Abbasi', 'Shah', 'Chaudhry', 'Javed',
    'Butt', 'Raza', 'Mirza', 'Hussain', 'Farooq',
    'Saeed', 'Akhtar', 'Iqbal', 'Nawaz', 'Rahman',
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

COURSES = [
    ('DEMO-COURSE-ENG', 'English'),
    ('DEMO-COURSE-URD', 'Urdu'),
    ('DEMO-COURSE-MATH', 'Mathematics'),
    ('DEMO-COURSE-SCI', 'General Science'),
    ('DEMO-COURSE-ISL', 'Islamiat'),
]

MEAL_ITEMS = {
    'breakfast': 'DEMO: egg, bread, and seasonal fruit',
    'lunch': 'DEMO: rice, lentils, and vegetables',
    'dinner': 'DEMO: chapati, chicken, and vegetables',
    'snack': 'DEMO: milk and fruit',
}


class Command(BaseCommand):
    help = (
        'Seed synthetic demo records across student, staff, meals, sponsorship, '
        'donation, payment, and support modules. Local demo database only.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--confirm-demo-data',
            action='store_true',
            help='Confirm this is a local development/demo database.',
        )
        parser.add_argument(
            '--password',
            help='Optional password for demo staff accounts. Without it, '
                 'staff accounts are created with unusable passwords.',
        )

    @transaction.atomic
    def handle(self, *args, **options):
        if not options['confirm_demo_data']:
            raise CommandError(
                'Refusing to seed project data without explicit confirmation. '
                'Use --confirm-demo-data only on a local demo database.'
            )
        self._check_local_demo_settings()

        password = options.get('password')
        teachers = self._create_staff(TEACHERS, 'teacher', 'Teacher', 'Education', password)
        caretakers = self._create_staff(CARETAKERS, 'caretaker', 'Caretaker', 'Child Care', password)
        doctors = self._create_staff(DOCTORS, 'doctor', 'Doctor', 'Health', password)
        today = timezone.localdate()
        rng = random.Random(20261205)
        students = []

        grades = [value for value, _label in EducationRecord.GRADE_LEVEL_CHOICES]
        health_statuses = [value for value, _label in Child.HEALTH_CHOICES]
        for index in range(1, DEMO_CHILD_COUNT + 1):
            full_name, gender = self._child_identity(index)
            child_code = f'DEMO-CH-{index:03d}'
            need_categories, needs_summary, priority = NEED_PROFILES[(index - 1) % len(NEED_PROFILES)]
            birth_year = 2010 + ((index - 1) % 13)
            date_of_birth = date(birth_year, ((index + 1) % 12) + 1, min(1 + (index * 2), 28))
            admission_date = today - timedelta(days=100 + index * 17)
            monthly_need = Decimal(str(2500 + ((index * 725) % 7500))).quantize(Decimal('0.01'))
            defaults = {
                'full_name': f'DEMO - {full_name}',
                'date_of_birth': date_of_birth,
                'gender': gender,
                'health_status': health_statuses[(index - 1) % len(health_statuses)],
                'education_level': grades[(index - 1) % len(grades)],
                'priority_level': priority,
                'support_needs': need_categories,
                'needs_summary': f'{DEMO_MARKER} {needs_summary}',
                'monthly_support_need': monthly_need,
                'sponsor_status': 'available',
                'has_been_sponsored': False,
                'emergency_contact': f'+92 300 000{index:04d}',
                'admission_date': admission_date,
            }
            child, _ = Child.objects.update_or_create(child_id=child_code, defaults=defaults)

            teacher = teachers[(index - 1) % len(teachers)]
            caretaker = caretakers[(index - 1) % len(caretakers)]
            doctor = doctors[(index - 1) % len(doctors)]
            child.doctors.add(doctor)
            child.caretakers.add(caretaker)
            child.primary_doctor = doctor
            child.save(update_fields=['primary_doctor'])
            education_record, _ = EducationRecord.objects.update_or_create(
                child=child,
                defaults={
                    'grade_level': child.education_level,
                    'roll_number': f'DEMO-R{index:03d}',
                    'class_teacher': teacher,
                    'admission_date_to_school': admission_date,
                    'academic_year': EducationRecord.ACADEMIC_YEAR_CHOICES[-1][0],
                    'attendance_percent': Decimal('0.00'),
                },
            )
            students.append({
                'index': index,
                'child': child,
                'teacher': teacher,
                'caretaker': caretaker,
                'doctor': doctor,
                'education_record': education_record,
            })

        courses = self._seed_courses()
        self._seed_student_attendance_and_results(students, courses, today, rng)
        self._seed_health_records(students, today)
        self._seed_student_risk_reviews(students)
        self._seed_staff_workflows(students, teachers, caretakers, doctors, today, rng)
        self._seed_meals(students, today, rng)
        sponsorships, contributions, sponsor_accounts = self._seed_sponsorships(students, today)

        call_command(
            'seed_demo_donations',
            confirm_demo_data=True,
            stdout=self.stdout,
            stderr=self.stderr,
        )
        donor_accounts = self._seed_donor_accounts()
        self._seed_demo_payments(sponsorships, contributions)
        self._seed_sponsorship_communications(sponsorships)
        self._seed_support_tickets(
            teachers,
            caretakers,
            doctors,
            donor_accounts,
            sponsor_accounts,
        )

        self.stdout.write(self.style.SUCCESS(
            'Complete demo data is ready: 100 students, education/results, '
            '730-day attendance, health, staff workflows, meals, sponsorships, '
            'donations, local-only payment records, and support tickets.'
        ))
        self.stdout.write('Demo child IDs: DEMO-CH-001 through DEMO-CH-100.')
        if not password:
            self.stdout.write(
                'Demo staff, donor, and sponsor accounts have unusable passwords; '
                'no student portal accounts were created.'
            )

    @staticmethod
    def _check_local_demo_settings():
        if not settings.DEBUG:
            raise CommandError('Demo data seeding is disabled when DEBUG is False.')
        if settings.DATABASES['default']['ENGINE'] != 'django.db.backends.sqlite3':
            raise CommandError('Demo data seeding is restricted to a local SQLite database.')
        if (getattr(settings, 'SAFEPAY_ENV', '') or '').lower() == 'production':
            raise CommandError('Demo data seeding is disabled when SafePay is in production mode.')

    @staticmethod
    def _child_identity(index):
        offset = index - 1
        first_name = FIRST_NAMES[offset % len(FIRST_NAMES)]
        family_index = (
            (offset % len(FIRST_NAMES)) * 7
            + (offset // len(FIRST_NAMES)) * 3
        ) % len(FAMILY_NAMES)
        gender = 'female' if offset % 2 else 'male'
        return f'{first_name} {FAMILY_NAMES[family_index]}', gender

    def _create_staff(self, people, role_key, position, department, password):
        User = get_user_model()
        staff_members = []
        today = timezone.localdate()
        role_cnic_prefix = {'teacher': 4_000_000, 'caretaker': 5_000_000, 'doctor': 6_000_000}[role_key]
        for index, (full_name, qualification) in enumerate(people, start=1):
            username = f'demo_full_{role_key}_{index:02d}'
            email = f'{username}@example.invalid'
            user, created = User.objects.get_or_create(
                username=username,
                defaults={
                    'first_name': 'DEMO',
                    'last_name': full_name,
                    'email': email,
                    'is_active': True,
                    'is_staff': False,
                },
            )
            if not created and user.email != email:
                raise CommandError(f'Username {username} already exists and is not a demo account; refusing to modify it.')
            if not created:
                user.first_name = 'DEMO'
                user.last_name = full_name
                user.save(update_fields=['first_name', 'last_name'])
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
                    'phone': f'+92 300 000{index:04d}',
                },
            )
            if profile.role != AccountProfile.ROLE_STAFF:
                raise CommandError(f'Demo username {username} already has a non-staff account role.')
            demo_cnic = f'99999-{role_cnic_prefix + index:07d}-{index % 10}'
            try:
                normalized_cnic = normalize_cnic(profile.cnic, required=True)
            except ValidationError:
                normalized_cnic = demo_cnic
            profile_changed = False
            if profile.cnic != normalized_cnic:
                profile.cnic = normalized_cnic
                profile_changed = True
            if not profile.phone:
                profile.phone = f'+92 300 000{index:04d}'
                profile_changed = True
            if profile_changed:
                profile.save(update_fields=['cnic', 'phone', 'updated_at'])

            staff_id = f'DEMO-FULL-ST-{role_key[:3].upper()}-{index:03d}'
            salary_base = {'teacher': 65000, 'caretaker': 48000, 'doctor': 115000}[role_key]
            staff_member = StaffMember.objects.filter(staff_id=staff_id).first()
            if staff_member and staff_member.user_id != user.pk:
                raise CommandError(f'{staff_id} belongs to another account; refusing to modify it.')
            staff_member, _ = StaffMember.objects.update_or_create(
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
                    'specialization': 'DEMO - Pediatric care' if role_key == 'doctor' else f'DEMO - {department}',
                    'medical_license': f'DEMO-LIC-{index:03d}' if role_key == 'doctor' else '',
                    'employment_status': 'active',
                },
            )
            staff_members.append(staff_member)
        return staff_members

    def _seed_courses(self):
        courses = []
        for code, title in COURSES:
            course, created = Course.objects.get_or_create(
                code=code,
                defaults={
                    'title': f'DEMO - {title}',
                    'description': f'{DEMO_MARKER} Synthetic course for demo records.',
                },
            )
            if not created and not course.title.startswith('DEMO - '):
                raise CommandError(f'{code} belongs to a non-demo course; refusing to modify it.')
            courses.append(course)
        return courses

    def _seed_student_attendance_and_results(self, students, courses, today, rng):
        start_date = today - timedelta(days=ATTENDANCE_HISTORY_DAYS - 1)
        school_days = [
            start_date + timedelta(days=offset)
            for offset in range(ATTENDANCE_HISTORY_DAYS)
            if (start_date + timedelta(days=offset)).weekday() < 5
        ]
        existing_attendance_keys = set(
            Attendance.objects.filter(
                child__in=[student['child'] for student in students],
                date__range=(start_date, today),
            ).values_list('child_id', 'date')
        )
        attendance_batch = []
        result_batch = []
        terms = ['term_1', 'term_2', 'final']
        existing_results = set(
            EducationResult.objects.filter(
                child__in=[student['child'] for student in students],
                course__in=courses,
                term__in=terms,
            ).values_list('child_id', 'course_id', 'term')
        )

        for student in students:
            child = student['child']
            attended_days = 0
            for attendance_date in school_days:
                status = rng.choices(
                    ['present', 'late', 'absent', 'leave'],
                    weights=[88, 5, 5, 2],
                    k=1,
                )[0]
                attended_days += status in {'present', 'late'}
                attendance_key = (child.pk, attendance_date)
                if attendance_key not in existing_attendance_keys:
                    attendance_batch.append(Attendance(
                        child=child,
                        date=attendance_date,
                        status=status,
                        remarks=f'{DEMO_MARKER} Synthetic attendance for UI testing.',
                        marked_by=student['teacher'].full_name,
                    ))
                    existing_attendance_keys.add(attendance_key)
                if len(attendance_batch) >= 5000:
                    Attendance.objects.bulk_create(
                        attendance_batch,
                        ignore_conflicts=True,
                        batch_size=500,
                    )
                    attendance_batch.clear()

            total_days = max(len(school_days), 1)
            student['education_record'].attendance_percent = (
                Decimal(attended_days) * Decimal('100') / Decimal(total_days)
            ).quantize(Decimal('0.01'))
            student['education_record'].save(update_fields=['attendance_percent', 'updated_at'])

            for course_index, course in enumerate(courses):
                for term_index, term in enumerate(terms):
                    key = (child.pk, course.pk, term)
                    if key in existing_results:
                        continue
                    score = Decimal(
                        45 + ((student['index'] * 17 + course_index * 11 + term_index * 7) % 56)
                    ).quantize(Decimal('0.01'))
                    result_batch.append(EducationResult(
                        child=child,
                        course=course,
                        teacher=student['teacher'],
                        term=term,
                        score=score,
                        grade=self._grade_for_score(score),
                        remarks=f'{DEMO_MARKER} Synthetic score; not an official school result.',
                    ))

        if attendance_batch:
            Attendance.objects.bulk_create(
                attendance_batch,
                ignore_conflicts=True,
                batch_size=500,
            )
        if result_batch:
            EducationResult.objects.bulk_create(result_batch, batch_size=500)

    @staticmethod
    def _grade_for_score(score):
        if score >= 90:
            return 'A+'
        if score >= 80:
            return 'A'
        if score >= 75:
            return 'B+'
        if score >= 70:
            return 'B'
        if score >= 60:
            return 'C'
        if score >= 50:
            return 'D'
        return 'F'

    def _seed_health_records(self, students, today):
        blood_types = ['A+', 'B+', 'O+', 'AB+', 'A-', 'O-']
        vaccinations = ['complete', 'partial', 'pending']
        visits = [
            (365, 'checkup'),
            (180, 'vaccination'),
            (30, 'followup'),
        ]
        for student in students:
            child = student['child']
            for visit_number, (days_ago, record_type) in enumerate(visits, start=1):
                last_checkup = today - timedelta(days=days_ago)
                defaults = {
                    'record_type': record_type,
                    'last_checkup': last_checkup,
                    'next_checkup': last_checkup + timedelta(days=180),
                    'blood_type': blood_types[(student['index'] - 1) % len(blood_types)],
                    'weight': f'{18 + (student["index"] % 20)} kg',
                    'temperature_c': Decimal('36.5') + Decimal(student['index'] % 8) / Decimal('10'),
                    'height': f'{108 + (student["index"] % 48)} cm',
                    'vaccinations': vaccinations[(student['index'] + visit_number - 2) % len(vaccinations)],
                    'current_medications': f'{DEMO_MARKER} None recorded.',
                    'allergies': f'{DEMO_MARKER} Refer to synthetic dietary profile.',
                    'medical_history': f'{DEMO_MARKER} Fictional health record for UI testing; not clinical data.',
                    'doctor_name': student['doctor'].full_name,
                    'status': child.health_status,
                    'visit_number': visit_number,
                    'priority_level': ['routine', 'moderate', 'high'][student['index'] % 3],
                    'follow_up_status': 'pending' if visit_number == 3 else 'completed',
                    'follow_up_due': today + timedelta(days=14) if visit_number == 3 else None,
                    'symptoms': f'{DEMO_MARKER} Routine synthetic visit.',
                    'diagnosis': f'{DEMO_MARKER} No real diagnosis; test data only.',
                    'treatment_plan': f'{DEMO_MARKER} No real treatment; test data only.',
                    'notes_for_guardian': f'{DEMO_MARKER} Fictional record for demo screens.',
                }
                record = HealthRecord.objects.filter(
                    child=child,
                    medical_history__startswith=DEMO_MARKER,
                    visit_number=visit_number,
                ).first()
                if record:
                    for field, value in defaults.items():
                        setattr(record, field, value)
                    record.save()
                else:
                    HealthRecord.objects.create(child=child, **defaults)

            allergy_defaults = {
                'allergies': f'{DEMO_MARKER} No known allergies in this fictional profile.',
                'dietary_restrictions': f'{DEMO_MARKER} No restrictions recorded.',
                'notes': f'{DEMO_MARKER} Synthetic dietary information for testing.',
            }
            allergy = ChildAllergy.objects.filter(child=child).first()
            if not allergy:
                ChildAllergy.objects.create(child=child, **allergy_defaults)
            elif allergy.notes.startswith(DEMO_MARKER):
                for field, value in allergy_defaults.items():
                    setattr(allergy, field, value)
                allergy.save()

    def _seed_student_risk_reviews(self, students):
        for student in students:
            score = (student['index'] * 17) % 101
            level = 'low' if score < 34 else 'moderate' if score < 67 else 'high'
            ChildRiskReview.objects.get_or_create(
                child=student['child'],
                reviewer_notes=f'{DEMO_MARKER} Synthetic risk-review example.',
                defaults={
                    'score': score,
                    'suggested_level': level,
                    'final_level': level,
                    'reviewer_notes': f'{DEMO_MARKER} Synthetic risk-review example.',
                    'evidence_snapshot': {'demo_seed': True},
                },
            )

    @staticmethod
    def _weekdays_between(start_date, end_date):
        days = []
        current_date = start_date
        while current_date <= end_date:
            if current_date.weekday() < 5:
                days.append(current_date)
            current_date += timedelta(days=1)
        return days

    def _seed_staff_workflows(self, students, teachers, caretakers, doctors, today, rng):
        staff_by_role = {
            'teacher': teachers,
            'caretaker': caretakers,
            'doctor': doctors,
        }
        staff_days = self._weekdays_between(
            today - timedelta(days=ATTENDANCE_HISTORY_DAYS - 1),
            today,
        )
        attendance_batch = []
        for role_staff in staff_by_role.values():
            for staff in role_staff:
                for attendance_date in staff_days:
                    status = rng.choices(
                        ['present', 'late', 'absent', 'half_day'],
                        weights=[88, 5, 4, 3],
                        k=1,
                    )[0]
                    check_in, check_out = {
                        'present': (time(9, 0), time(17, 0)),
                        'late': (time(9, 30), time(17, 0)),
                        'absent': (None, None),
                        'half_day': (time(9, 0), time(13, 0)),
                    }[status]
                    attendance_batch.append(StaffAttendance(
                        staff=staff,
                        date=attendance_date,
                        status=status,
                        check_in_time=check_in,
                        check_out_time=check_out,
                        remarks=f'{DEMO_MARKER} Synthetic staff attendance.',
                        marked_by=staff.user,
                    ))
                    if len(attendance_batch) >= 5000:
                        StaffAttendance.objects.bulk_create(
                            attendance_batch,
                            ignore_conflicts=True,
                            batch_size=500,
                        )
                        attendance_batch.clear()
        if attendance_batch:
            StaffAttendance.objects.bulk_create(
                attendance_batch,
                ignore_conflicts=True,
                batch_size=500,
            )

        future_leave_by_role = {}
        for role, role_staff in staff_by_role.items():
            for index, staff in enumerate(role_staff, start=1):
                leave_status = ['approved', 'pending', 'rejected'][index % 3]
                leave_reason = f'{DEMO_MARKER} Sample {role} leave request {index:02d}.'
                LeaveRequest.objects.get_or_create(
                    staff=staff,
                    reason=leave_reason,
                    defaults={
                        'leave_type': ['annual', 'sick', 'casual'][index % 3],
                        'start_date': today - timedelta(days=20 + index),
                        'end_date': today - timedelta(days=18 + index),
                        'status': leave_status,
                        'approved_at': timezone.now() if leave_status == 'approved' else None,
                        'remarks': f'{DEMO_MARKER} Synthetic leave workflow.',
                    },
                )

            absent_staff = role_staff[0]
            cover_staff = role_staff[1]
            coverage_leave, _ = LeaveRequest.objects.get_or_create(
                staff=absent_staff,
                reason=f'{DEMO_MARKER} Future coverage example for {role}.',
                defaults={
                    'leave_type': 'annual',
                    'start_date': today + timedelta(days=7),
                    'end_date': today + timedelta(days=9),
                    'status': 'approved',
                    'approved_at': timezone.now(),
                    'remarks': f'{DEMO_MARKER} Synthetic leave linked to coverage examples.',
                },
            )
            future_leave_by_role[role] = (coverage_leave, cover_staff)

        for role, (leave_request, cover_staff) in future_leave_by_role.items():
            for student in students[:10]:
                child = student['child']
                is_assigned = student['index'] % 4 != 0
                StaffCoverage.objects.get_or_create(
                    leave_request=leave_request,
                    child=child,
                    role=role,
                    defaults={
                        'absent_staff': leave_request.staff,
                        'cover_staff': cover_staff if is_assigned else None,
                        'start_date': leave_request.start_date,
                        'end_date': leave_request.end_date,
                        'status': 'assigned' if is_assigned else 'open',
                        'override_reason': (
                            f'{DEMO_MARKER} Synthetic coverage assignment.'
                            if is_assigned else ''
                        ),
                        'assigned_by': cover_staff.user if is_assigned else None,
                    },
                )

        salary_months = [
            self._month_offset(today.replace(day=1), offset)
            for offset in range(-11, 1)
        ]
        for staff_index, role_staff in enumerate(staff_by_role.values()):
            for staff in role_staff:
                for month_start in salary_months:
                    month = month_start.month
                    year = month_start.year
                    base_salary = staff.salary
                    attendance_bonus = Decimal(2500 + (staff_index * 100))
                    overtime_pay = Decimal((staff_index % 4) * 750)
                    deductions = Decimal((staff_index % 3) * 500)
                    advances = Decimal((staff_index % 5) * 250)
                    net_salary = (
                        base_salary + attendance_bonus + overtime_pay - deductions - advances
                    )
                    payment_pattern = (staff_index + month) % 3
                    amount_paid = (
                        net_salary
                        if payment_pattern == 0
                        else net_salary / Decimal('2')
                        if payment_pattern == 1
                        else Decimal('0.00')
                    )
                    last_day = monthrange(year, month)[1]
                    payment_date = min(date(year, month, last_day), today)
                    SalaryRecord.objects.get_or_create(
                        staff=staff,
                        month=month,
                        year=year,
                        defaults={
                            'base_salary': base_salary,
                            'attendance_bonus': attendance_bonus,
                            'overtime_pay': overtime_pay,
                            'deductions': deductions,
                            'advances': advances,
                            'amount_paid': amount_paid,
                            'payment_date': payment_date if amount_paid > 0 else None,
                            'payment_method': 'bank_transfer' if amount_paid > 0 else '',
                            'payment_reference': (
                                f'DEMO-SAL-{staff.staff_id}-{year}-{month:02d}'
                                if amount_paid > 0 else ''
                            ),
                            'notes': f'{DEMO_MARKER} Simulated payroll; no transfer was made.',
                        },
                    )

        care_days = self._weekdays_between(today - timedelta(days=20), today)[-10:]
        care_logs = []
        for student in students:
            for care_date in care_days:
                care_logs.append(DailyCareLog(
                    child=student['child'],
                    caretaker=student['caretaker'],
                    date=care_date,
                    shift='morning',
                    hygiene_status=['completed', 'assistance_needed'][student['index'] % 2],
                    rest_status=['rested_well', 'restless', 'no_rest'][student['index'] % 3],
                    mood=['happy', 'calm', 'upset', 'unwell'][student['index'] % 4],
                    notes=f'{DEMO_MARKER} Synthetic daily care note.',
                    handover_notes=f'{DEMO_MARKER} Synthetic handover note.',
                ))
        DailyCareLog.objects.bulk_create(care_logs, ignore_conflicts=True, batch_size=500)

        for student in students[:25]:
            category = CareIncident.CATEGORY_CHOICES[(student['index'] - 1) % len(CareIncident.CATEGORY_CHOICES)][0]
            description = f'{DEMO_MARKER} Fictional care incident {student["index"]:03d}.'
            CareIncident.objects.get_or_create(
                child=student['child'],
                description=description,
                defaults={
                    'reported_by': student['caretaker'],
                    'assigned_doctor': student['doctor'],
                    'reviewed_by': student['doctor'],
                    'category': category,
                    'severity': ['low', 'moderate', 'high'][student['index'] % 3],
                    'immediate_action': f'{DEMO_MARKER} No real action; sample workflow only.',
                    'status': ['open', 'reviewed', 'resolved'][student['index'] % 3],
                    'review_notes': f'{DEMO_MARKER} Synthetic review note.',
                },
            )

    @staticmethod
    def _month_offset(month_start, offset):
        month_index = month_start.year * 12 + month_start.month - 1 + offset
        year, month_index = divmod(month_index, 12)
        return date(year, month_index + 1, 1)

    def _seed_meals(self, students, today, rng):
        schedules = {}
        for day, _day_label in MealSchedule.DAY_CHOICES:
            for meal_type, meal_label in MealSchedule.MEAL_CHOICES:
                schedule, _created = MealSchedule.objects.get_or_create(
                    day=day,
                    meal_type=meal_type,
                    defaults={
                        'food_items': MEAL_ITEMS[meal_type],
                        'nutritional_notes': f'{DEMO_MARKER} Sample {meal_label.lower()} menu.',
                        'is_active': True,
                    },
                )
                schedules[(day, meal_type)] = schedule

        meal_dates = self._weekdays_between(today - timedelta(days=20), today)[-10:]
        records = []
        eating_statuses = [value for value, _label in MealRecord.EATING_STATUS_CHOICES]
        for student in students:
            for meal_date in meal_dates:
                day = meal_date.strftime('%A').lower()
                for meal_type in ('breakfast', 'lunch'):
                    scheduled_food = schedules[(day, meal_type)].food_items
                    if not scheduled_food.startswith('DEMO:'):
                        scheduled_food = f'DEMO - {scheduled_food}'
                    records.append(MealRecord(
                        child=student['child'],
                        date=meal_date,
                        meal_type=meal_type,
                        scheduled_food=scheduled_food,
                        status=rng.choice(eating_statuses),
                        activity_notes=f'{DEMO_MARKER} Synthetic meal log.',
                        recorded_by=student['caretaker'],
                    ))
        MealRecord.objects.bulk_create(records, ignore_conflicts=True, batch_size=500)

    def _seed_sponsorships(self, students, today):
        sponsorships = []
        contributions = []
        sponsor_accounts = []
        for index, student in enumerate(students[:50], start=1):
            child = student['child']
            sponsorship_status = (
                'active' if index <= 35 else 'paused' if index <= 42 else 'ended'
            )
            sponsor_name, _ = self._child_identity(index + 200)
            sponsor_user = self._create_demo_account(
                username=f'demo_full_sponsor_{index:03d}',
                full_name=sponsor_name,
                role=AccountProfile.ROLE_SPONSOR,
                phone=f'+92 300 001{index:04d}',
                cnic=f'99999-{8_000_000 + index:07d}-{index % 10}',
            )
            sponsor_code = f'DEMO-SP-{index:04d}'
            existing = Sponsorship.objects.filter(sponsor_code=sponsor_code).first()
            if existing and not existing.sponsor_name.startswith('DEMO - '):
                raise CommandError(
                    f'{sponsor_code} belongs to a non-demo sponsorship; refusing to modify it.'
                )
            sponsorship, _ = Sponsorship.objects.update_or_create(
                sponsor_code=sponsor_code,
                defaults={
                    'sponsor': sponsor_user,
                    'sponsor_name': f'DEMO - {sponsor_name}',
                    'cnic': f'99999-{8_000_000 + index:07d}-{index % 10}',
                    'phone': f'+92 300 001{index:04d}',
                    'email': sponsor_user.email,
                    'child': child,
                    'support_interests': child.support_needs,
                    'support_notes': f'{DEMO_MARKER} Fictional sponsorship profile.',
                    'monthly_amount': Decimal(5000 + (index * 275)),
                    'assigned_staff': student['caretaker'],
                    'start_date': today - timedelta(days=30 * index),
                    'payment_method': 'DEMO - no external payment',
                    'last_payment_date': today - timedelta(days=15 + index),
                    'next_payment_date': today + timedelta(days=index % 28 + 1),
                    'status': sponsorship_status,
                    'ai_match_score': 60 + (index % 41),
                    'match_recommendations': [{'child_id': child.child_id, 'demo': True}],
                    'match_seen_child_ids': [child.child_id],
                    'matching_model': 'DEMO synthetic matching example',
                    'match_decision_source': 'admin_override',
                    'match_decision_reason': f'{DEMO_MARKER} Synthetic matching decision.',
                    'admin_notes': f'{DEMO_MARKER} No real sponsor or commitment.',
                    'ended_at': today - timedelta(days=5) if sponsorship_status == 'ended' else None,
                },
            )
            child.sponsor_status = 'available' if sponsorship_status == 'ended' else 'sponsored'
            child.has_been_sponsored = True
            child.save(update_fields=['sponsor_status', 'has_been_sponsored'])
            sponsorships.append(sponsorship)

            contribution_status = ['paid', 'requested', 'pending', 'failed'][index % 4]
            contribution_title = f'{DEMO_MARKER} Child needs sample {index:03d}.'
            contribution, _ = ChildNeedsContribution.objects.get_or_create(
                sponsorship=sponsorship,
                title=contribution_title,
                defaults={
                    'requested_by': student['caretaker'].user,
                    'source': 'sponsor' if index % 2 else 'admin_request',
                    'details': f'{DEMO_MARKER} Fictional contribution for interface testing.',
                    'amount': Decimal(15000 + (index * 625)),
                    'status': contribution_status,
                    'paid_at': timezone.now() if contribution_status == 'paid' else None,
                },
            )
            contributions.append(contribution)
            sponsor_accounts.append((sponsor_user, sponsorship))

        return sponsorships, contributions, sponsor_accounts

    def _seed_donor_accounts(self):
        donor_accounts = []
        for donation in Donation.objects.filter(
            transaction_id__startswith='DEMO-DON-',
        ).order_by('transaction_id'):
            donor_number = donation.transaction_id.rsplit('-', 1)[-1]
            donor_name = donation.donor_name.removeprefix('DEMO - ')
            donor = self._create_demo_account(
                username=f'demo_full_donor_{int(donor_number):03d}',
                full_name=donor_name,
                role=AccountProfile.ROLE_DONOR,
                phone=f'+92 300 002{int(donor_number):04d}',
            )
            if donation.donor_id and donation.donor_id != donor.pk:
                raise CommandError(
                    f'{donation.transaction_id} is linked to a non-demo donor; '
                    'refusing to change the donation.'
                )
            if donation.donor_id is None:
                donation.donor = donor
                donation.save(update_fields=['donor'])
            donor_accounts.append((donor, donation))
        return donor_accounts

    def _create_demo_account(self, username, full_name, role, phone, cnic=''):
        User = get_user_model()
        email = f'{username}@example.invalid'
        user, created = User.objects.get_or_create(
            username=username,
            defaults={
                'first_name': 'DEMO',
                'last_name': full_name,
                'email': email,
                'is_active': True,
                'is_staff': False,
            },
        )
        if not created and user.email != email:
            raise CommandError(
                f'Username {username} already exists and is not a demo account; refusing to modify it.'
            )
        if created:
            user.set_unusable_password()
            user.save(update_fields=['password'])
        elif user.has_usable_password():
            user.set_unusable_password()
            user.save(update_fields=['password'])
        if user.first_name != 'DEMO' or user.last_name != full_name:
            user.first_name = 'DEMO'
            user.last_name = full_name
            user.save(update_fields=['first_name', 'last_name'])

        profile, _ = AccountProfile.objects.get_or_create(
            user=user,
            defaults={'role': role, 'phone': phone, 'cnic': cnic},
        )
        if profile.role != role:
            raise CommandError(
                f'Demo username {username} already has a different account role.'
            )
        if profile.phone != phone or (cnic and profile.cnic != cnic):
            profile.phone = phone
            if cnic:
                profile.cnic = normalize_cnic(cnic, required=True)
            profile.save(update_fields=['phone', 'cnic', 'updated_at'])
        return user

    def _seed_demo_payments(self, sponsorships, contributions):
        donations = Donation.objects.filter(
            transaction_id__startswith='DEMO-DON-',
            status='completed',
        )
        for donation in donations:
            donation_number = donation.transaction_id.rsplit('-', 1)[-1]
            paid_at = timezone.make_aware(datetime.combine(donation.donated_at, time(12, 0)))
            self._ensure_demo_payment(
                f'DEMO-PAY-DON-{donation_number}',
                {
                    'initiated_by': donation.donor,
                    'donation': donation,
                    'purpose': Payment.PURPOSE_DONATION,
                    'amount': donation.amount,
                    'status': Payment.STATUS_PAID,
                    'paid_at': paid_at,
                },
            )

        for index, sponsorship in enumerate(sponsorships, start=1):
            status = (
                Payment.STATUS_PAID
                if index % 3 == 0
                else Payment.STATUS_PENDING
                if index % 3 == 1
                else Payment.STATUS_FAILED
            )
            self._ensure_demo_payment(
                f'DEMO-PAY-SP-{index:04d}',
                {
                    'initiated_by': sponsorship.sponsor,
                    'sponsorship': sponsorship,
                    'purpose': Payment.PURPOSE_SPONSORSHIP,
                    'amount': sponsorship.monthly_amount,
                    'status': status,
                    'paid_at': timezone.now() if status == Payment.STATUS_PAID else None,
                },
            )

        for index, contribution in enumerate(contributions, start=1):
            status = {
                ChildNeedsContribution.STATUS_PAID: Payment.STATUS_PAID,
                ChildNeedsContribution.STATUS_REQUESTED: Payment.STATUS_PENDING,
                ChildNeedsContribution.STATUS_PENDING: Payment.STATUS_PENDING,
                ChildNeedsContribution.STATUS_FAILED: Payment.STATUS_FAILED,
            }[contribution.status]
            self._ensure_demo_payment(
                f'DEMO-PAY-NEED-{index:04d}',
                {
                    'initiated_by': contribution.sponsorship.sponsor,
                    'child_contribution': contribution,
                    'purpose': Payment.PURPOSE_CHILD_NEEDS,
                    'amount': contribution.amount,
                    'status': status,
                    'paid_at': timezone.now() if status == Payment.STATUS_PAID else None,
                },
            )

    @staticmethod
    def _ensure_demo_payment(tracker_token, defaults):
        payment = Payment.objects.filter(tracker_token=tracker_token).first()
        if payment:
            expected_relation = {
                Payment.PURPOSE_DONATION: 'donation_id',
                Payment.PURPOSE_SPONSORSHIP: 'sponsorship_id',
                Payment.PURPOSE_CHILD_NEEDS: 'child_contribution_id',
            }[defaults['purpose']]
            expected_object = defaults[expected_relation.removesuffix('_id')]
            if (
                payment.purpose != defaults['purpose']
                or getattr(payment, expected_relation) != expected_object.pk
            ):
                raise CommandError(
                    f'{tracker_token} belongs to another payment; refusing to modify it.'
                )
            return payment
        return Payment.objects.create(tracker_token=tracker_token, **defaults)

    def _seed_sponsorship_communications(self, sponsorships):
        for index, sponsorship in enumerate(sponsorships, start=1):
            staff = sponsorship.assigned_staff
            sponsor = sponsorship.sponsor
            conversation, _ = SponsorshipConversation.objects.get_or_create(
                sponsorship=sponsorship,
                staff=staff,
            )
            messages = [
                (staff.user, f'{DEMO_MARKER} Synthetic sponsorship progress update.'),
                (sponsor, f'{DEMO_MARKER} Synthetic sponsor follow-up message.'),
            ]
            for sender, body in messages:
                if not SponsorshipMessage.objects.filter(
                    conversation=conversation,
                    sender=sender,
                    body=body,
                ).exists():
                    SponsorshipMessage.objects.create(
                        conversation=conversation,
                        sender=sender,
                        body=body,
                    )
            Notification.objects.get_or_create(
                recipient=sponsor,
                title=f'DEMO - Sponsorship update {index:03d}',
                defaults={
                    'body': f'{DEMO_MARKER} Sample notification.',
                    'url': '',
                },
            )

    def _seed_support_tickets(self, teachers, caretakers, doctors, donors, sponsors):
        staff_groups = {
            'teacher': teachers,
            'caretaker': caretakers,
            'doctor': doctors,
        }
        statuses = [
            SupportTicket.STATUS_OPEN,
            SupportTicket.STATUS_IN_PROGRESS,
            SupportTicket.STATUS_WAITING_USER,
            SupportTicket.STATUS_CLOSED,
        ]
        priorities = [
            SupportTicket.PRIORITY_LOW,
            SupportTicket.PRIORITY_NORMAL,
            SupportTicket.PRIORITY_HIGH,
            SupportTicket.PRIORITY_URGENT,
        ]
        for role, role_staff in staff_groups.items():
            for index, staff in enumerate(role_staff, start=1):
                self._create_support_ticket(
                    requester=staff.user,
                    role=role,
                    index=index,
                    responder=teachers[0].user,
                )

        for index, (donor, donation) in enumerate(donors, start=1):
            self._create_support_ticket(
                requester=donor,
                role='donor',
                index=index,
                responder=teachers[0].user,
                related_donation=donation,
            )
        for index, (sponsor, sponsorship) in enumerate(sponsors, start=1):
            self._create_support_ticket(
                requester=sponsor,
                role='sponsor',
                index=index,
                responder=teachers[0].user,
                related_sponsorship=sponsorship,
            )

    def _create_support_ticket(
        self,
        requester,
        role,
        index,
        responder,
        related_donation=None,
        related_sponsorship=None,
    ):
        categories = CATEGORY_CHOICES_BY_ROLE[role]
        category = categories[(index - 1) % len(categories)][0]
        statuses = [
            SupportTicket.STATUS_OPEN,
            SupportTicket.STATUS_IN_PROGRESS,
            SupportTicket.STATUS_WAITING_USER,
            SupportTicket.STATUS_CLOSED,
        ]
        priorities = [
            SupportTicket.PRIORITY_LOW,
            SupportTicket.PRIORITY_NORMAL,
            SupportTicket.PRIORITY_HIGH,
            SupportTicket.PRIORITY_URGENT,
        ]
        status = statuses[(index - 1) % len(statuses)]
        priority = priorities[(index - 1) % len(priorities)]
        ticket, _ = SupportTicket.objects.get_or_create(
            requester=requester,
            subject=f'DEMO - {role.title()} support case {index:03d}',
            defaults={
                'requester_role': role,
                'category': category,
                'status': status,
                'priority': priority,
                'priority_reviewed': priority in {
                    SupportTicket.PRIORITY_HIGH,
                    SupportTicket.PRIORITY_URGENT,
                },
                'urgent_flag': priority == SupportTicket.PRIORITY_URGENT,
                'closed_at': timezone.now() if status == SupportTicket.STATUS_CLOSED else None,
                'related_donation': related_donation,
                'related_sponsorship': related_sponsorship,
            },
        )
        first_body = f'{DEMO_MARKER} Synthetic support request for UI testing.'
        if not SupportMessage.objects.filter(
            ticket=ticket,
            sender=requester,
            body=first_body,
        ).exists():
            SupportMessage.objects.create(
                ticket=ticket,
                sender=requester,
                body=first_body,
            )
        response_body = f'{DEMO_MARKER} Synthetic support response.'
        if not SupportMessage.objects.filter(
            ticket=ticket,
            sender=responder,
            body=response_body,
        ).exists():
            SupportMessage.objects.create(
                ticket=ticket,
                sender=responder,
                body=response_body,
            )
