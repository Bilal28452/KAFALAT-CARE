import json
from io import BytesIO
from datetime import datetime, timedelta
from decimal import Decimal
from unittest.mock import patch

from PIL import Image
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import AccountProfile, AuditLog
from children.forms import ChildForm, EducationRecordForm
from children.models import Attendance, Child, Course, EducationRecord, EducationResult, HealthRecord
from meals.models import ChildAllergy, MealRecord, MealSchedule
from sponsorships.models import (
    Notification,
    Sponsorship,
    SponsorshipConversation,
    SponsorshipMessage,
)
from .coverage import (
    child_assignment_capacity_error,
    children_for_staff,
    education_records_for_teacher,
    staff_child_capacity,
    staff_child_capacity_status,
)
from .attendance_qr import create_staff_qr_token, load_staff_qr_token
from .models import (
    CareIncident,
    DailyCareLog,
    LeaveRequest,
    StaffAttendance,
    StaffCoverage,
    StaffMember,
)


User = get_user_model()


class StaffQrAttendanceTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            username='qr-admin',
            email='qr-admin@example.com',
            password='test-password',
        )
        AccountProfile.objects.create(user=self.admin, role=AccountProfile.ROLE_ADMIN)
        self.staff_user = User.objects.create_user(
            username='qr-staff',
            first_name='Ayesha',
            last_name='Khan',
            email='qr-staff@example.com',
            password='test-password',
        )
        AccountProfile.objects.create(user=self.staff_user, role=AccountProfile.ROLE_STAFF)
        self.staff = StaffMember.objects.create(
            user=self.staff_user,
            staff_id='QR-STAFF-001',
            position='Teacher',
            department='Education',
        )
        self.client.force_login(self.admin)

    def scan(self, token):
        return self.client.post(
            reverse('staff_attendance_scan'),
            data=json.dumps({'code': token}),
            content_type='application/json',
        )

    def test_staff_qr_contains_signed_unique_id_and_name(self):
        token = create_staff_qr_token(self.staff)
        identity = load_staff_qr_token(token)

        self.assertEqual(identity['staff_pk'], self.staff.pk)
        self.assertEqual(identity['staff_id'], 'QR-STAFF-001')
        self.assertEqual(identity['name'], 'Ayesha Khan')

    def test_admin_can_view_qr_image_and_attendance_scanner(self):
        qr_response = self.client.get(
            reverse('staff_attendance_qr', args=[self.staff.pk]),
        )
        self.assertEqual(qr_response.status_code, 200)
        self.assertEqual(qr_response['Content-Type'], 'image/svg+xml')
        self.assertIn(b'<svg', qr_response.content)

        detail_response = self.client.get(reverse('staff_detail', args=[self.staff.pk]))
        self.assertContains(detail_response, 'Staff Attendance QR')
        self.assertContains(detail_response, 'Show Staff Card')
        self.assertContains(
            detail_response,
            reverse('staff_attendance_qr', args=[self.staff.pk]),
        )
        card_response = self.client.get(reverse('staff_card', args=[self.staff.pk]))
        self.assertContains(card_response, 'Print Both Sides')
        self.assertContains(card_response, self.staff.staff_id)
        self.assertContains(card_response, 'Photo not available for Ayesha Khan')
        self.assertContains(card_response, 'Employee card QR code')
        self.assertContains(card_response, 'data-admin-sidebar')
        self.assertNotContains(card_response, 'Update your picture')
        self.assertContains(
            card_response,
            reverse('staff_attendance_qr', args=[self.staff.pk]),
        )
        self.assertEqual(self.client.get(reverse('staff_my_card')).status_code, 403)

        attendance_response = self.client.get(reverse('staff_attendance'))
        self.assertContains(attendance_response, 'QR Attendance Scanner')
        self.assertContains(attendance_response, 'Check-in')
        self.assertContains(attendance_response, 'Check-out')
        self.assertContains(attendance_response, "This Week's Attendance by Staff")
        self.assertContains(attendance_response, "This Month's Attendance by Staff")
        self.assertContains(attendance_response, 'Show Weekly Summary')
        self.assertContains(attendance_response, 'Show Monthly Summary')
        self.assertNotContains(attendance_response, 'Open QR')
        self.assertNotContains(
            attendance_response,
            reverse('staff_attendance_qr', args=[self.staff.pk]),
        )

    def test_generate_staff_card_saves_new_staff_and_opens_printable_card(self):
        new_user = User.objects.create_user(
            username='qr-staff-new',
            first_name='Sara',
            last_name='Ali',
            email='qr-staff-new@example.com',
            password='test-password',
        )
        AccountProfile.objects.create(
            user=new_user,
            role=AccountProfile.ROLE_STAFF,
            cnic='12345-1234567-1',
        )

        form_data = {
            'user': new_user.pk,
            'staff_id': 'QR-STAFF-002',
            'position': 'Teacher',
            'department': 'Education',
            'shift': 'morning',
            'salary': '50000',
            'joining_date': timezone.localdate().isoformat(),
            'employment_status': 'active',
            'experience': '',
            'qualification': '',
            'specialization': '',
            'medical_license': '',
            'submit_action': 'generate_card',
        }
        missing_photo_response = self.client.post(reverse('staff_create'), form_data)
        self.assertEqual(missing_photo_response.status_code, 200)
        self.assertIn('photo', missing_photo_response.context['form'].errors)
        self.assertFalse(StaffMember.objects.filter(staff_id='QR-STAFF-002').exists())

        image_buffer = BytesIO()
        Image.new('RGB', (8, 8), color='green').save(image_buffer, format='PNG')
        photo = SimpleUploadedFile(
            'staff-photo.png',
            image_buffer.getvalue(),
            content_type='image/png',
        )
        response = self.client.post(
            reverse('staff_create'),
            {**form_data, 'photo': photo},
            follow=True,
        )

        staff_member = StaffMember.objects.get(staff_id='QR-STAFF-002')
        self.addCleanup(staff_member.photo.delete, save=False)
        self.assertRedirects(response, reverse('staff_card', args=[staff_member.pk]))
        self.assertContains(response, 'Print Both Sides')
        self.assertContains(response, 'QR-STAFF-002')
        self.assertContains(response, staff_member.photo.url)
        card_html = response.content.decode()
        card_front = card_html.split(
            '<article class="staff-card-face staff-card-front" aria-label="Employee card front">',
            1,
        )[1].split('</article>', 1)[0]
        card_back = card_html.split(
            '<article class="staff-card-face staff-card-back" aria-label="Employee card back">',
            1,
        )[1].split('</article>', 1)[0]
        qr_url = reverse('staff_attendance_qr', args=[staff_member.pk])
        self.assertIn(staff_member.photo.url, card_front)
        self.assertNotIn(qr_url, card_front)
        self.assertIn(qr_url, card_back)
        self.assertEqual(card_back.count('<img'), 1)

    def test_first_scan_checks_in_second_checks_out_and_third_is_rejected(self):
        token = create_staff_qr_token(self.staff)
        local_timezone = timezone.get_fixed_timezone(300)
        local_times = [
            datetime(2026, 12, 3, 9, 15, tzinfo=local_timezone),
            datetime(2026, 12, 3, 17, 45, tzinfo=local_timezone),
        ]
        with patch(
            'staff_management.views.attendance_views.timezone.localtime',
            side_effect=local_times,
        ):
            check_in_response = self.scan(token)
            self.assertEqual(check_in_response.status_code, 200)
            self.assertEqual(check_in_response.json()['action'], 'check_in')
            self.assertEqual(check_in_response.json()['check_in_time'], '09:15')
            self.assertTrue(check_in_response.json()['attendance_created'])
            self.assertEqual(check_in_response.json()['previous_status'], '')
            self.assertEqual(
                check_in_response.json()['staff']['staff_id'],
                'QR-STAFF-001',
            )

            attendance = StaffAttendance.objects.get(staff=self.staff)
            self.assertEqual(attendance.status, 'present')
            self.assertEqual(attendance.check_in_time.strftime('%H:%M'), '09:15')
            self.assertIsNone(attendance.check_out_time)
            self.assertEqual(attendance.marked_by, self.admin)
            self.assertEqual(
                Notification.objects.filter(
                    recipient=self.staff_user,
                    title='Attendance marked',
                ).count(),
                1,
            )

            check_out_response = self.scan(token)
            self.assertEqual(check_out_response.status_code, 200)
            self.assertEqual(check_out_response.json()['action'], 'check_out')
            self.assertEqual(check_out_response.json()['check_out_time'], '17:45')
            attendance.refresh_from_db()
            self.assertEqual(attendance.check_out_time.strftime('%H:%M'), '17:45')
            self.assertEqual(
                Notification.objects.filter(
                    recipient=self.staff_user,
                    title='Attendance marked',
                ).count(),
                2,
            )

        with patch(
            'staff_management.views.attendance_views.timezone.localtime',
            return_value=local_times[1],
        ):
            duplicate_response = self.scan(token)
        self.assertEqual(duplicate_response.status_code, 409)
        self.assertEqual(StaffAttendance.objects.filter(staff=self.staff).count(), 1)

    def test_staff_can_view_only_own_attendance_and_card(self):
        today = timezone.localdate()
        attendance = StaffAttendance.objects.create(
            staff=self.staff,
            date=today,
            status='present',
            check_in_time='09:00',
        )
        self.client.force_login(self.staff_user)

        response = self.client.get(reverse('staff_my_attendance'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'My Attendance')
        self.assertContains(response, self.staff.staff_id)
        self.assertContains(response, '09:00')
        self.assertContains(response, reverse('staff_my_attendance'))
        self.assertContains(response, reverse('staff_my_card'))
        self.assertContains(response, 'This Week')
        self.assertContains(response, 'This Month')
        self.assertEqual(
            response.context['attendance_summaries'][0]['counts']['present'],
            1,
        )
        self.assertEqual(attendance.staff_id, self.staff.pk)

        card_response = self.client.get(reverse('staff_card', args=[self.staff.pk]))
        self.assertContains(card_response, 'Print Both Sides')
        self.assertContains(
            card_response,
            'Print Both Sides',
        )
        self.assertNotContains(card_response, 'data-admin-sidebar')
        self.assertContains(card_response, 'Update your picture')
        self.assertContains(card_response, reverse('staff_my_attendance'))
        qr_response = self.client.get(
            reverse('staff_attendance_qr', args=[self.staff.pk]),
        )
        self.assertEqual(qr_response.status_code, 200)

        other_user = User.objects.create_user(
            username='qr-staff-other',
            email='qr-staff-other@example.com',
            password='test-password',
        )
        AccountProfile.objects.create(user=other_user, role=AccountProfile.ROLE_STAFF)
        other_staff = StaffMember.objects.create(
            user=other_user,
            staff_id='QR-STAFF-OTHER',
            position='Caretaker',
            department='Child Care',
        )
        self.assertEqual(
            self.client.get(reverse('staff_card', args=[other_staff.pk])).status_code,
            403,
        )
        self.assertEqual(self.client.get(reverse('staff_my_card')).status_code, 200)
        self.assertEqual(
            self.client.get(
                reverse('staff_attendance_qr', args=[other_staff.pk]),
            ).status_code,
            403,
        )

    def test_staff_can_update_their_own_employee_card_picture(self):
        self.client.force_login(self.staff_user)
        invalid_photo_response = self.client.post(
            reverse('staff_my_card'),
            {'photo': SimpleUploadedFile(
                'not-an-image.png',
                b'not an image',
                content_type='image/png',
            )},
        )
        self.assertEqual(invalid_photo_response.status_code, 200)
        self.assertIn('photo', invalid_photo_response.context['photo_form'].errors)

        image_buffer = BytesIO()
        Image.new('RGB', (8, 8), color='blue').save(image_buffer, format='PNG')
        photo = SimpleUploadedFile(
            'my-photo.png',
            image_buffer.getvalue(),
            content_type='image/png',
        )
        response = self.client.post(
            reverse('staff_my_card'),
            {'photo': photo},
            follow=True,
        )

        self.assertRedirects(response, reverse('staff_my_card'))
        self.staff.refresh_from_db()
        self.assertTrue(self.staff.photo.name)
        self.assertContains(response, self.staff.photo.url)
        self.addCleanup(self.staff.photo.delete, save=False)

    def test_admin_manual_attendance_mark_sends_in_app_notification(self):
        response = self.client.post(
            reverse('staff_attendance'),
            {
                f'status_{self.staff.pk}': 'present',
                f'remarks_{self.staff.pk}': '',
            },
        )

        self.assertEqual(response.status_code, 302)
        notification = Notification.objects.get(
            recipient=self.staff_user,
            title='Attendance marked',
        )
        self.assertIn('marked Present', notification.body)
        self.assertEqual(notification.url, reverse('staff_my_attendance'))

        self.client.post(
            reverse('staff_attendance'),
            {
                f'status_{self.staff.pk}': 'present',
                f'remarks_{self.staff.pk}': '',
            },
        )
        self.assertEqual(
            Notification.objects.filter(
                recipient=self.staff_user,
                title='Attendance marked',
            ).count(),
            1,
        )

    def test_scanning_corrected_absence_reports_status_change(self):
        StaffAttendance.objects.create(
            staff=self.staff,
            date=timezone.localdate(),
            status='absent',
        )

        response = self.scan(create_staff_qr_token(self.staff))

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()['attendance_created'])
        self.assertEqual(response.json()['previous_status'], 'absent')
        self.assertEqual(response.json()['status'], 'present')

    def test_invalid_or_stale_qr_cannot_mark_attendance(self):
        token = create_staff_qr_token(self.staff)
        invalid_response = self.scan(token + 'invalid')
        self.assertEqual(invalid_response.status_code, 400)

        self.staff_user.first_name = 'Updated'
        self.staff_user.save(update_fields=['first_name'])
        stale_response = self.scan(token)
        self.assertEqual(stale_response.status_code, 400)
        self.assertFalse(StaffAttendance.objects.filter(staff=self.staff).exists())

    def test_inactive_staff_and_leave_records_are_not_checked_in(self):
        token = create_staff_qr_token(self.staff)
        self.staff.employment_status = 'inactive'
        self.staff.save(update_fields=['employment_status'])
        inactive_response = self.scan(token)
        self.assertEqual(inactive_response.status_code, 400)

        self.staff.employment_status = 'active'
        self.staff.save(update_fields=['employment_status'])
        StaffAttendance.objects.create(staff=self.staff, status='leave')
        leave_response = self.scan(token)
        self.assertEqual(leave_response.status_code, 409)
        attendance = StaffAttendance.objects.get(staff=self.staff)
        self.assertEqual(attendance.status, 'leave')
        self.assertIsNone(attendance.check_in_time)

    def test_non_admin_cannot_scan_staff_qr(self):
        self.client.force_login(self.staff_user)

        response = self.scan(create_staff_qr_token(self.staff))

        self.assertEqual(response.status_code, 403)
        self.assertFalse(StaffAttendance.objects.filter(staff=self.staff).exists())


class TeacherDashboardTests(TestCase):
    def setUp(self):
        self.teacher_user = User.objects.create_user(
            username='teacher1',
            email='teacher@example.com',
            password='test-password-123',
        )
        AccountProfile.objects.create(user=self.teacher_user, role=AccountProfile.ROLE_STAFF)
        self.teacher = StaffMember.objects.create(
            user=self.teacher_user,
            staff_id='ST001',
            position='Teacher',
            department='Education',
        )

    def test_staff_login_redirects_teacher_to_teacher_dashboard(self):
        response = self.client.post(reverse('admin_login'), {
            'email': 'teacher@example.com',
            'role': AccountProfile.ROLE_STAFF,
            'password': 'test-password-123',
        })

        self.assertRedirects(response, reverse('teacher_dashboard'))

    def test_staff_dashboard_route_redirects_teachers_to_their_workspace(self):
        self.client.force_login(self.teacher_user)

        response = self.client.get(reverse('dashboard'))

        self.assertRedirects(response, reverse('teacher_dashboard'))

    def test_anonymous_teacher_dashboard_request_uses_shared_staff_login(self):
        response = self.client.get(reverse('teacher_dashboard'))

        self.assertEqual(response.status_code, 302)
        self.assertIn('/accounts/admin_login/?role=staff', response['Location'])

    def test_dashboard_only_counts_results_for_assigned_students(self):
        assigned_child = Child.objects.create(child_id='CH001', full_name='Assigned Student')
        other_child = Child.objects.create(child_id='CH002', full_name='Unassigned Student')
        EducationRecord.objects.create(
            child=assigned_child,
            class_teacher=self.teacher,
            grade_level='class_1',
        )
        EducationRecord.objects.create(child=other_child, grade_level='class_2')
        course = Course.objects.create(title='Reading', code='READ-1')
        EducationResult.objects.create(
            child=assigned_child,
            course=course,
            teacher=self.teacher,
            term='term_1',
            score=85,
        )
        EducationResult.objects.create(
            child=other_child,
            course=course,
            teacher=self.teacher,
            term='term_1',
            score=45,
        )

        self.client.force_login(self.teacher_user)
        response = self.client.get(reverse('teacher_dashboard'))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['student_count'], 1)
        self.assertEqual(response.context['class_count'], 1)
        self.assertEqual(response.context['result_count'], 1)
        self.assertContains(response, 'Assigned Student')
        self.assertNotContains(response, 'Unassigned Student')
        self.assertContains(response, reverse('staff_my_attendance'))

    def test_my_students_page_only_lists_students_assigned_to_teacher(self):
        assigned_child = Child.objects.create(child_id='CH101', full_name='Assigned Student')
        other_child = Child.objects.create(child_id='CH102', full_name='Unassigned Student')
        EducationRecord.objects.create(
            child=assigned_child,
            class_teacher=self.teacher,
            grade_level='class_1',
            roll_number='R-101',
        )
        EducationRecord.objects.create(child=other_child, grade_level='class_2')

        self.client.force_login(self.teacher_user)
        response = self.client.get(reverse('teacher_students'))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['student_count'], 1)
        self.assertContains(response, 'Assigned Student')
        self.assertContains(response, 'R-101')
        self.assertNotContains(response, 'Unassigned Student')
        self.assertContains(response, 'data-admin-sidebar')
        self.assertContains(response, 'data-sidebar-toggle')
        self.assertContains(response, 'theme-toggle-btn')

    def test_teacher_can_mark_and_update_attendance_only_for_assigned_students(self):
        assigned_child = Child.objects.create(child_id='CH201', full_name='Assigned Student')
        other_child = Child.objects.create(child_id='CH202', full_name='Unassigned Student')
        EducationRecord.objects.create(child=assigned_child, class_teacher=self.teacher)
        EducationRecord.objects.create(child=other_child)
        attendance_date = timezone.localdate()
        post_data = {
            'date': attendance_date.isoformat(),
            f'status_{assigned_child.pk}': 'present',
            f'status_{other_child.pk}': 'absent',
        }

        self.client.force_login(self.teacher_user)
        response = self.client.post(reverse('teacher_attendance'), post_data)

        self.assertRedirects(
            response,
            f"{reverse('teacher_attendance')}?date={attendance_date.isoformat()}",
        )
        attendance = Attendance.objects.get(child=assigned_child, date=attendance_date)
        self.assertEqual(attendance.status, 'present')
        self.assertEqual(attendance.marked_by, 'ST001')
        self.assertFalse(Attendance.objects.filter(child=other_child, date=attendance_date).exists())

        response = self.client.get(reverse('teacher_attendance'), {'date': attendance_date.isoformat()})
        self.assertEqual(response.context['students'][0]['status_field'].value(), 'present')

        post_data[f'status_{assigned_child.pk}'] = 'late'
        self.client.post(reverse('teacher_attendance'), post_data)
        attendance.refresh_from_db()
        self.assertEqual(attendance.status, 'late')
        self.assertEqual(Attendance.objects.filter(child=assigned_child, date=attendance_date).count(), 1)

    def test_attendance_requires_status_for_each_assigned_student(self):
        child = Child.objects.create(child_id='CH203', full_name='Assigned Student')
        EducationRecord.objects.create(child=child, class_teacher=self.teacher)
        self.client.force_login(self.teacher_user)

        response = self.client.post(reverse('teacher_attendance'), {
            'date': timezone.localdate().isoformat(),
        })

        self.assertEqual(response.status_code, 200)
        self.assertIn(f'status_{child.pk}', response.context['attendance_form'].errors)
        self.assertFalse(Attendance.objects.filter(child=child).exists())

    def test_attendance_rejects_future_dates(self):
        child = Child.objects.create(child_id='CH204', full_name='Assigned Student')
        EducationRecord.objects.create(child=child, class_teacher=self.teacher)
        self.client.force_login(self.teacher_user)
        future_date = timezone.localdate() + timedelta(days=1)

        response = self.client.post(reverse('teacher_attendance'), {
            'date': future_date.isoformat(),
            f'status_{child.pk}': 'present',
        })

        self.assertEqual(response.status_code, 200)
        self.assertIn('date', response.context['attendance_form'].errors)
        self.assertFalse(Attendance.objects.filter(child=child).exists())

    def test_teacher_can_record_and_update_results_for_assigned_students(self):
        child = Child.objects.create(child_id='CH301', full_name='Assigned Student')
        EducationRecord.objects.create(child=child, class_teacher=self.teacher)
        course = Course.objects.create(title='Science', code='SCI-1')
        other_teacher = StaffMember.objects.create(
            staff_id='ST003',
            position='Teacher',
            department='Education',
        )
        self.client.force_login(self.teacher_user)

        response = self.client.post(reverse('teacher_result_create'), {
            'child': child.pk,
            'course': course.pk,
            'teacher': other_teacher.pk,
            'term': 'term_1',
            'score': '92.50',
            'remarks': 'Good work',
        })

        self.assertRedirects(response, reverse('teacher_results'))
        result = EducationResult.objects.get(child=child)
        self.assertEqual(result.teacher, self.teacher)
        self.assertEqual(result.grade, 'A+')

        response = self.client.post(reverse('teacher_result_update', args=[result.pk]), {
            'child': child.pk,
            'course': course.pk,
            'term': 'term_1',
            'score': '72.00',
            'remarks': 'Improving',
        })

        self.assertRedirects(response, reverse('teacher_results'))
        result.refresh_from_db()
        self.assertEqual(result.score, 72)
        self.assertEqual(result.grade, 'B')
        self.assertEqual(result.teacher, self.teacher)

    def test_teacher_cannot_record_a_result_for_unassigned_student(self):
        child = Child.objects.create(child_id='CH302', full_name='Unassigned Student')
        self.client.force_login(self.teacher_user)

        response = self.client.post(reverse('teacher_result_create'), {
            'child': child.pk,
            'term': 'term_1',
            'score': '80',
        })

        self.assertEqual(response.status_code, 200)
        self.assertIn('child', response.context['form'].errors)
        self.assertFalse(EducationResult.objects.filter(child=child).exists())

    def test_teacher_results_list_only_includes_own_results_for_assigned_students(self):
        assigned_child = Child.objects.create(child_id='CH303', full_name='Assigned Student')
        unassigned_child = Child.objects.create(child_id='CH304', full_name='Unassigned Student')
        EducationRecord.objects.create(child=assigned_child, class_teacher=self.teacher)
        other_teacher = StaffMember.objects.create(
            staff_id='ST004',
            position='Teacher',
            department='Education',
        )
        EducationResult.objects.create(child=assigned_child, teacher=self.teacher, score=85)
        EducationResult.objects.create(child=unassigned_child, teacher=self.teacher, score=60)
        EducationResult.objects.create(child=assigned_child, teacher=other_teacher, score=70)
        self.client.force_login(self.teacher_user)

        response = self.client.get(reverse('teacher_results'))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['result_count'], 1)
        self.assertContains(response, 'Assigned Student')
        self.assertNotContains(response, 'Unassigned Student')

    def test_teacher_cannot_edit_another_teachers_result(self):
        child = Child.objects.create(child_id='CH305', full_name='Assigned Student')
        EducationRecord.objects.create(child=child, class_teacher=self.teacher)
        other_teacher = StaffMember.objects.create(
            staff_id='ST005',
            position='Teacher',
            department='Education',
        )
        result = EducationResult.objects.create(child=child, teacher=other_teacher, score=70)
        self.client.force_login(self.teacher_user)

        response = self.client.get(reverse('teacher_result_update', args=[result.pk]))

        self.assertEqual(response.status_code, 404)

    def test_non_teacher_staff_cannot_access_teacher_dashboard(self):
        doctor_user = User.objects.create_user(
            username='doctor1',
            email='doctor@example.com',
            password='test-password-123',
        )
        AccountProfile.objects.create(user=doctor_user, role=AccountProfile.ROLE_STAFF)
        StaffMember.objects.create(
            user=doctor_user,
            staff_id='ST002',
            position='Doctor',
            department='Health',
        )

        self.client.force_login(doctor_user)
        for route_name in (
            'teacher_dashboard',
            'teacher_students',
            'teacher_attendance',
            'teacher_results',
        ):
            with self.subTest(route=route_name):
                response = self.client.get(reverse(route_name))
                self.assertRedirects(response, reverse('index'))

    def test_staff_login_requires_an_active_staff_record(self):
        unlinked_user = User.objects.create_user(
            username='unlinked',
            email='unlinked@example.com',
            password='test-password-123',
        )
        AccountProfile.objects.create(user=unlinked_user, role=AccountProfile.ROLE_STAFF)

        response = self.client.post(reverse('admin_login'), {
            'email': 'unlinked@example.com',
            'role': AccountProfile.ROLE_STAFF,
            'password': 'test-password-123',
        })

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.wsgi_request.user.is_authenticated)
        self.assertContains(response, 'An active staff profile must be linked to this account.')

    def test_account_without_assigned_role_cannot_choose_staff_at_login(self):
        unassigned_user = User.objects.create_user(
            username='unassigned',
            email='unassigned@example.com',
            password='test-password-123',
        )

        response = self.client.post(reverse('admin_login'), {
            'email': 'unassigned@example.com',
            'role': AccountProfile.ROLE_STAFF,
            'password': 'test-password-123',
        })

        self.assertEqual(response.status_code, 200)
        self.assertFalse(AccountProfile.objects.filter(user=unassigned_user).exists())
        self.assertContains(response, 'This account does not have an assigned role.')


class DoctorDashboardTests(TestCase):
    def setUp(self):
        self.doctor_user = User.objects.create_user(
            username='doctor1',
            email='doctor@example.com',
            password='test-password-123',
        )
        AccountProfile.objects.create(user=self.doctor_user, role=AccountProfile.ROLE_STAFF)
        self.doctor = StaffMember.objects.create(
            user=self.doctor_user,
            staff_id='ST101',
            position='Doctor',
            department='Health',
        )

    def test_staff_login_redirects_doctor_to_doctor_dashboard(self):
        response = self.client.post(reverse('admin_login'), {
            'email': 'doctor@example.com',
            'role': AccountProfile.ROLE_STAFF,
            'password': 'test-password-123',
        })

        self.assertRedirects(response, reverse('doctor_dashboard'))

    def test_staff_dashboard_route_redirects_doctors_to_their_workspace(self):
        self.client.force_login(self.doctor_user)

        response = self.client.get(reverse('dashboard'))

        self.assertRedirects(response, reverse('doctor_dashboard'))

    def test_doctor_dashboard_lists_only_assigned_children_and_health_records(self):
        assigned_child = Child.objects.create(child_id='CH401', full_name='Assigned Patient')
        unassigned_child = Child.objects.create(child_id='CH402', full_name='Unassigned Patient')
        assigned_child.doctors.add(self.doctor)
        HealthRecord.objects.create(
            child=assigned_child,
            last_checkup=timezone.localdate(),
            priority_level='critical',
            follow_up_status='pending',
            follow_up_due=timezone.localdate() + timedelta(days=1),
        )
        HealthRecord.objects.create(
            child=unassigned_child,
            last_checkup=timezone.localdate(),
            priority_level='critical',
            follow_up_status='pending',
            follow_up_due=timezone.localdate() + timedelta(days=1),
        )
        self.client.force_login(self.doctor_user)

        response = self.client.get(reverse('doctor_dashboard'))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['patient_count'], 1)
        self.assertEqual(response.context['critical_record_count'], 1)
        self.assertEqual(response.context['pending_followup_count'], 1)
        self.assertContains(response, 'Assigned Patient')
        self.assertNotContains(response, 'Unassigned Patient')
        self.assertContains(response, reverse('staff_my_attendance'))
        self.assertContains(response, 'data-admin-sidebar')
        self.assertContains(response, 'theme-toggle-btn')

    def test_doctor_can_open_only_an_assigned_patient_record(self):
        assigned_child = Child.objects.create(child_id='CH403', full_name='Assigned Patient')
        unassigned_child = Child.objects.create(child_id='CH404', full_name='Unassigned Patient')
        assigned_child.doctors.add(self.doctor)
        HealthRecord.objects.create(
            child=assigned_child,
            last_checkup=timezone.localdate(),
            diagnosis='Seasonal allergies',
        )
        self.client.force_login(self.doctor_user)

        response = self.client.get(reverse('doctor_patient_detail', args=[assigned_child.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Seasonal allergies')
        self.assertEqual(
            self.client.get(reverse('doctor_patient_detail', args=[unassigned_child.pk])).status_code,
            404,
        )

    def test_doctor_can_create_health_record_only_for_assigned_patient(self):
        assigned_child = Child.objects.create(child_id='CH405', full_name='Assigned Patient')
        unassigned_child = Child.objects.create(child_id='CH406', full_name='Unassigned Patient')
        assigned_child.doctors.add(self.doctor)
        self.client.force_login(self.doctor_user)

        form_response = self.client.get(
            reverse('doctor_health_record_create', args=[assigned_child.pk]),
        )
        self.assertEqual(form_response.status_code, 200)
        self.assertNotIn('child', form_response.context['form'].fields)
        self.assertNotIn('doctor_name', form_response.context['form'].fields)

        response = self.client.post(
            reverse('doctor_health_record_create', args=[assigned_child.pk]),
            {
                'child': unassigned_child.pk,
                'doctor_name': 'Someone Else',
                'record_type': 'checkup',
                'last_checkup': timezone.localdate().isoformat(),
                'temperature_c': '37.2',
                'vaccinations': 'pending',
                'status': 'under_care',
                'priority_level': 'high',
                'diagnosis': 'Seasonal allergies',
                'follow_up_status': 'pending',
            },
        )

        self.assertRedirects(
            response,
            reverse('doctor_patient_detail', args=[assigned_child.pk]),
        )
        record = HealthRecord.objects.get(child=assigned_child)
        self.assertEqual(record.doctor_name, 'ST101')
        self.assertEqual(record.diagnosis, 'Seasonal allergies')
        self.assertFalse(HealthRecord.objects.filter(child=unassigned_child).exists())
        self.assertEqual(
            self.client.get(
                reverse('doctor_health_record_create', args=[unassigned_child.pk]),
            ).status_code,
            404,
        )

    def test_doctor_can_update_only_records_for_assigned_patients(self):
        assigned_child = Child.objects.create(child_id='CH407', full_name='Assigned Patient')
        unassigned_child = Child.objects.create(child_id='CH408', full_name='Unassigned Patient')
        assigned_child.doctors.add(self.doctor)
        assigned_record = HealthRecord.objects.create(
            child=assigned_child,
            last_checkup=timezone.localdate(),
            doctor_name='Existing Doctor',
            diagnosis='Initial diagnosis',
        )
        unassigned_record = HealthRecord.objects.create(
            child=unassigned_child,
            last_checkup=timezone.localdate(),
            diagnosis='Private diagnosis',
        )
        self.client.force_login(self.doctor_user)

        response = self.client.post(
            reverse('doctor_health_record_update', args=[assigned_record.pk]),
            {
                'child': unassigned_child.pk,
                'doctor_name': 'Someone Else',
                'record_type': 'checkup',
                'last_checkup': timezone.localdate().isoformat(),
                'vaccinations': 'pending',
                'diagnosis': 'Updated diagnosis',
                'status': 'healthy',
                'priority_level': 'routine',
                'follow_up_status': 'pending',
            },
        )

        self.assertRedirects(
            response,
            reverse('doctor_patient_detail', args=[assigned_child.pk]),
        )
        assigned_record.refresh_from_db()
        self.assertEqual(assigned_record.child, assigned_child)
        self.assertEqual(assigned_record.doctor_name, 'Existing Doctor')
        self.assertEqual(assigned_record.diagnosis, 'Updated diagnosis')
        self.assertEqual(
            self.client.get(
                reverse('doctor_health_record_update', args=[unassigned_record.pk]),
            ).status_code,
            404,
        )

    def test_child_form_only_offers_active_doctor_staff(self):
        from children.forms import ChildForm

        inactive_doctor = StaffMember.objects.create(
            staff_id='ST102',
            position='Doctor',
            department='Health',
            employment_status='inactive',
        )
        teacher = StaffMember.objects.create(
            staff_id='ST103',
            position='Teacher',
            department='Education',
        )

        doctor_ids = set(ChildForm().fields['doctors'].queryset.values_list('pk', flat=True))

        self.assertIn(self.doctor.pk, doctor_ids)
        self.assertNotIn(inactive_doctor.pk, doctor_ids)
        self.assertNotIn(teacher.pk, doctor_ids)


class CaretakerDashboardTests(TestCase):
    def setUp(self):
        self.caretaker_user = User.objects.create_user(
            username='caretaker1',
            email='caretaker@example.com',
            password='test-password-123',
        )
        AccountProfile.objects.create(user=self.caretaker_user, role=AccountProfile.ROLE_STAFF)
        self.caretaker = StaffMember.objects.create(
            user=self.caretaker_user,
            staff_id='ST201',
            position='Care Taker',
            department='Child Care',
        )

    def test_staff_login_redirects_caretaker_to_caretaker_dashboard(self):
        response = self.client.post(reverse('admin_login'), {
            'email': 'caretaker@example.com',
            'role': AccountProfile.ROLE_STAFF,
            'password': 'test-password-123',
        })

        self.assertRedirects(response, reverse('caretaker_dashboard'))

    def test_caretaker_dashboard_shows_only_assigned_children_and_meal_logs(self):
        assigned_child = Child.objects.create(child_id='CH501', full_name='Assigned Child')
        unassigned_child = Child.objects.create(child_id='CH502', full_name='Unassigned Child')
        assigned_child.caretakers.add(self.caretaker)
        today = timezone.localdate()
        MealRecord.objects.create(
            child=assigned_child,
            date=today,
            meal_type='breakfast',
            scheduled_food='Egg and bread',
            status='ate_fully',
            recorded_by=self.caretaker,
        )
        MealRecord.objects.create(
            child=unassigned_child,
            date=today,
            meal_type='lunch',
            scheduled_food='Rice',
            status='refused',
        )
        self.client.force_login(self.caretaker_user)

        response = self.client.get(reverse('caretaker_dashboard'))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['child_count'], 1)
        self.assertEqual(response.context['meal_record_count'], 1)
        self.assertEqual(response.context['refused_meal_count'], 0)
        self.assertContains(response, 'Assigned Child')
        self.assertNotContains(response, 'Unassigned Child')
        self.assertContains(response, 'Education Tracking')
        self.assertContains(response, 'Health Tracking')
        self.assertContains(response, 'Child Messages')
        self.assertContains(response, reverse('staff_my_attendance'))
        self.assertContains(response, 'data-admin-sidebar')
        self.assertContains(response, 'theme-toggle-btn')

    def test_meal_follow_up_review_link_uses_a_date_with_active_caretaker_access(self):
        child = Child.objects.create(child_id='CH511', full_name='Coverage Review Child')
        absent_user = User.objects.create_user(
            username='absent-caretaker',
            email='absent-caretaker@example.com',
            password='test-password-123',
        )
        AccountProfile.objects.create(user=absent_user, role=AccountProfile.ROLE_STAFF)
        absent_caretaker = StaffMember.objects.create(
            user=absent_user,
            staff_id='ST-ABSENT',
            position='Care Taker',
            department='Child Care',
        )
        today = timezone.localdate()
        coverage_start = today - timedelta(days=2)
        leave_attendance = StaffAttendance.objects.create(
            staff=absent_caretaker,
            date=coverage_start,
            status='leave',
            marked_by=self.caretaker_user,
        )
        StaffCoverage.objects.create(
            staff_attendance=leave_attendance,
            absent_staff=absent_caretaker,
            cover_staff=self.caretaker,
            child=child,
            role=StaffCoverage.ROLE_CARETAKER,
            start_date=coverage_start,
            end_date=today,
            status=StaffCoverage.STATUS_ASSIGNED,
        )
        for day_offset in range(7):
            day = today - timedelta(days=day_offset)
            MealSchedule.objects.get_or_create(
                day=day.strftime('%A').lower(),
                meal_type='breakfast',
                defaults={'food_items': 'Porridge'},
            )
        self.client.force_login(self.caretaker_user)

        dashboard = self.client.get(reverse('caretaker_dashboard'))

        self.assertEqual(dashboard.status_code, 200)
        follow_up = next(
            item for item in dashboard.context['meal_follow_ups']
            if item['child'].pk == child.pk
        )
        self.assertIn(f'?date={coverage_start.isoformat()}', follow_up['review_url'])
        review = self.client.post(
            '/app/',
            HTTP_X_KC_TARGET=follow_up['review_url'],
            HTTP_X_KC_METHOD='GET',
        )
        self.assertEqual(review.status_code, 200)

    def test_caretaker_education_tracking_is_limited_to_class_and_attendance(self):
        assigned_child = Child.objects.create(child_id='CH509', full_name='Assigned Student')
        unassigned_child = Child.objects.create(child_id='CH510', full_name='Unassigned Student')
        EducationRecord.objects.create(
            child=assigned_child,
            grade_level='class_4',
            academic_year='2026-2027',
        )
        assigned_child.caretakers.add(self.caretaker)
        Attendance.objects.create(
            child=assigned_child,
            date=timezone.localdate(),
            status='present',
        )
        Attendance.objects.create(
            child=assigned_child,
            date=timezone.localdate() - timedelta(days=1),
            status='absent',
        )
        EducationResult.objects.create(
            child=assigned_child,
            score=99,
            remarks='Private academic result',
        )
        self.client.force_login(self.caretaker_user)

        response = self.client.get(reverse('caretaker_education_tracking'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Assigned Student')
        self.assertContains(response, 'Class 4')
        self.assertContains(response, '2026-2027')
        self.assertContains(response, '50.0%')
        self.assertNotContains(response, 'Unassigned Student')
        self.assertNotContains(response, 'Private academic result')
        self.assertNotContains(response, '99')

    def test_caretaker_health_tracking_shows_limited_health_summary(self):
        assigned_child = Child.objects.create(
            child_id='CH511',
            full_name='Assigned Patient',
            health_status='under_care',
        )
        unassigned_child = Child.objects.create(child_id='CH512', full_name='Unassigned Patient')
        assigned_child.caretakers.add(self.caretaker)
        ChildAllergy.objects.create(
            child=assigned_child,
            allergies='Peanuts',
            dietary_restrictions='No nuts',
        )
        HealthRecord.objects.create(
            child=assigned_child,
            last_checkup=timezone.localdate(),
            priority_level='high',
            follow_up_due=timezone.localdate() + timedelta(days=5),
            follow_up_status='pending',
            diagnosis='Restricted diagnosis details',
        )
        HealthRecord.objects.create(
            child=unassigned_child,
            last_checkup=timezone.localdate(),
            diagnosis='Unassigned private diagnosis',
        )
        self.client.force_login(self.caretaker_user)

        response = self.client.get(reverse('caretaker_health_tracking'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Assigned Patient')
        self.assertContains(response, 'Peanuts')
        self.assertContains(response, 'No nuts')
        self.assertContains(response, 'High')
        self.assertNotContains(response, 'Restricted diagnosis details')
        self.assertNotContains(response, 'Unassigned Patient')
        self.assertNotContains(response, 'Unassigned private diagnosis')

    def test_caretaker_can_view_only_messages_for_assigned_children(self):
        sponsor = User.objects.create_user(
            username='message-sponsor',
            email='message-sponsor@example.com',
            password='test-password-123',
        )
        AccountProfile.objects.create(user=sponsor, role=AccountProfile.ROLE_SPONSOR)
        unassigned_sponsor = User.objects.create_user(
            username='unassigned-message-sponsor',
            email='unassigned-message-sponsor@example.com',
            password='test-password-123',
        )
        AccountProfile.objects.create(user=unassigned_sponsor, role=AccountProfile.ROLE_SPONSOR)
        assigned_child = Child.objects.create(child_id='CH513', full_name='Assigned Student')
        unassigned_child = Child.objects.create(child_id='CH514', full_name='Unassigned Student')
        assigned_child.caretakers.add(self.caretaker)
        sponsorship = Sponsorship.objects.create(
            sponsor=sponsor,
            sponsor_code='SP-CARE-001',
            sponsor_name='Test Sponsor',
            monthly_amount='5000.00',
            start_date=timezone.localdate(),
            status='active',
            child=assigned_child,
        )
        unassigned_sponsorship = Sponsorship.objects.create(
            sponsor=unassigned_sponsor,
            sponsor_code='SP-CARE-002',
            sponsor_name='Test Sponsor',
            monthly_amount='5000.00',
            start_date=timezone.localdate(),
            status='active',
            child=unassigned_child,
        )
        other_staff = StaffMember.objects.create(
            staff_id='ST205',
            position='Teacher',
            department='Education',
        )
        assigned_conversation = SponsorshipConversation.objects.create(
            sponsorship=sponsorship,
            staff=self.caretaker,
        )
        assigned_other_staff_conversation = SponsorshipConversation.objects.create(
            sponsorship=sponsorship,
            staff=other_staff,
        )
        unassigned_conversation = SponsorshipConversation.objects.create(
            sponsorship=unassigned_sponsorship,
            staff=self.caretaker,
        )
        SponsorshipMessage.objects.create(
            conversation=assigned_conversation,
            sender=sponsor,
            body='Assigned child progress message',
        )
        SponsorshipMessage.objects.create(
            conversation=assigned_other_staff_conversation,
            sender=sponsor,
            body='Assigned child message for another staff member',
        )
        SponsorshipMessage.objects.create(
            conversation=unassigned_conversation,
            sender=sponsor,
            body='Unassigned child private message',
        )
        self.client.force_login(self.caretaker_user)

        response = self.client.get(reverse('caretaker_messages'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Assigned child progress message')
        self.assertNotContains(response, 'Assigned child message for another staff member')
        self.assertNotContains(response, 'Unassigned child private message')
        self.assertNotContains(response, 'Send Reply')

    def test_caretaker_can_log_meals_only_for_assigned_children(self):
        assigned_child = Child.objects.create(child_id='CH503', full_name='Assigned Child')
        unassigned_child = Child.objects.create(child_id='CH504', full_name='Unassigned Child')
        assigned_child.caretakers.add(self.caretaker)
        ChildAllergy.objects.create(
            child=assigned_child,
            allergies='Peanuts',
            dietary_restrictions='No nuts',
        )
        today = timezone.localdate()
        MealSchedule.objects.update_or_create(
            day=today.strftime('%A').lower(),
            meal_type='breakfast',
            defaults={'food_items': 'Egg and bread'},
        )
        MealSchedule.objects.filter(day=today.strftime('%A').lower()).exclude(
            meal_type='breakfast',
        ).update(is_active=False)
        self.client.force_login(self.caretaker_user)

        response = self.client.get(reverse('caretaker_meal_log', args=[assigned_child.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Peanuts')
        self.assertContains(response, 'No nuts')

        response = self.client.post(
            reverse('caretaker_meal_log', args=[assigned_child.pk]),
            {
                'date': today.isoformat(),
                'child': unassigned_child.pk,
                'status_breakfast': 'ate_fully',
                'notes_breakfast': 'Finished meal',
            },
        )

        self.assertRedirects(
            response,
            f"{reverse('caretaker_meal_log', args=[assigned_child.pk])}?date={today.isoformat()}",
        )
        meal_record = MealRecord.objects.get(child=assigned_child, date=today, meal_type='breakfast')
        self.assertEqual(meal_record.status, 'ate_fully')
        self.assertEqual(meal_record.recorded_by, self.caretaker)
        self.assertFalse(MealRecord.objects.filter(child=unassigned_child, date=today).exists())
        self.assertEqual(
            self.client.get(reverse('caretaker_meal_log', args=[unassigned_child.pk])).status_code,
            404,
        )

    def test_caretaker_cannot_log_meals_for_future_dates(self):
        child = Child.objects.create(child_id='CH505', full_name='Assigned Child')
        child.caretakers.add(self.caretaker)
        today = timezone.localdate()
        MealSchedule.objects.update_or_create(
            day=(today + timedelta(days=1)).strftime('%A').lower(),
            meal_type='breakfast',
            defaults={'food_items': 'Oatmeal'},
        )
        self.client.force_login(self.caretaker_user)

        response = self.client.post(
            reverse('caretaker_meal_log', args=[child.pk]),
            {
                'date': (today + timedelta(days=1)).isoformat(),
                'status_breakfast': 'ate_fully',
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn('date', response.context['form'].errors)
        self.assertFalse(MealRecord.objects.filter(child=child).exists())

    def test_child_form_only_offers_active_caretakers(self):
        from children.forms import ChildForm

        inactive_caretaker = StaffMember.objects.create(
            staff_id='ST202',
            position='Caregiver',
            department='Child Care',
            employment_status='inactive',
        )
        teacher = StaffMember.objects.create(
            staff_id='ST203',
            position='Teacher',
            department='Education',
        )

        caretaker_ids = set(ChildForm().fields['caretakers'].queryset.values_list('pk', flat=True))

        self.assertIn(self.caretaker.pk, caretaker_ids)
        self.assertNotIn(inactive_caretaker.pk, caretaker_ids)
        self.assertNotIn(teacher.pk, caretaker_ids)

    def test_non_caretaker_staff_cannot_access_caretaker_workspace(self):
        doctor_user = User.objects.create_user(
            username='doctor2',
            email='doctor2@example.com',
            password='test-password-123',
        )
        AccountProfile.objects.create(user=doctor_user, role=AccountProfile.ROLE_STAFF)
        StaffMember.objects.create(
            user=doctor_user,
            staff_id='ST204',
            position='Doctor',
            department='Health',
        )
        self.client.force_login(doctor_user)

        for route_name in (
            'caretaker_dashboard',
            'caretaker_education_tracking',
            'caretaker_health_tracking',
            'caretaker_messages',
        ):
            with self.subTest(route=route_name):
                response = self.client.get(reverse(route_name))
                self.assertRedirects(response, reverse('index'))

    def test_caretaker_can_save_daily_care_and_handover_for_assigned_child(self):
        child = Child.objects.create(child_id='CH506', full_name='Assigned Child')
        unassigned_child = Child.objects.create(child_id='CH507', full_name='Unassigned Child')
        child.caretakers.add(self.caretaker)
        today = timezone.localdate()
        self.client.force_login(self.caretaker_user)

        response = self.client.post(
            reverse('caretaker_daily_care', args=[child.pk]),
            {
                'date': today.isoformat(),
                'hygiene_status': 'completed',
                'rest_status': 'rested_well',
                'mood': 'calm',
                'notes': 'Participated in activities.',
                'handover_notes': 'Needs a water bottle.',
                'shift': 'night',
            },
        )

        self.assertRedirects(
            response,
            f"{reverse('caretaker_daily_care', args=[child.pk])}?date={today.isoformat()}",
        )
        care_log = DailyCareLog.objects.get(child=child, date=today)
        self.assertEqual(care_log.caretaker, self.caretaker)
        self.assertEqual(care_log.shift, self.caretaker.shift)
        self.assertEqual(care_log.handover_notes, 'Needs a water bottle.')
        self.assertEqual(
            self.client.get(reverse('caretaker_daily_care', args=[unassigned_child.pk])).status_code,
            404,
        )

    def test_caretaker_can_report_incident_and_assigned_doctor_can_review_it(self):
        child = Child.objects.create(child_id='CH508', full_name='Assigned Child')
        child.caretakers.add(self.caretaker)
        doctor_user = User.objects.create_user(
            username='doctor3',
            email='doctor3@example.com',
            password='test-password-123',
        )
        AccountProfile.objects.create(user=doctor_user, role=AccountProfile.ROLE_STAFF)
        doctor = StaffMember.objects.create(
            user=doctor_user,
            staff_id='ST301',
            position='Doctor',
            department='Health',
        )
        child.doctors.add(doctor)
        self.client.force_login(self.caretaker_user)

        response = self.client.post(
            reverse('caretaker_incident_report', args=[child.pk]),
            {
                'category': 'injury',
                'severity': 'high',
                'description': 'Small cut on the left hand.',
                'immediate_action': 'First aid was provided according to center procedure.',
            },
        )

        self.assertRedirects(response, reverse('caretaker_incidents'))
        incident = CareIncident.objects.get(child=child)
        self.assertEqual(incident.reported_by, self.caretaker)
        self.assertEqual(incident.status, 'open')

        self.client.force_login(doctor_user)
        response = self.client.get(reverse('doctor_incidents'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Small cut on the left hand.')
        response = self.client.post(
            reverse('doctor_incident_review', args=[incident.pk]),
            {
                'status': 'withdrawn',
                'review_notes': 'Not set by a doctor.',
            },
        )
        self.assertEqual(response.status_code, 200)
        incident.refresh_from_db()
        self.assertEqual(incident.status, 'open')

        response = self.client.post(
            reverse('doctor_incident_review', args=[incident.pk]),
            {
                'status': 'reviewed',
                'review_notes': 'Follow-up completed.',
            },
        )

        self.assertRedirects(response, reverse('doctor_incidents'))
        incident.refresh_from_db()
        self.assertEqual(incident.status, 'reviewed')
        self.assertEqual(incident.reviewed_by, doctor)

    def test_caretaker_incident_history_links_to_details_and_only_open_reports_can_withdraw(self):
        child = Child.objects.create(child_id='CH509', full_name='Assigned Child')
        child.caretakers.add(self.caretaker)
        open_incident = CareIncident.objects.create(
            child=child,
            reported_by=self.caretaker,
            category='injury',
            severity='low',
            description='Small scratch.',
        )
        reviewed_incident = CareIncident.objects.create(
            child=child,
            reported_by=self.caretaker,
            category='illness',
            severity='low',
            description='Feeling unwell.',
            status='reviewed',
            review_notes='Checked by the doctor.',
        )
        self.client.force_login(self.caretaker_user)

        response = self.client.get(reverse('caretaker_incidents'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            reverse('caretaker_incident_detail', args=[open_incident.pk]),
        )
        self.assertContains(
            response,
            reverse('caretaker_incident_withdraw', args=[open_incident.pk]),
        )
        self.assertNotContains(
            response,
            reverse('caretaker_incident_withdraw', args=[reviewed_incident.pk]),
        )

        detail_response = self.client.get(
            reverse('caretaker_incident_detail', args=[reviewed_incident.pk]),
        )

        self.assertContains(detail_response, 'Reviewed')
        self.assertContains(detail_response, 'Checked by the doctor.')
        self.assertNotContains(detail_response, 'Withdrawn')
        self.assertNotContains(detail_response, 'Withdraw Report')

    def test_caretaker_can_withdraw_open_incident_and_notify_reviewer(self):
        child = Child.objects.create(child_id='CH510', full_name='Assigned Child')
        child.caretakers.add(self.caretaker)
        doctor_user = User.objects.create_user(
            username='doctor-withdraw',
            email='doctor-withdraw@example.com',
            password='test-password-123',
        )
        AccountProfile.objects.create(user=doctor_user, role=AccountProfile.ROLE_STAFF)
        doctor = StaffMember.objects.create(
            user=doctor_user,
            staff_id='ST302',
            position='Doctor',
            department='Health',
        )
        incident = CareIncident.objects.create(
            child=child,
            reported_by=self.caretaker,
            assigned_doctor=doctor,
            category='injury',
            severity='low',
            description='Incorrect report.',
        )
        self.client.force_login(self.caretaker_user)

        response = self.client.post(
            reverse('caretaker_incident_withdraw', args=[incident.pk]),
        )

        incident.refresh_from_db()
        self.assertRedirects(
            response,
            reverse('caretaker_incident_detail', args=[incident.pk]),
        )
        self.assertEqual(incident.status, 'withdrawn')
        self.assertTrue(
            AuditLog.objects.filter(
                action='UPDATE',
                module='Care Incidents',
                record_id=str(incident.pk),
            ).exists(),
        )
        self.assertTrue(
            Notification.objects.filter(
                recipient=doctor_user,
                title='Care incident report withdrawn',
            ).exists(),
        )
        history_response = self.client.get(reverse('caretaker_incidents'))
        self.assertContains(history_response, 'Withdrawn')
        self.assertNotContains(
            history_response,
            reverse('caretaker_incident_withdraw', args=[incident.pk]),
        )

    def test_caretaker_cannot_withdraw_reviewed_or_another_caretakers_report(self):
        child = Child.objects.create(child_id='CH511', full_name='Assigned Child')
        child.caretakers.add(self.caretaker)
        second_user = User.objects.create_user(
            username='caretaker2',
            email='caretaker2@example.com',
            password='test-password-123',
        )
        AccountProfile.objects.create(user=second_user, role=AccountProfile.ROLE_STAFF)
        second_caretaker = StaffMember.objects.create(
            user=second_user,
            staff_id='ST202',
            position='Care Taker',
            department='Child Care',
        )
        child.caretakers.add(second_caretaker)
        reviewed_incident = CareIncident.objects.create(
            child=child,
            reported_by=self.caretaker,
            category='injury',
            severity='low',
            description='Already reviewed.',
            status='reviewed',
        )
        self.client.force_login(self.caretaker_user)

        get_response = self.client.get(
            reverse('caretaker_incident_withdraw', args=[reviewed_incident.pk]),
        )
        reviewed_response = self.client.post(
            reverse('caretaker_incident_withdraw', args=[reviewed_incident.pk]),
        )
        reviewed_incident.refresh_from_db()
        self.assertEqual(get_response.status_code, 405)
        self.assertRedirects(
            reviewed_response,
            reverse('caretaker_incident_detail', args=[reviewed_incident.pk]),
        )
        self.assertEqual(reviewed_incident.status, 'reviewed')

        self.client.force_login(second_user)
        self.assertEqual(
            self.client.get(
                reverse('caretaker_incident_detail', args=[reviewed_incident.pk]),
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(
                reverse('caretaker_incident_withdraw', args=[reviewed_incident.pk]),
            ).status_code,
            404,
        )


class StaffCoverageWorkflowTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            username='coverage-admin',
            email='coverage-admin@example.com',
            password='test-password',
        )
        AccountProfile.objects.create(user=self.admin, role=AccountProfile.ROLE_ADMIN)
        self.today = timezone.localdate()
        self.child = Child.objects.create(
            child_id='COV-001',
            full_name='Coverage Child',
        )

    def create_staff(self, username, staff_id, position):
        user = User.objects.create_user(
            username=username,
            email=f'{username}@example.com',
            password='test-password',
        )
        AccountProfile.objects.create(user=user, role=AccountProfile.ROLE_STAFF)
        staff_member = StaffMember.objects.create(
            user=user,
            staff_id=staff_id,
            position=position,
            department='Child Services',
        )
        return staff_member

    def create_leave(self, staff_member):
        return LeaveRequest.objects.create(
            staff=staff_member,
            leave_type='annual',
            start_date=self.today,
            end_date=self.today + timedelta(days=2),
            reason='Approved time away',
        )

    def approve_leave(self, leave):
        leave.status = 'approved'
        leave.approved_by = self.admin
        leave.approved_at = timezone.now()
        leave.save(update_fields=['status', 'approved_by', 'approved_at'])

    def child_assignment_data(self, child_id, primary_doctor=None, doctors=None, caretakers=None):
        return {
            'child_id': child_id,
            'full_name': 'New Coverage Child',
            'gender': '',
            'health_status': 'healthy',
            'priority_level': 'standard',
            'support_needs': [],
            'needs_summary': '',
            'monthly_support_need': '',
            'education_level': '',
            'sponsor_status': 'available',
            'emergency_contact': '',
            'admission_date': self.today.isoformat(),
            'primary_doctor': primary_doctor.pk if primary_doctor else '',
            'doctors': [staff.pk for staff in (doctors or [])],
            'caretakers': [staff.pk for staff in (caretakers or [])],
        }

    def test_child_cannot_be_assigned_to_staff_currently_on_leave(self):
        from children.forms import ChildForm

        doctor = self.create_staff('leave-doctor', 'COV-DOC-LEAVE', 'Doctor')
        caretaker = self.create_staff('leave-caretaker', 'COV-CARE-LEAVE', 'Caretaker')
        self.approve_leave(self.create_leave(doctor))
        StaffAttendance.objects.create(
            staff=caretaker,
            date=self.today,
            status='leave',
            marked_by=self.admin,
        )
        self.client.force_login(self.admin)

        response = self.client.post(
            reverse('child_create'),
            self.child_assignment_data(
                'COV-NEW',
                primary_doctor=doctor,
                doctors=[doctor],
                caretakers=[caretaker],
            ),
        )

        self.assertEqual(response.status_code, 200)
        form = response.context['form']
        self.assertIn('currently on leave today', str(form.errors['primary_doctor']))
        self.assertIn('currently on leave today', str(form.errors['doctors']))
        self.assertIn('currently on leave today', str(form.errors['caretakers']))
        self.assertFalse(Child.objects.filter(child_id='COV-NEW').exists())

    def test_existing_child_assignment_is_not_rejected_just_because_staff_is_on_leave(self):
        from children.forms import ChildForm

        doctor = self.create_staff('existing-leave-doctor', 'COV-DOC-EXISTING', 'Doctor')
        self.child.primary_doctor = doctor
        self.child.save(update_fields=['primary_doctor'])
        self.child.doctors.add(doctor)
        self.approve_leave(self.create_leave(doctor))

        form = ChildForm(
            data=self.child_assignment_data(
                self.child.child_id,
                primary_doctor=doctor,
                doctors=[doctor],
            ),
            instance=self.child,
        )

        self.assertTrue(form.is_valid(), form.errors)

    def test_class_teacher_cannot_be_assigned_during_approved_leave(self):
        teacher = self.create_staff('leave-teacher', 'COV-TEACH-LEAVE', 'Teacher')
        self.approve_leave(self.create_leave(teacher))
        self.client.force_login(self.admin)

        response = self.client.post(reverse('education_record_create'), {
            'child': self.child.pk,
            'grade_level': 'class_1',
            'roll_number': 'R-NEW',
            'class_teacher': teacher.pk,
            'admission_date_to_school': '',
            'academic_year': '2026-2027',
        })

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            'currently on leave today',
            str(response.context['form'].errors['class_teacher']),
        )
        self.assertFalse(EducationRecord.objects.filter(child=self.child).exists())

    def test_coverage_assignment_rejects_cover_staff_who_is_on_leave(self):
        absent = self.create_staff('coverage-absent', 'COV-CARE-ABSENT', 'Caretaker')
        unavailable_cover = self.create_staff('coverage-leave', 'COV-CARE-UNAVAILABLE', 'Caretaker')
        attendance = StaffAttendance.objects.create(
            staff=absent,
            date=self.today,
            status='leave',
            marked_by=self.admin,
        )
        coverage = StaffCoverage.objects.create(
            staff_attendance=attendance,
            absent_staff=absent,
            child=self.child,
            role=StaffCoverage.ROLE_CARETAKER,
            start_date=self.today,
            end_date=self.today,
            status=StaffCoverage.STATUS_OPEN,
            assigned_by=self.admin,
        )
        self.approve_leave(self.create_leave(unavailable_cover))
        self.client.force_login(self.admin)

        response = self.client.post(reverse('staff_coverage'), {
            'coverage_id': coverage.pk,
            'cover_staff': unavailable_cover.pk,
        })

        self.assertRedirects(response, reverse('staff_coverage'))
        coverage.refresh_from_db()
        self.assertEqual(coverage.status, StaffCoverage.STATUS_OPEN)
        self.assertIsNone(coverage.cover_staff)

    def test_leave_approval_requires_cover_or_documented_override(self):
        absent = self.create_staff('absent-care', 'COV-CARE-1', 'Caretaker')
        cover = self.create_staff('cover-care', 'COV-CARE-2', 'Caretaker')
        self.child.caretakers.add(absent)
        leave = self.create_leave(absent)
        self.client.force_login(self.admin)

        review = self.client.get(reverse('staff_leave_review', args=[leave.pk]))
        self.assertEqual(review.status_code, 200)
        self.assertContains(review, 'Coverage Child')
        self.assertContains(review, 'COV-CARE-2')

        approval_url = reverse('staff_leave_approve', args=[leave.pk])
        missing_cover_response = self.client.post(approval_url, {'remarks': ''})
        leave.refresh_from_db()
        self.assertRedirects(missing_cover_response, reverse('staff_leave_review', args=[leave.pk]))
        self.assertEqual(leave.status, 'pending')
        self.assertFalse(StaffCoverage.objects.filter(leave_request=leave).exists())

        approved_response = self.client.post(approval_url, {
            'remarks': 'Coverage arranged',
            f'cover_caretaker_{self.child.pk}': cover.pk,
        })
        leave.refresh_from_db()
        coverage = StaffCoverage.objects.get(leave_request=leave)
        self.assertRedirects(approved_response, reverse('staff_leaves'))
        self.assertEqual(leave.status, 'approved')
        self.assertEqual(coverage.cover_staff, cover)
        self.assertEqual(coverage.status, StaffCoverage.STATUS_ASSIGNED)
        self.assertFalse(children_for_staff(
            absent,
            StaffCoverage.ROLE_CARETAKER,
            self.today,
        ).filter(pk=self.child.pk).exists())
        self.assertTrue(children_for_staff(
            cover,
            StaffCoverage.ROLE_CARETAKER,
            self.today,
        ).filter(pk=self.child.pk).exists())

        self.client.force_login(cover.user)
        response = self.client.get(reverse('caretaker_children'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Temporary coverage')

    def test_admin_can_approve_without_cover_only_with_explicit_override(self):
        absent = self.create_staff('only-care', 'COV-CARE-3', 'Caretaker')
        self.child.caretakers.add(absent)
        leave = self.create_leave(absent)
        self.client.force_login(self.admin)
        approval_url = reverse('staff_leave_approve', args=[leave.pk])

        blocked_response = self.client.post(approval_url, {'remarks': ''})
        leave.refresh_from_db()
        self.assertRedirects(blocked_response, reverse('staff_leave_review', args=[leave.pk]))
        self.assertEqual(leave.status, 'pending')

        approved_response = self.client.post(approval_url, {
            'remarks': 'Emergency exception',
            'uncovered_acknowledged': 'on',
            'override_reason': 'No qualified cover was available.',
        })
        leave.refresh_from_db()
        coverage = StaffCoverage.objects.get(leave_request=leave)
        self.assertRedirects(approved_response, reverse('staff_leaves'))
        self.assertEqual(leave.status, 'approved')
        self.assertEqual(coverage.status, StaffCoverage.STATUS_OPEN)
        self.assertEqual(coverage.override_reason, 'No qualified cover was available.')

        response = self.client.get(reverse('staff_coverage'))
        self.assertContains(response, 'No qualified cover was available.')
        self.assertContains(response, 'Needs cover')

    def test_teacher_cover_is_limited_to_its_coverage_dates_and_class(self):
        absent = self.create_staff('absent-teacher', 'COV-TEACH-1', 'Teacher')
        cover = self.create_staff('cover-teacher', 'COV-TEACH-2', 'Teacher')
        EducationRecord.objects.create(child=self.child, class_teacher=absent)
        leave = self.create_leave(absent)
        leave.status = 'approved'
        leave.approved_by = self.admin
        leave.approved_at = timezone.now()
        leave.save(update_fields=['status', 'approved_by', 'approved_at'])
        StaffCoverage.objects.create(
            leave_request=leave,
            absent_staff=absent,
            cover_staff=cover,
            child=self.child,
            role=StaffCoverage.ROLE_TEACHER,
            start_date=leave.start_date,
            end_date=leave.end_date,
            status=StaffCoverage.STATUS_ASSIGNED,
            assigned_by=self.admin,
        )

        self.assertFalse(education_records_for_teacher(absent, self.today).exists())
        self.assertEqual(
            education_records_for_teacher(cover, self.today).get().child,
            self.child,
        )
        self.assertFalse(education_records_for_teacher(
            cover,
            leave.end_date + timedelta(days=1),
        ).exists())

    def test_same_day_absence_creates_and_cancels_emergency_coverage(self):
        absent = self.create_staff('sick-care', 'COV-CARE-4', 'Care Taker')
        cover = self.create_staff('same-day-cover', 'COV-CARE-5', 'Caregiver')
        self.child.caretakers.add(absent)
        self.client.force_login(self.admin)
        attendance_url = f"{reverse('staff_attendance')}?date={self.today.isoformat()}"
        attendance_response = self.client.post(attendance_url, {
            f'status_{absent.pk}': 'leave',
            f'remarks_{absent.pk}': 'Unexpected absence',
        })
        self.assertEqual(attendance_response.status_code, 302)
        attendance = StaffAttendance.objects.get(staff=absent, date=self.today)
        coverage = StaffCoverage.objects.get(staff_attendance=attendance)
        self.assertEqual(coverage.status, StaffCoverage.STATUS_OPEN)
        self.assertFalse(children_for_staff(
            absent,
            StaffCoverage.ROLE_CARETAKER,
            self.today,
        ).filter(pk=self.child.pk).exists())

        assign_response = self.client.post(reverse('staff_coverage'), {
            'coverage_id': coverage.pk,
            'cover_staff': cover.pk,
        })
        self.assertRedirects(assign_response, reverse('staff_coverage'))
        coverage.refresh_from_db()
        self.assertEqual(coverage.status, StaffCoverage.STATUS_ASSIGNED)
        self.assertEqual(coverage.cover_staff, cover)
        self.assertTrue(children_for_staff(
            cover,
            StaffCoverage.ROLE_CARETAKER,
            self.today,
        ).filter(pk=self.child.pk).exists())

        attendance_response = self.client.post(attendance_url, {
            f'status_{absent.pk}': 'present',
            f'remarks_{absent.pk}': 'Returned',
        })
        self.assertEqual(attendance_response.status_code, 302)
        coverage.refresh_from_db()
        self.assertEqual(coverage.status, StaffCoverage.STATUS_CANCELLED)
        self.assertFalse(children_for_staff(
            cover,
            StaffCoverage.ROLE_CARETAKER,
            self.today,
        ).filter(pk=self.child.pk).exists())

    def test_doctor_cover_receives_incident_and_can_review_it(self):
        absent = self.create_staff('absent-doctor', 'COV-DOC-1', 'Doctor')
        cover = self.create_staff('cover-doctor', 'COV-DOC-2', 'Doctor')
        caretaker = self.create_staff('incident-care', 'COV-CARE-6', 'Caretaker')
        self.child.primary_doctor = absent
        self.child.save(update_fields=['primary_doctor'])
        self.child.caretakers.add(caretaker)
        leave = self.create_leave(absent)
        leave.status = 'approved'
        leave.approved_by = self.admin
        leave.approved_at = timezone.now()
        leave.save(update_fields=['status', 'approved_by', 'approved_at'])
        StaffCoverage.objects.create(
            leave_request=leave,
            absent_staff=absent,
            cover_staff=cover,
            child=self.child,
            role=StaffCoverage.ROLE_DOCTOR,
            start_date=leave.start_date,
            end_date=leave.end_date,
            status=StaffCoverage.STATUS_ASSIGNED,
            assigned_by=self.admin,
        )
        incident = CareIncident.objects.create(
            child=self.child,
            reported_by=caretaker,
            assigned_doctor=absent,
            category='illness',
            severity='high',
            description='Needs a doctor review.',
        )

        from .views.caretaker_views import _notify_incident_reviewers

        with patch('staff_management.views.caretaker_views.notify_users') as notify:
            _notify_incident_reviewers(incident)

        self.assertTrue(any(
            call.args[0] == [cover.user]
            for call in notify.call_args_list
        ))
        self.client.force_login(cover.user)
        response = self.client.get(reverse('doctor_incident_review', args=[incident.pk]))
        self.assertEqual(response.status_code, 200)


class SalaryRecordFormTests(TestCase):
    def setUp(self):
        admin = User.objects.create_superuser(
            username='payroll-admin',
            email='payroll-admin@example.com',
            password='test-password',
        )
        AccountProfile.objects.create(user=admin, role=AccountProfile.ROLE_ADMIN)
        staff_user = User.objects.create_user(
            username='payroll-staff',
            email='payroll-staff@example.com',
            password='test-password',
        )
        AccountProfile.objects.create(user=staff_user, role=AccountProfile.ROLE_STAFF)
        self.staff = StaffMember.objects.create(
            user=staff_user,
            staff_id='PAY-001',
            position='Teacher',
            department='Education',
            salary=Decimal('50000.00'),
        )
        self.client.force_login(admin)

    def test_payroll_page_explains_calculation_and_payment_recording(self):
        response = self.client.get(reverse('staff_payroll_create'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '1. Calculate this period')
        self.assertContains(response, '2. Record a payment already made')
        self.assertContains(response, 'Saving this form does not charge or transfer funds.')
        self.assertContains(response, 'After you transfer this salary outside KafalatCare')
        self.assertContains(response, 'salary-net-total')

    def test_salary_form_accepts_named_month_and_saves_calculated_net_amount(self):
        from .forms import SalaryRecordForm

        form = SalaryRecordForm(data={
            'staff': self.staff.pk,
            'month': '12',
            'year': '2026',
            'base_salary': '50000.00',
            'attendance_bonus': '1500.00',
            'overtime_pay': '100.00',
            'deductions': '200.00',
            'advances': '1000.00',
            'amount_paid': '0.00',
            'payment_date': '',
            'payment_method': '',
            'payment_reference': '',
            'notes': '',
        })

        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data['month'], 12)
        salary = form.save()
        self.assertEqual(salary.net_salary, Decimal('50400.00'))


class StaffAssignmentCapacityTests(TestCase):
    def create_staff(self, staff_id, position, capacity=None):
        user = User.objects.create_user(
            username=staff_id.lower(),
            email=f'{staff_id.lower()}@example.com',
            password='test-password',
        )
        AccountProfile.objects.create(user=user, role=AccountProfile.ROLE_STAFF)
        return StaffMember.objects.create(
            user=user,
            staff_id=staff_id,
            position=position,
            department='Test',
            max_child_assignments=capacity,
        )

    def create_child(self, child_id):
        return Child.objects.create(child_id=child_id, full_name=child_id)

    def test_role_defaults_and_per_staff_capacity_overrides(self):
        doctor = self.create_staff('CAP-DOC', 'Doctor')
        caretaker = self.create_staff('CAP-CARE', 'Caretaker', capacity=8)
        teacher = self.create_staff('CAP-TEACH', 'Teacher')

        self.assertEqual(staff_child_capacity(doctor, StaffCoverage.ROLE_DOCTOR), 5)
        self.assertEqual(staff_child_capacity(caretaker, StaffCoverage.ROLE_CARETAKER), 8)
        self.assertIsNone(staff_child_capacity(teacher, StaffCoverage.ROLE_TEACHER))
        self.assertIn(
            'no student capacity set',
            child_assignment_capacity_error(teacher, StaffCoverage.ROLE_TEACHER),
        )

    def test_doctor_primary_and_additional_assignment_counts_once(self):
        doctor = self.create_staff('DISTINCT-DOC', 'Doctor', capacity=4)
        for index in range(5):
            child = self.create_child(f'DISTINCT-{index}')
            child.primary_doctor = doctor
            child.save(update_fields=['primary_doctor'])
            child.doctors.add(doctor)

        status = staff_child_capacity_status(doctor, StaffCoverage.ROLE_DOCTOR)

        self.assertEqual(status['assigned_count'], 5)
        self.assertEqual(status['remaining'], 0)
        self.assertTrue(status['over_capacity'])

    def test_child_form_rejects_new_assignments_to_full_doctor_and_caretaker(self):
        doctor = self.create_staff('FULL-DOC', 'Doctor', capacity=1)
        caretaker = self.create_staff('FULL-CARE', 'Caretaker', capacity=1)
        assigned_child = self.create_child('ALREADY-ASSIGNED')
        assigned_child.primary_doctor = doctor
        assigned_child.save(update_fields=['primary_doctor'])
        assigned_child.doctors.add(doctor)
        assigned_child.caretakers.add(caretaker)

        form = ChildForm(data={
            'child_id': 'NEW-ASSIGNMENT',
            'full_name': 'New Assignment',
            'gender': '',
            'health_status': 'healthy',
            'priority_level': 'standard',
            'support_needs': [],
            'needs_summary': '',
            'monthly_support_need': '',
            'education_level': '',
            'sponsor_status': 'available',
            'emergency_contact': '',
            'admission_date': '2026-05-01',
            'primary_doctor': doctor.pk,
            'doctors': [doctor.pk],
            'caretakers': [caretaker.pk],
        })

        self.assertFalse(form.is_valid())
        self.assertIn('primary_doctor', form.errors)
        self.assertIn('doctors', form.errors)
        self.assertIn('caretakers', form.errors)
        self.assertIn('1/1 children', str(form.errors))
        doctor_labels = [label for _, label in form.fields['primary_doctor'].choices]
        caretaker_labels = [label for _, label in form.fields['caretakers'].choices]
        self.assertIn(f'{doctor} (1/1 children)', doctor_labels)
        self.assertIn(f'{caretaker} (1/1 children)', caretaker_labels)

    def test_teacher_assignment_requires_capacity_and_blocks_full_class(self):
        teacher = self.create_staff('FULL-TEACH', 'Teacher', capacity=1)
        assigned_child = self.create_child('TEACHER-ASSIGNED')
        EducationRecord.objects.create(child=assigned_child, class_teacher=teacher)
        new_child = self.create_child('TEACHER-NEW')

        form = EducationRecordForm(data={
            'child': new_child.pk,
            'grade_level': '',
            'roll_number': '',
            'class_teacher': teacher.pk,
            'admission_date_to_school': '',
            'academic_year': '2025-2026',
        })

        self.assertFalse(form.is_valid())
        self.assertIn('class_teacher', form.errors)
        self.assertIn('1/1 students', str(form.errors))
        teacher_labels = [label for _, label in form.fields['class_teacher'].choices]
        self.assertIn(f'{teacher} (1/1 students)', teacher_labels)

    def test_teacher_without_configured_capacity_cannot_be_assigned(self):
        teacher = self.create_staff('UNCONFIGURED-TEACH', 'Teacher')
        child = self.create_child('TEACHER-UNCONFIGURED')

        form = EducationRecordForm(data={
            'child': child.pk,
            'grade_level': '',
            'roll_number': '',
            'class_teacher': teacher.pk,
            'admission_date_to_school': '',
            'academic_year': '2025-2026',
        })

        self.assertFalse(form.is_valid())
        self.assertIn('class_teacher', form.errors)
        self.assertIn('no student capacity set', str(form.errors))
        teacher_labels = [label for _, label in form.fields['class_teacher'].choices]
        self.assertIn(f'{teacher} (0 assigned; capacity not set)', teacher_labels)
