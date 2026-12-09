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
