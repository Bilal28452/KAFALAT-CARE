import json
from datetime import timedelta
from decimal import Decimal
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import AccountProfile, ChatConversation, LearningQuizAttempt
from children.models import (
    Attendance,
    Child,
    Course,
    EducationRecord,
    EducationResult,
    HealthRecord,
)
from meals.models import ChildAllergy, MealRecord, MealSchedule
from donations.models import Donation
from staff_management.models import DailyCareLog, LeaveRequest, SalaryRecord, StaffMember
from sponsorships.models import Sponsorship
from payments.models import Payment
from support.models import SupportTicket


@override_settings(
    AI_SERVICE_URL="http://ai.test",
    AI_SERVICE_API_KEY="django-to-ai-key",
)
class ChatbotBridgeTests(TestCase):
    def setUp(self):
        cache.clear()
        self.endpoint = reverse("chatbot_message")

    def post_message(self, payload):
        return self.client.post(
            self.endpoint,
            data=json.dumps(payload),
            content_type="application/json",
        )

    @patch("accounts.views.chatbot_views.requests.post")
    def test_role_comes_from_authenticated_profile_not_browser_payload(self, post):
        user = get_user_model().objects.create_user(
            username="chat-sponsor",
            password="test-password",
        )
        AccountProfile.objects.create(user=user, role=AccountProfile.ROLE_SPONSOR)
        self.client.force_login(user)
        response = Mock(status_code=200)
        response.json.return_value = {"reply": "Sponsor dashboard"}
        post.return_value = response

        result = self.post_message({
            "message": "What can I ask about?",
            "role": "admin",
            "history": [{"role": "assistant", "content": "A private child health record."}],
        })

        self.assertEqual(result.status_code, 200)
        self.assertEqual(post.call_args.kwargs["json"]["role"], "sponsor")
        self.assertEqual(post.call_args.kwargs["json"]["history"], [])
        self.assertEqual(result.json()["reply"], "Sponsor dashboard")
        self.assertIsInstance(result.json()["conversation_id"], int)

    @patch("accounts.views.chatbot_views.requests.post")
    def test_superuser_child_profile_gets_child_dashboard_help(self, post):
        child_user = get_user_model().objects.create_superuser(
            username="child-chat-superuser",
            email="child-chat@example.com",
            password="test-password",
        )
        AccountProfile.objects.create(user=child_user, role=AccountProfile.ROLE_CHILD)
        self.client.force_login(child_user)

        result = self.post_message({"message": "Where can I find my dashboard?"})

        self.assertEqual(result.status_code, 200)
        self.assertIn("Child Portal sidebar", result.json()["reply"])
        self.assertIn("Choose Dashboard", result.json()["reply"])
        self.assertEqual(
            ChatConversation.objects.get(user=child_user).role,
            AccountProfile.ROLE_CHILD,
        )
        post.assert_not_called()

    @patch("accounts.views.chatbot_views.requests.post")
    def test_child_roman_urdu_math_help_and_misspelled_greeting(self, post):
        child_user = get_user_model().objects.create_user(
            username="child-chat-tutor",
            password="test-password",
        )
        AccountProfile.objects.create(user=child_user, role=AccountProfile.ROLE_CHILD)
        self.client.force_login(child_user)

        math = self.post_message({"message": "ma math kasy seekh sakta hou"})
        hello = self.post_message({"message": "hellow"})

        self.assertEqual(math.status_code, 200)
        self.assertIn("Math behtar karne", math.json()["reply"])
        self.assertIn("fractions", math.json()["reply"])
        self.assertNotIn("Your Child Portal has Education", math.json()["reply"])
        self.assertEqual(hello.status_code, 200)
        self.assertIn("school subject questions", hello.json()["reply"])
        post.assert_not_called()

    @patch("accounts.views.chatbot_views.requests.post")
    def test_user_can_ask_role_capabilities_for_all_portal_roles(self, post):
        child_user = get_user_model().objects.create_user(
            username="child-chat-capabilities",
            password="test-password",
        )
        AccountProfile.objects.create(user=child_user, role=AccountProfile.ROLE_CHILD)
        self.client.force_login(child_user)

        questions = {
            "What can staff do?": ("Teacher:", "Doctor:", "Caretaker:"),
            "What can an admin do?": ("Admin:", "Audit Logs"),
            "What can a sponsor do?": ("Sponsor:", "Monthly Payments"),
            "What can a donor do?": ("Donor:", "Receipts"),
            "What can a student do?": ("Student:", "learning quizzes"),
            "Staff kya kya kaam kar sakta hai?": ("Teacher:", "Caretaker:"),
            "What can all roles do?": ("Admin:", "Visitor:"),
        }
        for question, expected_parts in questions.items():
            with self.subTest(question=question):
                result = self.post_message({"message": question})
                self.assertEqual(result.status_code, 200)
                for expected in expected_parts:
                    self.assertIn(expected, result.json()["reply"])

        post.assert_not_called()

    def test_student_math_quiz_start_submit_progress_and_clear(self):
        child_user = get_user_model().objects.create_user(
            username="child-chat-quiz",
            password="test-password",
        )
        AccountProfile.objects.create(user=child_user, role=AccountProfile.ROLE_CHILD)
        child = Child.objects.create(
            child_id="CHAT-QUIZ-01",
            full_name="Quiz Test Student",
            portal_user=child_user,
            education_level="class_5",
        )
        self.client.force_login(child_user)
        learning_url = reverse("chatbot_learning")

        started = self.client.post(
            learning_url,
            data=json.dumps({"action": "start", "subject": "Math"}),
            content_type="application/json",
        )
        self.assertEqual(started.status_code, 200)
        quiz = started.json()
        self.assertEqual(quiz["subject"], "Math")
        self.assertEqual(len(quiz["questions"]), 5)
        self.assertNotIn("answer", quiz["questions"][0])

        attempt = LearningQuizAttempt.objects.get(pk=quiz["quiz_id"], child=child)
        answers = [question["answer"] for question in attempt.questions]
        submitted = self.client.post(
            learning_url,
            data=json.dumps({"action": "submit", "quiz_id": quiz["quiz_id"], "answers": answers}),
            content_type="application/json",
        )
        self.assertEqual(submitted.status_code, 200)
        self.assertEqual(submitted.json()["score"], 100)
        self.assertEqual(submitted.json()["total"], 5)

        progress = self.client.get(learning_url)
        self.assertEqual(progress.status_code, 200)
        self.assertEqual(progress.json()["recent_results"][0]["score"], 100)

        cleared = self.client.delete(learning_url)
        self.assertEqual(cleared.status_code, 200)
        self.assertFalse(LearningQuizAttempt.objects.filter(user=child_user, child=child).exists())

    @patch("accounts.views.chatbot_views.requests.post")
    def test_superuser_sponsor_profile_gets_sponsor_dashboard_help(self, post):
        sponsor = get_user_model().objects.create_superuser(
            username="sponsor-chat-superuser",
            email="sponsor-chat@example.com",
            password="test-password",
        )
        AccountProfile.objects.create(user=sponsor, role=AccountProfile.ROLE_SPONSOR)
        self.client.force_login(sponsor)

        result = self.post_message({"message": "Where can I find my dashboard?"})

        self.assertEqual(result.status_code, 200)
        self.assertIn("sponsor sidebar", result.json()["reply"])
        self.assertIn("sponsor dashboard", result.json()["reply"])
        self.assertEqual(ChatConversation.objects.get(user=sponsor).role, AccountProfile.ROLE_SPONSOR)
        post.assert_not_called()

    @patch("accounts.views.chatbot_views.requests.post")
    def test_sponsor_dashboard_questions_use_sponsor_navigation_without_ai(self, post):
        user = get_user_model().objects.create_user(
            username="chat-sponsor-dashboard",
            password="test-password",
        )
        AccountProfile.objects.create(user=user, role=AccountProfile.ROLE_SPONSOR)
        with patch("accounts.signals.record_audit_log"):
            self.client.force_login(user)

        for message, expected in (
            (
                "Where can I find my dashboard?",
                "In your sponsor sidebar, select Overview. That is your sponsor dashboard.",
            ),
            (
                "dashboard open kesy kery",
                "Apne Sponsor Portal ke sidebar mein Overview par click karein; yahi aapka sponsor dashboard hai.",
            ),
            (
                "Sponsor dashboard kahan hai?",
                "Apne Sponsor Portal ke sidebar mein Overview par click karein; yahi aapka sponsor dashboard hai.",
            ),
        ):
            with self.subTest(message=message):
                cache.clear()
                result = self.post_message({"message": message, "role": "admin"})

                self.assertEqual(result.status_code, 200)
                self.assertEqual(result.json()["reply"], expected)
                self.assertTrue(result.json()["local"])

        post.assert_not_called()

    @patch("accounts.views.chatbot_views.requests.post")
    def test_anonymous_requests_can_use_public_assistant_without_history(self, post):
        result = self.post_message({"message": "How do I log in?"})

        self.assertEqual(result.status_code, 200)
        self.assertIn("reply", result.json())
        self.assertNotIn("conversation_id", result.json())

    @patch("accounts.views.chatbot_views.requests.post")
    def test_admin_aggregate_questions_return_real_counts(self, post):
        admin = get_user_model().objects.create_superuser(
            username="aggregate-admin",
            email="aggregate-admin@example.com",
            password="test-password",
        )
        self.client.force_login(admin)
        Child.objects.create(child_id="FEMALE-1", full_name="Female One", gender="female")
        Child.objects.create(child_id="FEMALE-2", full_name="Female Two", gender="female")
        Child.objects.create(child_id="MALE-1", full_name="Male One", gender="male")
        Donation.objects.create(
            donor_name="Completed Donor",
            amount=Decimal("2500"),
            status="completed",
        )

        female = self.post_message({"message": "how many female children are in the system"})
        children = self.post_message({"message": "how many children do we have"})
        donations = self.post_message({"message": "what is the total completed donation amount"})
        overview = self.post_message({"message": "give me the system overview"})

        self.assertEqual(female.status_code, 200)
        self.assertIn("2 female", female.json()["reply"])
        self.assertIn("3 total", children.json()["reply"])
        self.assertIn("PKR 2,500.00", donations.json()["reply"])
        self.assertIn("Admin overview", overview.json()["reply"])
        post.assert_not_called()

    @patch("accounts.views.chatbot_views.requests.post")
    def test_staff_role_answers_use_position_and_assignments(self, post):
        from datetime import date

        teacher_user = get_user_model().objects.create_user(
            username="chat-teacher",
            first_name="Sara",
            last_name="Khan",
            password="test-password",
        )
        AccountProfile.objects.create(user=teacher_user, role=AccountProfile.ROLE_STAFF)
        teacher = StaffMember.objects.create(
            user=teacher_user,
            staff_id="CHAT-T-01",
            position="Teacher",
            department="Education",
            employment_status="active",
        )
        child = Child.objects.create(
            child_id="CHAT-STUDENT-01",
            full_name="Assigned Student",
            education_level="class_4",
        )
        EducationRecord.objects.create(
            child=child,
            grade_level="class_4",
            roll_number="4-A",
            class_teacher=teacher,
        )
        course = Course.objects.create(title="Science", code="CHAT-SCI")
        EducationResult.objects.create(
            child=child,
            course=course,
            teacher=teacher,
            term="term_1",
            score=Decimal("85"),
        )
        SalaryRecord.objects.create(
            staff=teacher,
            month=12,
            year=2026,
            base_salary=Decimal("50000"),
            amount_paid=Decimal("50000"),
        )
        LeaveRequest.objects.create(
            staff=teacher,
            leave_type="annual",
            start_date=date(2026, 12, 20),
            end_date=date(2026, 12, 22),
            reason="Family visit",
            status="pending",
        )

        self.client.force_login(teacher_user)
        dashboard = self.post_message({"message": "show my staff dashboard summary"})
        students = self.post_message({"message": "which students are assigned to me"})
        named = self.post_message({"message": "Assigned Student attendance"})
        salary = self.post_message({"message": "what is my salary"})
        leave = self.post_message({"message": "show my leave requests"})
        courses = self.post_message({"message": "which courses are assigned to me"})

        self.assertEqual(dashboard.status_code, 200)
        self.assertIn("1 assigned students", dashboard.json()["reply"])
        self.assertIn("Assigned Student", students.json()["reply"])
        self.assertIn("No attendance records", named.json()["reply"])
        self.assertIn("PKR", salary.json()["reply"])
        self.assertIn("Annual Leave", leave.json()["reply"])
        self.assertIn("Science", courses.json()["reply"])
        post.assert_not_called()

    @patch("accounts.views.chatbot_views.requests.post")
    def test_caretaker_role_answers_meals_care_and_assignments(self, post):
        caretaker_user = get_user_model().objects.create_user(
            username="chat-caretaker",
            first_name="Sara",
            last_name="Care",
            password="test-password",
        )
        AccountProfile.objects.create(
            user=caretaker_user,
            role=AccountProfile.ROLE_STAFF,
        )
        caretaker = StaffMember.objects.create(
            user=caretaker_user,
            staff_id="CHAT-C-01",
            position="Care Taker",
            department="Child Care",
            employment_status="active",
        )
        child = Child.objects.create(
            child_id="CHAT-CARE-01",
            full_name="Care Assigned Child",
        )
        child.caretakers.add(caretaker)
        today = timezone.localdate()
        MealSchedule.objects.update_or_create(
            day=today.strftime("%A").lower(),
            meal_type="lunch",
            defaults={
                "food_items": "Rice and lentils",
                "is_active": True,
            },
        )
        MealRecord.objects.create(
            child=child,
            date=today,
            meal_type="lunch",
            scheduled_food="Rice and lentils",
            status="ate_fully",
            recorded_by=caretaker,
        )
        DailyCareLog.objects.create(
            child=child,
            caretaker=caretaker,
            date=today,
            shift=caretaker.shift,
            hygiene_status="completed",
            rest_status="rested_well",
            mood="happy",
            notes="Normal day",
        )

        self.client.force_login(caretaker_user)
        assignments = self.post_message({"message": "which children are assigned to me"})
        meals = self.post_message({"message": "what meals are assigned for Care Assigned Child"})
        care = self.post_message({"message": "show my daily care logs"})

        self.assertEqual(assignments.status_code, 200)
        self.assertIn("Care Assigned Child", assignments.json()["reply"])
        self.assertIn("Rice and lentils", meals.json()["reply"])
        self.assertIn("Ate Fully", meals.json()["reply"])
        self.assertIn("Normal day", care.json()["reply"])
        post.assert_not_called()

    @patch("accounts.views.chatbot_views.requests.post")
    def test_donor_chat_answers_own_donation_receipt_impact_and_support(self, post):
        donor_user = get_user_model().objects.create_user(
            username="chat-donor",
            first_name="Donor",
            last_name="User",
            password="test-password",
        )
        AccountProfile.objects.create(
            user=donor_user,
            role=AccountProfile.ROLE_DONOR,
        )
        donation = Donation.objects.create(
            donor=donor_user,
            donor_name="Donor User",
            donor_type="individual",
            amount=Decimal("2500"),
            donation_type="one_time",
            allocated_to="Education",
            donated_at=timezone.localdate(),
            status="completed",
            transaction_id="DONOR-CHAT-001",
        )
        Payment.objects.create(
            initiated_by=donor_user,
            donation=donation,
            purpose=Payment.PURPOSE_DONATION,
            amount=Decimal("2500"),
            status=Payment.STATUS_PAID,
            paid_at=timezone.now(),
        )
        SupportTicket.objects.create(
            requester=donor_user,
            requester_role="donor",
            related_donation=donation,
            subject="Receipt question",
            category="receipt",
            status="open",
        )

        self.client.force_login(donor_user)
        donations = self.post_message({"message": "show my donation history"})
        receipts = self.post_message({"message": "show my available receipts"})
        impact = self.post_message({"message": "show my donor impact overview"})
        support = self.post_message({"message": "show my support tickets"})
        profile = self.post_message({"message": "show my donor profile"})

        self.assertIn("2,500", donations.json()["reply"])
        self.assertIn("Education", donations.json()["reply"])
        self.assertIn("Paid receipt records: 1", receipts.json()["reply"])
        self.assertIn("Education", impact.json()["reply"])
        self.assertIn("Receipt question", support.json()["reply"])
        self.assertIn("Donor User", profile.json()["reply"])
        post.assert_not_called()

    @patch("accounts.views.chatbot_views.requests.post")
    def test_sponsor_chat_answers_own_sponsorship_payment_and_child(self, post):
        sponsor_user = get_user_model().objects.create_user(
            username="chat-sponsor",
            first_name="Sponsor",
            last_name="User",
            password="test-password",
        )
        AccountProfile.objects.create(
            user=sponsor_user,
            role=AccountProfile.ROLE_SPONSOR,
        )
        child = Child.objects.create(
            child_id="CHAT-SPONSOR-01",
            full_name="Sponsored Child",
            gender="female",
            education_level="class_5",
            health_status="healthy",
        )
        sponsorship = Sponsorship.objects.create(
            sponsor=sponsor_user,
            sponsor_code="SP-CHAT-01",
            sponsor_name="Sponsor User",
            cnic="12345-1234567-1",
            child=child,
            monthly_amount=Decimal("5000"),
            status="active",
        )
        EducationRecord.objects.create(
            child=child,
            grade_level="class_5",
            attendance_percent="95",
            academic_year="2025-2026",
        )
        course = Course.objects.create(title="English", code="CHAT-ENG")
        EducationResult.objects.create(
            child=child,
            course=course,
            term="term_1",
            score=Decimal("91"),
        )
        HealthRecord.objects.create(
            child=child,
            last_checkup=timezone.localdate(),
            status="healthy",
            record_type="checkup",
        )
        MealRecord.objects.create(
            child=child,
            date=timezone.localdate(),
            meal_type="lunch",
            scheduled_food="Rice and vegetables",
            status="ate_fully",
        )
        Payment.objects.create(
            initiated_by=sponsor_user,
            sponsorship=sponsorship,
            purpose=Payment.PURPOSE_SPONSORSHIP,
            amount=Decimal("5000"),
            status=Payment.STATUS_PAID,
        )

        self.client.force_login(sponsor_user)
        sponsorship_reply = self.post_message({"message": "what is my sponsorship status"})
        payment_reply = self.post_message({"message": "show my payment history"})
        child_reply = self.post_message({"message": "show my sponsored child profile"})
        education_reply = self.post_message({"message": "what are my sponsored child's results"})
        health_reply = self.post_message({"message": "show sponsored child health"})
        meal_reply = self.post_message({"message": "show sponsored child meals"})

        self.assertIn("SP-CHAT-01", sponsorship_reply.json()["reply"])
        self.assertIn("5,000", payment_reply.json()["reply"])
        self.assertIn("Sponsored Child", child_reply.json()["reply"])
        self.assertIn("English", education_reply.json()["reply"])
        self.assertIn("healthy", health_reply.json()["reply"].lower())
        self.assertIn("Rice and vegetables", meal_reply.json()["reply"])
        post.assert_not_called()

    def test_anonymous_public_organization_information_is_aggregate_only(self):
        result = self.post_message({
            "message": "Tell me about KafalatCare, how many children and monthly estimated expenses?",
        })
        self.assertEqual(result.status_code, 200)
        self.assertIn("children", result.json()["reply"].lower())
        self.assertIn("PKR", result.json()["reply"])
        self.assertTrue(result.json()["local"])

    def test_anonymous_public_questions_return_public_guidance(self):
        questions = {
            "is ma ham kam se kam kitni donation de sakty hain": "PKR 100",
            "kitne portals hain": "Admin",
            "donor aur sponsor me kya farq hai": "general donation",
            "public dashboard kahan hai": "dashboard",
            "audit ki details check kar sakta hun": "private",
        }
        for question, expected in questions.items():
            with self.subTest(question=question):
                result = self.post_message({"message": question})
                self.assertEqual(result.status_code, 200)
                self.assertIn(expected.lower(), result.json()["reply"].lower())

    @patch("accounts.views.chatbot_views.requests.post")
    def test_child_portal_chat_shows_own_visible_records(self, post):
        child_user = get_user_model().objects.create_user(
            username="own-record-child",
            password="test-password",
        )
        AccountProfile.objects.create(user=child_user, role=AccountProfile.ROLE_CHILD)
        child = Child.objects.create(
            child_id="OWN-CHILD-01",
            full_name="Own Portal Child",
            portal_user=child_user,
            date_of_birth=timezone.localdate() - timedelta(days=365 * 10),
            education_level="class_5",
            health_status="under_care",
        )
        EducationRecord.objects.create(
            child=child,
            grade_level="class_5",
            roll_number="5-A-01",
            attendance_percent="90",
            academic_year="2025-2026",
        )
        course = Course.objects.create(title="Science", code="OWN-SCIENCE")
        EducationResult.objects.create(
            child=child,
            course=course,
            term="term_2",
            score=Decimal("82"),
            remarks="Good understanding",
        )
        today = timezone.localdate()
        Attendance.objects.create(child=child, date=today, status="present")
        Attendance.objects.create(child=child, date=today - timedelta(days=1), status="absent")
        HealthRecord.objects.create(
            child=child,
            record_type="checkup",
            last_checkup=today,
            next_checkup=today + timedelta(days=30),
            vaccinations="complete",
        )
        MealRecord.objects.create(
            child=child,
            date=today,
            meal_type="lunch",
            scheduled_food="Rice and lentils",
            status="ate_fully",
        )
        ChildAllergy.objects.create(
            child=child,
            allergies="Milk",
            dietary_restrictions="No dairy",
        )

        self.client.force_login(child_user)

        questions = {
            "show my profile": "OWN-CHILD-01",
            "what is my class": "Class 5",
            "show my results": "Science",
            "check my attendance": "50%",
            "my health summary": "Under Care",
            "show my meals": "Rice and lentils",
            "show dashboard summary": "Learning results",
        }
        for question, expected in questions.items():
            with self.subTest(question=question):
                result = self.post_message({"message": question})
                self.assertEqual(result.status_code, 200)
                self.assertIn(expected.lower(), result.json()["reply"].lower())
        post.assert_not_called()

    @patch("accounts.views.chatbot_views.requests.post")
    def test_child_portal_answers_teacher_doctor_and_student_queries(self, post):
        child_user = get_user_model().objects.create_user(
            username="portal-child",
            password="test-password",
        )
        AccountProfile.objects.create(user=child_user, role=AccountProfile.ROLE_CHILD)
        child = Child.objects.create(
            child_id="CHILD-PORTAL-01",
            full_name="Portal Child",
            portal_user=child_user,
        )

        teacher_user = get_user_model().objects.create_user(
            username="portal-teacher",
            first_name="Sara",
            last_name="Khan",
            password="test-password",
        )
        AccountProfile.objects.create(user=teacher_user, role=AccountProfile.ROLE_STAFF)
        teacher = StaffMember.objects.create(
            user=teacher_user,
            staff_id="TEACHER-01",
            position="Teacher",
            department="Education",
        )
        EducationRecord.objects.create(
            child=child,
            grade_level="class_3",
            class_teacher=teacher,
        )

        doctor_user = get_user_model().objects.create_user(
            username="portal-doctor",
            first_name="Ahmed",
            last_name="Ali",
            password="test-password",
        )
        AccountProfile.objects.create(user=doctor_user, role=AccountProfile.ROLE_STAFF)
        doctor = StaffMember.objects.create(
            user=doctor_user,
            staff_id="DOCTOR-01",
            position="Doctor",
            department="Health",
        )
        child.primary_doctor = doctor
        child.save(update_fields=["primary_doctor"])

        self.client.force_login(child_user)

        teacher_reply = self.post_message({"message": "mary teacher ka kya name ha"})
        doctor_reply = self.post_message({"message": "mary doctor kon hn"})
        student_reply = self.post_message({"message": "ma student hou"})
        greeting = self.post_message({"message": "h"})

        self.assertEqual(teacher_reply.status_code, 200)
        self.assertIn("Sara Khan", teacher_reply.json()["reply"])
        self.assertNotIn("Muhammad Hassan", teacher_reply.json()["reply"])

        self.assertEqual(doctor_reply.status_code, 200)
        self.assertIn("Ahmed Ali", doctor_reply.json()["reply"])

        self.assertEqual(student_reply.status_code, 200)
        self.assertIn("Child/Student Portal", student_reply.json()["reply"])

        self.assertEqual(greeting.status_code, 200)
        self.assertIn("Hello", greeting.json()["reply"])
        post.assert_not_called()

    @patch("accounts.views.chatbot_views.requests.post")
    def test_admin_can_get_named_child_identity_and_education_summary(self, post):
        admin = get_user_model().objects.create_superuser(
            username="named-child-admin",
            email="named-child-admin@example.com",
            password="test-password",
        )
        self.client.force_login(admin)
        child = Child.objects.create(
            child_id="ALI-RAZA-001",
            full_name="Ali Raza",
            gender="male",
            education_level="class_5",
            health_status="under_care",
        )
        EducationRecord.objects.create(
            child=child,
            grade_level="class_5",
            roll_number="5-A-12",
            attendance_percent="92.50",
        )
        course = Course.objects.create(title="Mathematics", code="CHAT-MATH")
        EducationResult.objects.create(
            child=child,
            course=course,
            term="term_1",
            score=Decimal("88"),
            remarks="Good progress",
        )
        today = timezone.localdate()
        Attendance.objects.create(child=child, date=today, status="present")
        Attendance.objects.create(child=child, date=today - timedelta(days=1), status="absent")

        identity = self.post_message({"message": "Ali Raza kon hai?"})
        education = self.post_message({"message": "Ali Raza ki education kaisi ja rahi hai?"})

        self.assertEqual(identity.status_code, 200)
        self.assertIn("Ali Raza", identity.json()["reply"])
        self.assertIn("ALI-RAZA-001", identity.json()["reply"])
        self.assertIn("Child ID", identity.json()["reply"])

        self.assertEqual(education.status_code, 200)
        self.assertIn("Ali Raza", education.json()["reply"])
        self.assertIn("Class/Grade: Class 5", education.json()["reply"])
        self.assertIn("92.50%", education.json()["reply"])
        self.assertIn("Mathematics", education.json()["reply"])
        self.assertIn("88%", education.json()["reply"])
        post.assert_not_called()

    @patch("accounts.views.chatbot_views.requests.post")
    def test_authenticated_roles_receive_complete_capability_summaries(self, post):
        cases = {
            AccountProfile.ROLE_ADMIN: ("Admin portal capabilities", "audit logs"),
            AccountProfile.ROLE_SPONSOR: ("Sponsor portal capabilities", "Additional Support"),
            AccountProfile.ROLE_DONOR: ("Donor portal capabilities", "My Donations"),
            AccountProfile.ROLE_CHILD: ("Child/Student portal capabilities", "My Results"),
        }
        for role, expected_parts in cases.items():
            with self.subTest(role=role):
                user = get_user_model().objects.create_user(
                    username=f"capabilities-{role}",
                    password="test-password",
                )
                AccountProfile.objects.create(user=user, role=role)
                self.client.force_login(user)
                result = self.post_message({
                    "message": "What are all the functions and features available to my role?",
                })
                self.assertEqual(result.status_code, 200)
                for expected in expected_parts:
                    self.assertIn(expected, result.json()["reply"])

        post.assert_not_called()

    @patch("accounts.views.chatbot_views.requests.post")
    def test_invalid_message_is_rejected_without_calling_ai_service(self, post):
        user = get_user_model().objects.create_user(
            username="invalid-chat-user",
            password="test-password",
        )
        AccountProfile.objects.create(user=user, role=AccountProfile.ROLE_DONOR)
        self.client.force_login(user)

        result = self.post_message({"message": " "})
        self.assertEqual(result.status_code, 400)
        post.assert_not_called()

    @override_settings(AI_SERVICE_API_KEY="")
    @patch("accounts.views.chatbot_views.requests.post")
    def test_missing_internal_key_fails_closed(self, post):
        user = get_user_model().objects.create_user(
            username="missing-key-chat-user",
            password="test-password",
        )
        AccountProfile.objects.create(user=user, role=AccountProfile.ROLE_DONOR)
        self.client.force_login(user)

        result = self.post_message({"message": "Explain gravity"})
        self.assertEqual(result.status_code, 200)
        self.assertTrue(result.json()["local"])
        self.assertIn("Make a Donation", result.json()["reply"])
        post.assert_not_called()

    @override_settings(CHATBOT_RATE_LIMIT_PER_MINUTE=1, CHATBOT_RATE_LIMIT_PER_DAY=10)
    @patch("accounts.views.chatbot_views.requests.post")
    def test_request_limit_stops_calls_before_reaching_ai_service(self, post):
        user = get_user_model().objects.create_user(
            username="rate-limit-chat-user",
            password="test-password",
        )
        AccountProfile.objects.create(user=user, role=AccountProfile.ROLE_DONOR)
        self.client.force_login(user)
        response = Mock(status_code=200)
        response.json.return_value = {"reply": "Sign in."}
        post.return_value = response

        first = self.post_message({"message": "Explain fractions"})
        second = self.post_message({"message": "Explain gravity"})

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 429)
        self.assertEqual(post.call_count, 1)

    @patch("accounts.views.chatbot_views.requests.post")
    def test_admin_risk_query_only_gives_navigation_without_private_records(self, post):
        admin = get_user_model().objects.create_superuser(
            username="risk-chat-admin",
            email="risk-chat-admin@example.com",
            password="test-password",
        )
        self.client.force_login(admin)
        today = timezone.localdate()
        child = Child.objects.create(
            child_id="CHAT-RISK-01",
            full_name="Chat Risk Test Child",
        )
        HealthRecord.objects.create(child=child, last_checkup=today)
        for days_ago in range(5):
            Attendance.objects.create(
                child=child,
                date=today - timedelta(days=days_ago),
                status="present",
            )

        response = self.post_message({
            "message": f"What is the risk score for child {child.child_id}?",
            "history": [],
        })

        self.assertEqual(response.status_code, 200)
        self.assertIn("Child Risk Scoring", response.json()["reply"])
        self.assertNotIn(child.child_id, response.json()["reply"])
        self.assertNotIn(child.full_name, response.json()["reply"])
        self.assertNotIn("0/100", response.json()["reply"])
        post.assert_not_called()

    @patch("accounts.views.chatbot_views.requests.post")
    def test_donor_cannot_use_chatbot_to_read_child_risk_scores(self, post):
        donor = get_user_model().objects.create_user(
            username="risk-chat-donor",
            password="test-password",
        )
        AccountProfile.objects.create(user=donor, role=AccountProfile.ROLE_DONOR)
        self.client.force_login(donor)

        response = self.post_message({
            "message": "Risk score for child PRIVATE01",
            "history": [],
        })

        self.assertEqual(response.status_code, 200)
        self.assertIn("aren't available in the donor portal", response.json()["reply"])
        self.assertNotIn("PRIVATE01", response.json()["reply"])
        post.assert_not_called()

    @patch("accounts.views.chatbot_views.requests.post")
    def test_assigned_caretaker_can_query_locally_without_sending_data_to_ai(self, post):
        caretaker_user = get_user_model().objects.create_user(
            username="risk-chat-caretaker",
            password="test-password",
        )
        AccountProfile.objects.create(
            user=caretaker_user,
            role=AccountProfile.ROLE_STAFF,
        )
        caretaker = StaffMember.objects.create(
            user=caretaker_user,
            staff_id="RISK-CARE-01",
            position="Care Taker",
            department="Child Care",
        )
        child = Child.objects.create(
            child_id="CHAT-ASSIGNED-01",
            full_name="Assigned Chat Risk Child",
        )
        child.caretakers.add(caretaker)
        self.client.force_login(caretaker_user)

        response = self.post_message({
            "message": f"Risk score for child {child.child_id}",
            "history": [],
        })

        self.assertEqual(response.status_code, 200)
        self.assertIn("outside the sections available to your staff position", response.json()["reply"])
        post.assert_not_called()

    @patch("accounts.views.chatbot_views.requests.post")
    def test_unassigned_caretaker_cannot_query_a_child_risk_assessment(self, post):
        caretaker_user = get_user_model().objects.create_user(
            username="unassigned-risk-caretaker",
            password="test-password",
        )
        AccountProfile.objects.create(
            user=caretaker_user,
            role=AccountProfile.ROLE_STAFF,
        )
        StaffMember.objects.create(
            user=caretaker_user,
            staff_id="RISK-CARE-02",
            position="Care Taker",
            department="Child Care",
        )
        Child.objects.create(
            child_id="CHAT-PRIVATE-02",
            full_name="Private Chat Risk Child",
        )
        self.client.force_login(caretaker_user)

        response = self.post_message({
            "message": "Risk score for child CHAT-PRIVATE-02",
            "history": [],
        })

        self.assertEqual(response.status_code, 200)
        self.assertIn("outside the sections available to your staff position", response.json()["reply"])
        self.assertNotIn("CHAT-PRIVATE-02", response.json()["reply"])
        post.assert_not_called()
