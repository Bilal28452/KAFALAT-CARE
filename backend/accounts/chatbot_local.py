"""Small role-scoped answers for staff portal workflows when they need no AI."""
import re

from accounts.models import AccountProfile


ROLE_FUNCTIONALITY = {
    "admin": (
        "Admin portal capabilities: manage the Overview dashboard and organization-wide statistics; add, edit, view and manage child profiles and sponsorship information; "
        "review health and education workflows, education records, courses, teachers, attendance, results, class overview and progress monitoring; "
        "manage staff profiles, attendance, salary and payroll, leave requests, staff coverage and care incident alerts; manage meal schedules, daily logs and reports; "
        "manage sponsorship requests and assignments, donations and payment history, support tickets, reports and AI tools, user accounts and audit logs; "
        "view profiles and change account password. The chatbot explains these functions but cannot create records or approve actions."
    ),
    "staff": (
        "Staff access is position-based. Teachers can view My Dashboard and My Students, record or review attendance, create/update student results, review My Salary, submit and follow Leave Requests, use Contact Admin and view their employee card. "
        "Doctors can view My Dashboard and My Patients, review assigned health records and care incidents, record/update allowed health information, review My Salary, submit Leave Requests and contact administration. "
        "Caretakers can view My Dashboard and My Children, track assigned children's education and health, manage daily care and meal logs, create or review incident reports and care messages, review My Salary and Leave Requests, and contact administration. "
        "These actions are limited to assigned work and active staff permissions."
    ),
    "sponsor": (
        "Sponsor portal capabilities: view Overview; submit or track a sponsorship request; review sponsorship status and one sponsorship at a time; make monthly due payments and one-time Additional Support contributions; "
        "view assigned-child Health Tracking, Education Tracking, Meal Tracking and Child Reports after the required first payment is verified; message the assigned care team/caretaker; review Profile and Change Password; submit and follow support tickets through Contact Admin; and logout. "
        "Private child values and personal transactions are only shown inside authorized portal pages, not by chat."
    ),
    "donor": (
        "Donor portal capabilities: view Overview and impact information; make a general donation and choose allocation; review My Donations and receipts after payment confirmation; view personal profile and change password; submit/follow support tickets through Contact Admin; and logout. "
        "Private child and care information is not available to a donor account."
    ),
    "child": (
        "Child/Student portal capabilities: view Dashboard; use My Class, My Results and My Attendance for education; use Health Summary and Check-up History for personal health information; use Meal History and Dietary Notes; "
        "view My Profile and Change Password; use learning quizzes and progress; view notifications/messages available to the student account; and logout. "
        "The chatbot may explain these functions but should not reveal actual private records here."
    ),
}


def role_functionality_reply(request, role, message):
    """Describe all capabilities available to the current role without exposing records or performing actions."""
    text = message.casefold()
    capability_request = bool(re.search(
        r"\b(functionality|functionalities|capabilit\w*|feature\w*|responsibilities|duties|"
        r"what are (all|my)|what.*my.*role|which.*functions?|"
        r"kya.*kar.*sakta|kya.*kaam|tamam.*kaam|pur(a|e).*kaam|role|position)\b",
        text,
    ))
    if not capability_request:
        return None
    named_role_request = bool(re.search(
        r"\b(admin|teacher|doctor|caretaker|staff|sponsor|donor|student|child|"
        r"bach(a|ay|on)|ustad)\b",
        text,
    ))
    if named_role_request:
        return None

    return ROLE_FUNCTIONALITY.get(role)


def public_organization_reply(message):
    """Return only aggregate, visitor-safe information about the organization."""
    text = message.casefold()
    roman_urdu = bool(re.search(
        r"\b(kya|kya|kam|kaam|bata|batao|bataye|batayen|mujhe|ma|kahan|kis|kaun|kitna|kitni|farq|"
        r"donation|donor|sponsor|portal|login|signup|register|audit)\b",
        text,
    ))

    if re.search(r"\b(minimum|min|kam.?se.?kam|kitna|how much|donat)\b", text):
        if re.search(r"\bdonation|donat|dana|dena|amount\b", text):
            if roman_urdu:
                return "Online donation ke liye minimum amount PKR 100 hai. Aam/general donation dene ke liye home page par “Make a Donation” ya login section mein Donor Portal chunein, phir register/login karke donation form bharen. Exact allocation aur payment status account ke authorized donor portal mein milega."
            return "The minimum online donation amount is PKR 100. To make a general donation, choose “Make a Donation” or open the Donor Portal from the home page, then register or sign in and complete the donation form. Allocation and payment status are available after sign-in in the donor portal."

    if re.search(r"\b(donation|donate|donor|dana|dena|chaho|karna|make a donation)\b", text):
        if not re.search(r"\bfark|farq|difference|vs\b", text):
            if roman_urdu:
                return "Aam/general donation dene ke liye home page par “Make a Donation” ya Donor Portal chunein. Naya account banane ke liye Donor registration use karein; existing donor login karein aur donation form bharkar secure payment poora karein. Online minimum donation PKR 100 hai. Private child allocation aur payment history login ke baad apne authorized Donor Portal mein milegi."
            return "To make a general donation, choose “Make a Donation” or open the Donor Portal on the home page. Create a donor account or sign in, complete the donation form, and continue to secure payment. The minimum online donation is PKR 100. Private child allocations and payment history are available only after sign-in in your authorized Donor Portal."

    if re.search(r"\b(portals?|dashboard|portals kitn|kitny portal|kitne portal|login section)\b", text):
        if roman_urdu:
            return "KafalatCare ke dedicated login portals hain: Admin, Staff, Sponsor, Donor aur Child/Student. Public visitor ke liye dashboard nahi hota; pehle apni registration ya login ke mutabiq relevant portal chunein."
        return "KafalatCare has dedicated login portals for Admin, Staff, Sponsor, Donor, and Child/Student roles. Visitors do not have a private dashboard; choose the role that matches your account or registration purpose."

    if re.search(r"\b(donor|donner|sponsor|sponsorship|donation)\b", text) and re.search(
        r"\b(farq|difference|kya kar|what can|how|kar sakta|karta|dana|dena|donat)\b",
        text,
    ):
        if re.search(r"\bfark|farq|difference|vs\b", text):
            if roman_urdu:
                return "Donor aam/general donation deta hai aur apni donation history, receipts aur impact dekh sakta hai. Sponsor ek/assigned bachy ki sponsorship aur monthly/extra support karta hai; sponsorship ke approved active hone aur payment verify hone ke baad sponsor ko available progress pages milte hain."
            return "A donor makes a general donation and can review donation history, available receipts, and impact. A sponsor supports an assigned child through sponsorship and monthly/additional support; after approval and payment verification, available child progress pages become accessible."
        if re.search(r"\bdonor|donner\b", text):
            if roman_urdu:
                return "Donor portal aam donation, apni donation history, available receipts aur impact summary ke liye hota hai. Donor login ya signup karke donation aur account information manage kar sakta hai. Bachon ki private health, education ya personal records donor ko chat mein nahi milti."
            return "The Donor Portal is for making general donations and reviewing the donor’s own donation history, available receipts, and impact summary. Donors can register or sign in to manage these features. Private child health, education, and personal records are not shown to visitors or in this public chat."
        if roman_urdu:
            return "Sponsor portal ek active sponsorship, monthly payments ya Additional Support, aur approved/available child progress pages ke liye hota hai. Request shuru karne ke liye sponsor signup karein; final approval aur payment verification ke baad relevant access activate hota hai."
        return "The Sponsor Portal is for an active sponsorship, monthly payments or Additional Support, and approved child progress pages. Start by choosing Sponsor a Child, then complete registration and the sponsorship request."

    if re.search(r"\b(audit|logs?|private|personal|health|education|child details|bacha)\b", text):
        if roman_urdu:
            return "Audit logs, child health/education, personal records aur account-specific details private organization information hain. Ye public chatbot mein available nahi hoti. Aise data ko login kiye hue authorized role aur portal ke approved section mein dekhna hota hai."
        return "Audit logs, child health and education records, personal information, and account-specific details are private. They are not available in this public chatbot. Signed-in users can access only the sections permitted by their approved role."

    if re.search(r"\b(dashboard|where.*find.*dashboard|dashboard kahan)\b", text):
        if roman_urdu:
            return "Public page par private dashboard available nahi hai. Apne role ke mutabiq login karke Admin, Staff, Sponsor, Donor ya Child dashboard kholen; login ke baad wahi portal assistant role-specific guidance dega."
        return "This public page has no private dashboard. Sign in using the portal that matches your role—Admin, Staff, Sponsor, Donor, or Child—and open the dashboard shown in that workspace."

    public_terms = re.search(
        r"\b(organization|organisation|orphans?|children|bach|monthly|kharcha|akhrajat|"
        r"expenses?|budget|donation|support|sponsor|work|kaam|karta|karte|karti|"
        r"kafalatcare|about|information|maloomat|estimate|estimate)\b",
        text,
    )
    if not public_terms:
        return None

    from django.db.models import Sum
    from children.models import Child

    child_count = Child.objects.count()
    support_total = Child.objects.aggregate(total=Sum("monthly_support_need"))["total"] or 0
    monthly_estimate = int(support_total)
    if re.search(r"[\u0600-\u06ff]", text):
        return (
            f"KafalatCare بچوں کی دیکھ بھال، تعلیم، صحت، غذائی ضروریات، سپانسر شپ اور "
            f"منتظمی خدمات کے لیے ایک ڈیجیٹل یتیم خانہ/بچوں کی نگہداشت مینجمنٹ پلیٹ فارم ہے۔ "
            f"موجودہ ریکارڈ کے مطابق {child_count} بچے درج ہیں اور محفوظ ماہانہ سپورٹ کی ضروریات "
            f"تقریباً PKR {monthly_estimate:,} کا تخمینہ دیتی ہیں۔ یہ صرف recorded child support estimate ہے؛ "
            "عملی ملازمین، املاک اور دیگر انتظامی اخراجات شامل نہیں، اس لیے حتمی ماہانہ بجٹ نہیں۔"
        )
    return (
        f"KafalatCare is a digital orphanage and child-care management platform for health, "
        f"education, meals, sponsorships, donations, and staff operations. "
        f"Our current records include {child_count} children, and the estimated monthly child-support "
        f"need is approximately PKR {monthly_estimate:,}. This is an estimate from saved support needs; "
        "staff salaries, facilities, utilities, and other operating costs may increase the actual budget."
    )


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


def sponsor_dashboard_help_reply(role, message):
    """Give sponsors deterministic guidance to their own dashboard."""
    if role != AccountProfile.ROLE_SPONSOR:
        return None

    text = message.casefold()
    if not re.search(r"\b(dashboard|home|overview|start page)\b", text):
        return None

    roman_urdu = bool(
        re.search(
            r"\b(kha|kahan|kaise|kaisay|kese|kesy|kesay|kya|dekho|dekhun|"
            r"dekhna|meri|mere|mujhe|karun|karon|hai|hain|ka|ki|ke|ko)\b",
            text,
        )
    )
    if roman_urdu:
        return "Apne Sponsor Portal ke sidebar mein Overview par click karein; yahi aapka sponsor dashboard hai."
    return "In your sponsor sidebar, select Overview. That is your sponsor dashboard."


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


def sponsor_portal_help_reply(request, message):
    """Give precise, navigation-only help for common sponsor tasks."""
    if not request.user.is_authenticated:
        return None
    profile = AccountProfile.objects.filter(user=request.user).only("role").first()
    if not profile or profile.role != AccountProfile.ROLE_SPONSOR:
        return None

    text = message.casefold()
    roman_urdu = bool(re.search(
        r"\b(kahan|kaise|kaisay|kese|kesy|kya|ka|ki|ke|ko|mujhe|meri|mera|"
        r"hai|hain|chahiye|karun|karon|batao|bataein|paisay|qist|adaigi)\b",
        text,
    ))

    def response(english, roman):
        return roman if roman_urdu else english

    if re.search(r"\b(dashboard|overview|home|start page)\b", text):
        return response(
            "Open Overview in the sponsor sidebar. It is your sponsor dashboard.",
            "Sponsor sidebar mein Overview kholen. Yehi aapka sponsor dashboard hai.",
        )
    if re.search(r"\b(payment|pay|installment|instalment|monthly|safepay|qist|adaigi|paisay|receipt|donation|donate|contribution|contribute)\b", text):
        return response(
            "Open Payments, then Monthly Payments. You can review due dates and payment history there. A due installment is paid through secure checkout; future monthly installments are not charged automatically. For one-time child-needs contributions, choose Payments, then Additional Support. I can’t see or confirm your personal payment status in chat.",
            "Payments kholen, phir Monthly Payments. Wahan due dates aur payment history dekhein. Due qist secure checkout se pay hoti hai; agli mahino ki qist khud-ba-khud charge nahi hoti. Bachay ki kisi khaas zaroorat ke liye one-time contribution dena ho to Payments mein Additional Support kholen. Main chat mein aapki payment status nahi dekh sakta.",
        )
    if re.search(r"\b(additional support|extra support|child needs|one.?time|zaroorat|madad den|extra paisay)\b", text):
        return response(
            "Open Payments in the sponsor sidebar, then choose Additional Support to make or review a one-time child-needs contribution. I can’t see your personal transaction details in chat.",
            "Sponsor sidebar mein Payments, phir Additional Support kholen. Yahan bachay ki khaas zaroorat ke liye one-time contribution dekh ya kar sakte hain. Main chat mein transaction details nahi dekh sakta.",
        )
    if re.search(r"\b(health|medical|education|school|meal|food|progress|tracking|sehat|taleem|khana)\b", text):
        return response(
            "Open My Sponsorships and select the child linked to your active sponsorship. Use Health Tracking, Education Tracking, or Meal Tracking in the sidebar. These pages are available after the first sponsorship payment is verified. I can’t display private child details in chat.",
            "My Sponsorships khol kar apni active sponsorship wala bacha chunein. Sidebar mein Health Tracking, Education Tracking, ya Meal Tracking kholen. Ye pages pehli sponsorship payment verify hone ke baad milte hain. Main bachay ki private details chat mein nahi dikhata.",
        )
    if re.search(r"\b(sponsorship|sponsor|sponsored child|my child|bacha|bachay|bachon)\b", text):
        return response(
            "Open My Sponsorships to review a request or sponsorship status. If you want to request a sponsorship, choose Request Sponsorship from Overview or My Sponsorships. Once it is active and the first payment is verified, open the child there to access available tracking pages. I can’t confirm your personal status in chat.",
            "Request ya sponsorship status ke liye My Sponsorships kholen. Nayi sponsorship request deni ho to Overview ya My Sponsorships mein Request Sponsorship chunein. Sponsorship active hone aur pehli payment verify hone ke baad, My Sponsorships se bachay ka profile aur available tracking pages khol sakte hain. Main chat mein aapka personal status confirm nahi kar sakta.",
        )
    if re.search(r"\b(message|messages|caretaker|care team|doctor|staff|rabta|paigham|baat kar)\b", text):
        return response(
            "Open Care Team Messages in the sponsor sidebar. To message the caretaker for your sponsored child, open the child’s profile and use Message Caretaker. If no caretaker is available, use Contact Admin.",
            "Sponsor sidebar mein Care Team Messages kholen. Apne sponsored bachay ke caretaker ko message karne ke liye bachay ka profile khol kar Message Caretaker chunein. Agar caretaker available na ho to Contact Admin use karein.",
        )
    if re.search(r"\b(help|support|ticket|contact admin|problem|issue|madad|masla)\b", text):
        return response(
            "Open Contact Admin in the sponsor sidebar, then choose New Ticket. Use My Tickets to follow up on your request.",
            "Sponsor sidebar mein Contact Admin kholen, phir New Ticket chunein. Apni request ka jawab dekhne ke liye My Tickets kholen.",
        )
    if re.search(r"\b(profile|password|account|login|sign.?out|logout)\b", text):
        return response(
            "Choose Profile from the sponsor sidebar to update your details. Change Password is available from your profile area. Use Logout in the sidebar to sign out.",
            "Apni details badalne ke liye sponsor sidebar mein Profile kholen. Password badalne ka option profile mein hai. Sign out ke liye sidebar mein Logout chunein.",
        )
    return None


def child_portal_help_reply(request, message):
    """Give clear, navigation-only answers for student portal questions."""
    if not request.user.is_authenticated:
        return None
    profile = AccountProfile.objects.filter(user=request.user).only("role").first()
    if not profile or profile.role != AccountProfile.ROLE_CHILD:
        return None

    text = message.casefold()
    roman_urdu = bool(
        re.search(r"[\u0600-\u06ff]", text)
        or re.search(
            r"\b(kahan|kaise|kaisay|kese|kesy|kasy|kesay|kya|ka|ki|ke|ko|mujhe|mera|meri|"
            r"hai|hain|batao|bataein|kholo|dekhun|karun|seekh\w*|sakt\w*|hou|hoon|hun)\b",
            text,
        )
    )

    def response(english, roman):
        return roman if roman_urdu else english

    if re.search(r"\b(ma|i am|i'm|main)\b.{0,20}\b(student|bacha|bachi|child|pupil)\b", text):
        return response(
            "Yes, this account is identified as a Child/Student Portal account. You can use Dashboard, Education, Health, Meals, My Profile, Change Password, and learning quizzes.",
            "Haan, ye account Child/Student Portal account hai. Aap Dashboard, Education, Health, Meals, My Profile, Change Password aur learning quizzes use kar sakte hain.",
        )

    if re.search(r"^(h|hi|hii|hellow|hello|hey|salam|assalam|aoa)[.!?]*$", text):
        return response(
            "Hello! I can help with Dashboard, Education, Health, Meals, your own result pages, or school subject questions.",
            "Assalam-o-Alaikum! Main Dashboard, Education, Health, Meals, apni result pages, ya school subject ke sawal mein madad kar sakta hoon.",
        )

    if re.search(r"\b(teacher|ustad|ustaad|sir|ma'am|mam)\b.*\b(name|kon|kaun|hai|ha|ka)\b|\b(name|kon|kaun)\b.*\b(teacher|ustad|ustaad|sir)\b", text):
        from children.models import Child
        child = Child.objects.select_related("education_record", "education_record__class_teacher__user").filter(portal_user=request.user).first()
        record = getattr(child, "education_record", None) if child else None
        teacher = record.class_teacher if record else None
        if teacher:
            name = teacher.full_name
            return response(
                f"Your assigned class teacher is {name}. You can open Education, then My Class, to review your class information.",
                f"Aapke assigned class teacher ka naam {name} hai. Apni class ki maloomat ke liye Education mein My Class kholen.",
            )
        return response(
            "No class teacher is currently assigned to your education record. You can open Education, then My Class, or contact administration.",
            "Abhi aapke education record mein koi class teacher assigned nahi hai. Education mein My Class kholen ya administration se rabta karein.",
        )

    if re.search(r"\b(doctor|physician|medical doctor)\b.*\b(name|kon|kaun|hai|ha|ka)\b|\b(name|kon|kaun)\b.*\b(doctor|physician)\b", text):
        from children.models import Child
        child = Child.objects.select_related("primary_doctor__user").prefetch_related("doctors__user").filter(portal_user=request.user).first()
        doctors = []
        if child:
            if child.primary_doctor:
                doctors.append(child.primary_doctor)
            doctors.extend(child.doctors.exclude(pk__in=[item.pk for item in doctors]).all())
        names = [doctor.full_name for doctor in doctors if doctor.full_name]
        if names:
            if len(names) == 1:
                result = f"Your assigned doctor is {names[0]}."
                roman = f"Aapke assigned doctor ka naam {names[0]} hai."
            else:
                result = "Your assigned doctors are " + ", ".join(names) + "."
                roman = "Aapke assigned doctors hain " + ", ".join(names) + "."
            return response(result, roman)
        return response(
            "No doctor is currently assigned to your child account. Open Health to review your health summary or contact administration.",
            "Abhi aapke child account ke liye koi doctor assigned nahi hai. Health mein Health Summary kholen ya administration se rabta karein.",
        )

    if re.search(r"\b(dashboard|home|overview|start page)\b", text):
        return response(
            "Choose Dashboard at the top of the Child Portal sidebar. It shows your learning, attendance, and meal summaries.",
            "Child Portal ke sidebar mein sab se upar Dashboard chunein. Wahan learning, attendance aur meals ka khulasa milega.",
        )
    if re.search(r"\b(attendance|hazri|present|absent)\b", text):
        return response(
            "In the Child Portal sidebar, open Education, then My Attendance.",
            "Child Portal ke sidebar mein Education kholen, phir My Attendance chunein.",
        )
    if re.search(r"\b(result|results|marks|grade|exam|class|school|education|taleem)\b", text):
        if re.search(r"\b(class|school|my class|classroom)\b", text):
            page = "My Class"
        elif re.search(r"\b(attendance|hazri)\b", text):
            page = "My Attendance"
        else:
            page = "My Results"
        return response(
            f"In the Child Portal sidebar, open Education, then {page}. I can’t display your private school records in chat.",
            f"Child Portal ke sidebar mein Education kholen, phir {page} chunein. Main aapke private school records chat mein nahi dikha sakta.",
        )
    if re.search(r"\b(math|maths|mathematics|riyazi|hisab)\b", text):
        return response(
            "You can build math skills step by step: practise one topic at a time, write every step, and check mistakes instead of memorizing answers. Start with the basics, then move to fractions and algebra. Try 15–20 minutes of practice a day. Send me a specific problem or topic and I can explain how to work through it.",
            "Math behtar karne ke liye ek waqt mein ek topic seekhein, har step likh kar practice karein, aur ghaltiyon ko samjhein—sirf jawab yaad na karein. Basics se shuru karke fractions aur phir algebra ki taraf barhein. Roz 15–20 minute practice karein. Apna math ka sawal ya topic bhejein, main usay steps mein samjha dunga.",
        )
    if re.search(r"\b(health|medical|check.?up|medicine|sehat|sihat)\b", text):
        page = "Check-up History" if re.search(r"check.?up|history", text) else "Health Summary"
        return response(
            f"In the Child Portal sidebar, open Health, then {page}. I can’t display private health records in chat.",
            f"Child Portal ke sidebar mein Health kholen, phir {page} chunein. Main private health records chat mein nahi dikha sakta.",
        )
    if re.search(r"\b(meal|meals|food|diet|nutrition|khana)\b", text):
        page = "Dietary Notes" if re.search(r"diet|allerg", text) else "Meal History"
        return response(
            f"In the Child Portal sidebar, open Meals, then {page}.",
            f"Child Portal ke sidebar mein Meals kholen, phir {page} chunein.",
        )
    if re.search(r"\b(profile|password|account|login|sign.?out|logout)\b", text):
        page = "Change Password" if re.search(r"password", text) else "My Profile"
        return response(
            f"Choose {page} in the Child Portal sidebar. Use Logout there when you want to sign out.",
            f"Child Portal ke sidebar mein {page} chunein. Sign out karne ke liye Logout dabayein.",
        )
    if re.search(r"\b(hello\w*|helo\w*|hii*|hey\w*|salam\w*|assalam\w*|aoa|help|assistant|chatbot|can you help|what can you do)\b", text):
        return response(
            "I can help you find pages in your Child Portal or answer school subject questions. Choose Dashboard, Education, Health, or Meals from the sidebar, or ask me a subject question.",
            "Main Child Portal ke pages dhoondhne ya school ke sawalon mein madad kar sakta hoon. Sidebar se Dashboard, Education, Health, ya Meals chunein, ya apna subject ka sawal poochein.",
        )
    return None


ROLE_CAPABILITIES = {
    "admin": (
        "Admin can oversee Children, Health, Education, Staff, Meals, Sponsorships, Donations, Payment History, Support Inbox, Reports, AI Tools, Users, and Audit Logs.",
        "Admin Children, Health, Education, Staff, Meals, Sponsorships, Donations, Payment History, Support Inbox, Reports, AI Tools, Users aur Audit Logs manage ya review kar sakta hai.",
    ),
    "teacher": (
        "Teachers use My Dashboard, My Students, Attendance, and Results; they can record attendance and student results for their assigned classes. Their workspace also has My Salary, Leave Requests, and Contact Admin.",
        "Teacher My Dashboard, My Students, Attendance aur Results use karta hai; apni assigned class ki attendance aur results record kar sakta hai. Uske portal mein My Salary, Leave Requests aur Contact Admin bhi hain.",
    ),
    "doctor": (
        "Doctors use My Patients and Care Incidents for their assigned work. They can review assigned patients’ health information and incident reports. Their workspace also has My Dashboard, My Salary, Leave Requests, and Contact Admin.",
        "Doctor apne assigned patients ke liye My Patients aur Care Incidents use karta hai, aur unki health maloomat aur incident reports review kar sakta hai. Uske portal mein My Dashboard, My Salary, Leave Requests aur Contact Admin bhi hain.",
    ),
    "caretaker": (
        "Caretakers use My Children, Health Tracking, Education Tracking, Incident Reports, Child Messages, and Daily Care. They can record daily care and meals and follow updates for children assigned to them. Their workspace also has My Dashboard, My Salary, Leave Requests, and Contact Admin.",
        "Caretaker My Children, Health Tracking, Education Tracking, Incident Reports, Child Messages aur Daily Care use karta hai. Woh daily care aur meals record karta hai aur apne assigned bachon ki updates dekhta hai. Uske portal mein My Dashboard, My Salary, Leave Requests aur Contact Admin bhi hain.",
    ),
    "sponsor": (
        "Sponsors can follow a request in My Sponsorships, review Monthly Payments, make one-time contributions in Additional Support, view available child progress pages after the required payment is verified, use Care Team Messages, and manage Profile or Contact Admin requests.",
        "Sponsor apni sponsorship request aur monthly payments dekh sakta hai, Additional Support mein one-time contribution kar sakta hai, zaroori payment verify hone ke baad available child progress pages dekh sakta hai, care team ko message kar sakta hai aur profile/support requests manage kar sakta hai.",
    ),
    "donor": (
        "Donors can make donations, review My Donations, download available Receipts, view Impact, manage Profile, and use Contact Admin.",
        "Donor donation kar sakta hai, My Donations dekh sakta hai, available Receipts download kar sakta hai, Impact maloomat dekh sakta hai, profile manage aur madad ke liye admin se rabta kar sakta hai.",
    ),
    "student": (
        "Students can use Dashboard, Education (My Class, My Results, My Attendance), Health (Health Summary, Check-up History), Meals (Meal History, Dietary Notes), learning quizzes and progress, My Profile, and Change Password.",
        "Student Dashboard, My Class, My Results aur My Attendance use kar sakta hai; apni Health Summary, Check-up History, Meal History ya Dietary Notes dekh sakta hai; learning quiz de kar progress review aur profile/password manage kar sakta hai.",
    ),
    "public": (
        "Visitors can learn about KafalatCare, request a sponsor account, register as a donor, or sign in to an existing account. Private portal features require the matching approved account.",
        "Visitor KafalatCare ke bare mein maloomat le sakta hai, sponsor account ki request de sakta hai, donor ke taur par register ya existing account mein sign in kar sakta hai. Private portal features ke liye mutaliqa approved account chahiye.",
    ),
}


def role_capabilities_reply(request, role, message):
    """Summarize role capabilities without exposing private records or actions."""
    text = message.casefold()
    role_patterns = {
        "admin": r"\b(admins?|administrators?|admin kaam|admin work)\b",
        "staff": r"\b(staff|employees?)\b",
        "teacher": r"\b(teacher|teachers|ustad|ustaad)\b",
        "doctor": r"\b(doctor|doctors|physician)\b",
        "caretaker": r"\b(care ?takers?|care ?givers?)\b",
        "sponsor": r"\b(sponsor|sponsors|sponsorship)\b",
        "donor": r"\b(donor|donors|donation)\b",
        "student": r"\b(student|students|child|children|bacha|bachay|bachon)\b",
    }
    selected = [name for name, pattern in role_patterns.items() if re.search(pattern, text)]
    all_roles_request = bool(re.search(
        r"\b(all roles|all users|each user|every user|everyone|every role|"
        r"sab users|sab roles|sab ke|har role|har user)\b",
        text,
    ))
    explicit_capability = bool(re.search(
        r"\b(functionalit\w*|capabilit\w*|feature\w*|responsibilit\w*|"
        r"functions?|tasks?|options?|what can .* do|what does .* do|"
        r"can .* do what|what .* do|kya kya|kya .* kar sak|"
        r"kon kon se kaam|sab kaam)\b",
        text,
    ))
    explicit_self_question = bool(re.search(
        r"\b(what can i do|what is my role|my role|my capabilities|my function\w*|"
        r"what features are available to me|what do i have access to|"
        r"main kya kar sak\w*|mera role|meri functionality|mujhe kya kya)\b",
        text,
    ))
    specific_task = bool(re.search(
        r"\b(dashboard|overview|health|medical|education|school|attendance|"
        r"result|marks|meal|payment|receipt|sponsorship|donation|profile|"
        r"password|ticket|message|incident|risk|salary|leave|quiz|help|support|"
        r"problem|issue|where|how|steps|process)\b",
        text,
    ))
    if all_roles_request:
        selected = list(ROLE_CAPABILITIES)
    elif selected and not explicit_capability:
        return None
    elif not selected and not (
        (explicit_self_question or explicit_capability) and not specific_task
    ):
        return None

    if "staff" in selected:
        selected.remove("staff")
        selected.extend(["teacher", "doctor", "caretaker"])

    if all_roles_request:
        selected = list(ROLE_CAPABILITIES)
    elif not selected:
        if role == AccountProfile.ROLE_ADMIN:
            selected = ["admin"]
        elif role == AccountProfile.ROLE_STAFF:
            _staff, staff_kind = _staff_context(request)
            selected = [staff_kind] if staff_kind in {"teacher", "doctor", "caretaker"} else ["teacher", "doctor", "caretaker"]
        elif role == AccountProfile.ROLE_SPONSOR:
            selected = ["sponsor"]
        elif role == AccountProfile.ROLE_DONOR:
            selected = ["donor"]
        elif role == AccountProfile.ROLE_CHILD:
            selected = ["student"]
        else:
            selected = ["public"]

    roman_urdu = bool(
        re.search(r"[\u0600-\u06ff]", text)
        or re.search(r"\b(kya|kia|kon|konsay|kaam|kam|kar sak\w*|mera|meri|mujhe|hai|hain|batao|bataein|sakta|sakti|sakte|hou|hoon|hun)\b", text)
    )
    labels = {
        "admin": "Admin",
        "teacher": "Teacher",
        "doctor": "Doctor",
        "caretaker": "Caretaker",
        "sponsor": "Sponsor",
        "donor": "Donor",
        "student": "Student",
        "public": "Visitor",
    }
    details_index = 1 if roman_urdu else 0
    return " ".join(
        f"{labels[name]}: {ROLE_CAPABILITIES[name][details_index]}"
        for name in selected
    )


def offline_portal_reply(request, role, message):
    """Provide role-scoped portal directions when the external model is offline."""
    staff_reply = staff_portal_help_reply(request, message, fallback=True)
    if staff_reply is not None:
        return staff_reply
    sponsor_reply = sponsor_portal_help_reply(request, message)
    if sponsor_reply is not None:
        return sponsor_reply
    child_reply = child_portal_help_reply(request, message)
    if child_reply is not None:
        return child_reply
    capabilities_reply = role_capabilities_reply(request, role, message)
    if capabilities_reply is not None:
        return capabilities_reply

    text = message.casefold()
    roman_urdu = bool(re.search(r"\b(kahan|kaise|kaisay|kese|kesy|kya|meri|mere|mujhe|hai|hain|karun|karon)\b", text))

    if role == AccountProfile.ROLE_ADMIN:
        pages = "Overview, Children, Health, Education, Staff, Meals, Sponsorships, Donations, Payment History, Support Inbox, Reports, AI Tools, Users, and Audit Logs"
        if re.search(r"\b(dashboard|home|overview|start page)\b", text):
            en = "Open Overview in the admin sidebar. That is your dashboard."
            ur = "Admin sidebar mein Overview kholen. Yehi aapka dashboard hai."
        elif re.search(r"\b(help|support|ticket|problem|issue|madad)\b", text):
            en = "Open Support Inbox in the admin sidebar to review support requests. For help with your admin account or this system, contact your system administrator."
            ur = "Support requests ke liye admin sidebar mein Support Inbox kholen. Apne admin account ya system ki madad ke liye system administrator se rabta karein."
        else:
            if re.search(r"sponsor|donation|payment|receipt", text):
                page = "Sponsorships, Donations, or Payment History"
            elif re.search(r"staff|salary|leave|attendance", text):
                page = "Staff"
            elif re.search(r"health|medical|sehat", text):
                page = "Health"
            elif re.search(r"education|school|result|class", text):
                page = "Education"
            elif re.search(r"report|risk|ai", text):
                page = "Reports or AI Tools"
            else:
                page = pages
            en = f"Open {page} from the admin sidebar. I can guide you through portal pages, but private records must be reviewed in the portal."
            ur = f"Admin sidebar se {page} kholen. Main portal ke raaste mein madad kar sakta hoon; private records portal mein khud dekhein."
    elif role == AccountProfile.ROLE_SPONSOR:
        en = "Your sponsor portal has Overview, My Sponsorships, Payments, Health Tracking, Education Tracking, Meal Tracking, Care Team Messages, Profile, and Contact Admin. Tell me which task you need help with."
        ur = "Sponsor portal mein Overview, My Sponsorships, Payments, Health Tracking, Education Tracking, Meal Tracking, Care Team Messages, Profile, aur Contact Admin hain. Batayein kis kaam mein madad chahiye."
    elif role == AccountProfile.ROLE_DONOR:
        if re.search(r"history|receipt|payment|donat", text):
            en = "Open My Donations to review donation history or Receipts to find receipts for confirmed payments."
            ur = "Donation history ke liye My Donations aur confirmed payments ki receipts ke liye Receipts kholen."
        elif re.search(r"help|ticket|support|problem", text):
            en = "Open Contact Admin, then New Ticket. Use My Tickets to follow up."
            ur = "Madad ke liye Contact Admin, phir New Ticket kholen. Jawab dekhne ke liye My Tickets use karein."
        else:
            en = "Your donor portal includes Overview, My Donations, Receipts, Impact, Profile, and Contact Admin. To donate, choose Make a Donation."
            ur = "Donor portal mein Overview, My Donations, Receipts, Impact, Profile, aur Contact Admin hain. Donation ke liye Make a Donation chunein."
    elif role == AccountProfile.ROLE_CHILD:
        if re.search(r"health|medical|sehat|check.?up", text):
            en = "In your Child Portal, open Health, then Health Summary or Check-up History. I cannot display private records in chat."
            ur = "Child Portal mein Health kholen, phir Health Summary ya Check-up History. Main private records chat mein nahi dikhata."
        elif re.search(r"meal|food|diet|khana", text):
            en = "In your Child Portal, open Meals, then Meal History or Dietary Notes."
            ur = "Child Portal mein Meals kholen, phir Meal History ya Dietary Notes dekhein."
        else:
            en = "Your Child Portal has Education, Health, and Meals sections. Open Education for My Class, My Results, or My Attendance. I cannot show private records in chat."
            ur = "Child Portal mein Education, Health, aur Meals sections hain. My Class, My Results, ya My Attendance ke liye Education kholen. Main private records chat mein nahi dikhata."
    else:
        en = "For sponsorship, choose Sponsor a Child from the home page. For donations, choose Make a Donation. Sign in to access your own role-specific portal."
        ur = "Sponsorship ke liye home page par Sponsor a Child aur donation ke liye Make a Donation chunein. Apne portal ke liye sign in karein."

    return ur if roman_urdu else en
