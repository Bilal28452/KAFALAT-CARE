"""Small role-scoped answers for staff portal workflows when they need no AI."""
import re

from accounts.models import AccountProfile


def _staff_context(request):
    if not request.user.is_authenticated:
        return None, None
    profile = AccountProfile.objects.filter(user=request.user).only("role").first()
    if not profile or profile.role != AccountProfile.ROLE_STAFF:
        return None, None
    from staff_management.access import get_active_staff_member, is_caretaker, is_doctor, is_teacher

    staff = get_active_staff_member(request.user)
    if is_teacher(staff):
        return staff, "teacher"
    if is_doctor(staff):
        return staff, "doctor"
    if is_caretaker(staff):
        return staff, "caretaker"
    return None, "staff"


def staff_portal_help_reply(request, message, fallback=False):
    """Answer common staff navigation questions without relying on Gemini."""
    _staff, staff_kind = _staff_context(request)
    if not staff_kind:
        return None

    text = message.casefold()
    roman_urdu = bool(re.search(r"\b(kahan|kaise|kaisay|kese|kesy|kesay|kya|meri|mere|mujhe|karun|karon|hai|hain|ka|ki|ke|ko)\b", text))
    menus = {
        "teacher": "My Dashboard, My Students, Attendance, Results, My Salary, Leave Requests, and Contact Admin",
        "doctor": "My Dashboard, My Patients, Care Incidents, My Salary, Leave Requests, and Contact Admin",
        "caretaker": "My Dashboard, My Children, Health Tracking, Education Tracking, Incident Reports, Child Messages, Daily Care, My Salary, Leave Requests, and Contact Admin",
    }
    if staff_kind == "staff":
        return "Only active teacher, doctor, and caretaker accounts can use staff record help."

    def response(english, roman):
        return roman if roman_urdu else english

    if re.search(r"\b(hello|hi|salam|assalam|help|assistant|chatbot|can you help|what can you do)\b", text):
        return response(
            f"I can help with your staff portal. Your available sections are {menus[staff_kind]}. Which task do you need help with?",
            f"Main aapke staff portal mein madad kar sakta hoon. Aapke sections: {menus[staff_kind]}. Kis kaam mein madad chahiye?",
        )
    if re.search(r"\b(dashboard|home|start page)\b", text):
        return response(
            "Open My Dashboard from your staff portal menu. It shows the work available for your assigned position.",
            "Apne staff portal menu se My Dashboard kholen. Yahan aapko apni position ke mutabiq kaam nazar aayega.",
        )
    if re.search(r"\b(salary|payroll|pay slip|payslip|leave|vacation|chhutti)\b", text):
        return response(
            "Open My Salary to review payroll information, or Leave Requests to submit and follow up on leave.",
            "Salary ke liye My Salary kholen. Chhutti submit karne ya status dekhne ke liye Leave Requests kholen.",
        )
    if re.search(r"\b(ticket|support|contact admin|complaint|issue|problem)\b", text):
        return response(
            "Open Contact Admin, choose New Ticket to ask for help, or My Tickets to follow up on an existing request.",
            "Contact Admin kholen. Madad ke liye New Ticket chunein, ya purani request ke liye My Tickets dekhein.",
        )
    if re.search(r"\b(attendance|hazri|present|absent)\b", text):
        if staff_kind == "teacher":
            return response("Open Attendance, select a date, and record attendance for your assigned students.", "Attendance kholen, date chunein, aur apne assigned students ki hazri record karein.")
        return response("Attendance for students is available to teachers in the Attendance section.", "Students ki attendance teachers ke liye Attendance section mein available hai.")
    if re.search(r"\b(result|results|marks|grade|exam|education|class|school)\b", text):
        if staff_kind == "teacher":
            return response("Open Results to review your recorded student results, or My Students to view your assigned students.", "Student results ke liye Results kholen; assigned students dekhne ke liye My Students kholen.")
        if staff_kind == "caretaker":
            return response("Open Education Tracking to see education information for children assigned to your care.", "Apni dekh-bhaal ke assigned bachon ki taleemi maloomat ke liye Education Tracking kholen.")
        return response("Education results are available in teacher and caretaker workspaces, not the doctor workspace.", "Education results teacher aur caretaker portals mein milte hain, doctor portal mein nahi.")
    if re.search(r"\b(health|medical|patients?|doctor|checkup|check-up|medicine|sehat|sihat)\b", text):
        if staff_kind == "doctor":
            return response("Open My Patients to review health records for patients assigned to you.", "Apne assigned patients ke health records ke liye My Patients kholen.")
        if staff_kind == "caretaker":
            return response("Open Health Tracking to view health updates for children assigned to your care.", "Apni dekh-bhaal ke assigned bachon ki health updates ke liye Health Tracking kholen.")
        return response("Health records are available to doctors and caretakers for children assigned to them.", "Health records doctors aur caretakers ko unke assigned bachon ke liye milte hain.")
    if re.search(r"\b(incidents?|injury|safety|care report)\b", text):
        if staff_kind == "doctor":
            return response("Open Care Incidents to review incidents assigned to you.", "Apne assigned incidents dekhne ke liye Care Incidents kholen.")
        if staff_kind == "caretaker":
            return response("Open Incident Reports to review reports for children assigned to your care.", "Apni dekh-bhaal ke assigned bachon ki reports ke liye Incident Reports kholen.")
        return response("Incident reports are available to doctors and caretakers in their assigned workspaces.", "Incident reports doctors aur caretakers ko unke assigned workspace mein milti hain.")
    if re.search(r"\b(meals?|food|diet|nutrition|khana)\b", text):
        if staff_kind == "caretaker":
            return response("Open Daily Care to record or review meals for children assigned to your care.", "Assigned bachon ke meals record ya dekhne ke liye Daily Care kholen.")
        return response("Meal logging is available to caretakers in Daily Care.", "Meals record karne ke liye caretakers Daily Care use karte hain.")
    if re.search(r"\b(message|messages|chat|guardian|parent)\b", text) and staff_kind == "caretaker":
        return response("Open Child Messages to view messages for children assigned to your care.", "Apne assigned bachon ke messages ke liye Child Messages kholen.")
    if re.search(r"\b(children|child|students?)\b", text):
        my_group = {"teacher": "My Students", "doctor": "My Patients", "caretaker": "My Children"}[staff_kind]
        return response(
            f"Open {my_group} to see children assigned to your position. The chatbot can guide you, but it does not display their records.",
            f"Apni position ke assigned bachay dekhne ke liye {my_group} kholen. Chatbot sirf raasta batata hai, unke records nahi dikhata.",
        )

    if fallback or re.search(r"\b(how|where|steps|process|kahan|kaise|kesy|kese|kya|portal|menu)\b", text):
        return response(
            f"I can guide you through your staff portal: {menus[staff_kind]}. Tell me which section or task you mean.",
            f"Main aapke staff portal ke in sections mein guide kar sakta hoon: {menus[staff_kind]}. Section ya kaam ka naam batayein.",
        )
    return None
