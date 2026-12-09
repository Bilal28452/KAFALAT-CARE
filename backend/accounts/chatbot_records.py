"""Keep private portal records out of chatbot replies and provider prompts."""
import re

from accounts.models import AccountProfile


PRIVATE_DATA_TERMS = re.compile(
    r"\b(health|medical|sehat|sihat|hatlh|illness|diagnos\w*|medicin\w*|"
    r"vaccin\w*|allerg\w*|education|school|taleem|class|result|marks|grades?|"
    r"attendance|hazri|meal|khana|dietary|incident|risk|wellbeing|"
    r"donat\w*|contribut\w*|payment|receipt|sponsorship|sponsor|"
    r"salary|payroll|leave|staff|account|profile|name|address|phone|email|"
    r"cnic|guardian|parent|contact|personal|private|record|records|report|"
    r"reports|info|details|information|data|age|dob|birth|family|location|home|"
    r"live|lives|username|password|child|children|student|students|patient|"
    r"patients|doctor|teacher|sponsor|donor|bacha|bachay|bache|bachon|"
    r"tabiyat|sehat|sihat|taleem\w*|nateeja|hazri|khana|ilaj|dawa|"
    r"صحت|طبی|علاج|دوا|تعلیم|نتیجہ|حاضری|کھانا|"
    r"بچہ|بچوں|طالب|ادائیگی|عطیہ|اسپانسر|تنخواہ|شناخت|پتہ|فون|ای میل)",
    re.IGNORECASE,
)


def is_record_lookup(message):
    """Catch record and sensitive-area requests before AI proxying."""
    return bool(PRIVATE_DATA_TERMS.search(message))


def _role_and_staff_kind(request):
    if not request.user.is_authenticated:
        return "public", None
    profile = AccountProfile.objects.filter(user=request.user).only("role").first()
    if profile and profile.role in {
        AccountProfile.ROLE_ADMIN,
        AccountProfile.ROLE_DONOR,
        AccountProfile.ROLE_SPONSOR,
        AccountProfile.ROLE_STAFF,
        AccountProfile.ROLE_CHILD,
    }:
        role = profile.role
    elif request.user.is_superuser:
        role = AccountProfile.ROLE_ADMIN
    else:
        role = "public"
    if role != AccountProfile.ROLE_STAFF:
        return role, None

    from staff_management.access import (
        get_active_staff_member,
        is_caretaker,
        is_doctor,
        is_teacher,
    )

    staff_member = get_active_staff_member(request.user)
    if is_teacher(staff_member):
        return role, "teacher"
    if is_doctor(staff_member):
        return role, "doctor"
    if is_caretaker(staff_member):
        return role, "caretaker"
    return role, "staff"


def _record_area(message):
    text = message.casefold()
    areas = (
        ("health", r"health|medical|sehat|sihat|tabiyat|hatlh|illness|diagnos|medicin|vaccin|allerg|check.?up|ilaj|dawa|صحت|طبی|علاج|دوا"),
        ("education", r"education|school|taleem|result|nateeja|marks|grade|academic|class|exam|تعلیم|نتیجہ"),
        ("attendance", r"attendance|hazri|حاضری"),
        ("meals", r"meal|khana|diet|nutrition|کھانا"),
        ("incidents", r"incident|injury|safety|واقعہ"),
        ("risk", r"risk|wellbeing"),
        ("donations", r"donat|contribut|payment|receipt"),
        ("sponsorships", r"sponsor"),
        ("staff", r"salary|payroll|leave|staff"),
        ("account", r"account|profile|password"),
    )
    for name, pattern in areas:
        if re.search(pattern, text):
            return name
    return "records"


def _navigation_for(role, staff_kind, area):
    if role == "public":
        return (
            "Please sign in with your own account first. The assistant cannot show "
            "private records; after sign-in, use only the sections available to your role."
        )

    if role == AccountProfile.ROLE_ADMIN:
        pages = {
            "health": "Health, then select the child to open the health records.",
            "education": "Education or Children, then select the relevant education page.",
            "attendance": "Children or Education, then open the child's attendance page.",
            "meals": "Meals, then open the child's meal history or dietary notes.",
            "incidents": "Staff Management or Children, then open Care Incidents.",
            "risk": "AI & Monitoring Tools, then Child Risk Scoring.",
            "donations": "Donations or Payment History; use Reports for aggregate reports.",
            "sponsorships": "Sponsorships, then open the relevant sponsorship.",
            "staff": "Staff Management, then open the relevant staff page.",
            "account": "Users or your profile menu, depending on the account task.",
            "records": "Children, Health, Education, or Reports, depending on the record.",
        }
        return f"In the admin dashboard, open {pages[area]}"

    if role == AccountProfile.ROLE_STAFF:
        staff_pages = {
            "teacher": {"education": "Results or My Students", "attendance": "Attendance", "staff": "My Salary or Leave Requests"},
            "doctor": {"health": "My Patients", "incidents": "Care Incidents", "staff": "My Salary or Leave Requests"},
            "caretaker": {
                "health": "Health Tracking",
                "education": "Education Tracking",
                "attendance": "Education Tracking",
                "meals": "Daily Care",
                "incidents": "Incident Reports",
                "staff": "My Salary or Leave Requests",
            },
        }
        page = staff_pages.get(staff_kind, {}).get(area)
        if page:
            return f"In your staff portal, open {page} to review records available to your position and assignments."
        return "That information is outside the sections available to your staff position. Contact Admin if you think your access should change."

    if role == AccountProfile.ROLE_SPONSOR:
        if area in {"health", "education", "attendance", "meals", "incidents", "records"}:
            return (
                "I can't display a child's private details in chat. In your sponsor portal, "
                "open My Sponsorships, choose the child linked to your active sponsorship, "
                "then use the available tracking pages."
            )
        if area == "donations":
            return "I can't display payment details in chat. Open Payments in your sponsor portal to review your own payment history."
        return "That information is outside the sponsor portal. I can guide you through My Sponsorships, Payments, Profile, or Contact Admin."

    if role == AccountProfile.ROLE_DONOR:
        if area == "donations":
            return "I can't display donation or receipt details in chat. To make a donation, choose Make a Donation; to review your own records, open My Donations or Receipts."
        if area in {"health", "education", "attendance", "meals", "incidents", "risk", "records"}:
            return "Child and care records aren't available in the donor portal. I can guide you through My Donations, Receipts, Impact, or Contact Admin."
        return "That information is outside the donor portal. I can guide you through My Donations, Receipts, Impact, Profile, or Contact Admin."

    if role == AccountProfile.ROLE_CHILD:
        if area == "health":
            return "I can't display health details in chat. To review your own information, open Health, then Health Summary or Check-up History in your Child Portal."
        if area in {"education", "attendance"}:
            return "I can't display school details in chat. In your Child Portal, open Education, then My Results, My Attendance, or My Class."
        if area == "meals":
            return "I can't display meal details in chat. In your Child Portal, open Meals, then Meal History or Dietary Notes."
        return "That information is outside the child portal. I can guide you through your own Education, Health, Meals, or Profile pages."

    return "I can't provide private portal records in chat. Sign in to your own account and use the sections available to your role."


def _roman_urdu_navigation(role, staff_kind, area):
    if role == "public":
        return "Private records chat mein nahi dikhaye ja sakte. Apne account se sign in karein; phir sirf apne role ke portal sections dekhein."
    if role == AccountProfile.ROLE_ADMIN:
        page = {
            "health": "Health",
            "education": "Education ya Children",
            "attendance": "Children ya Education",
            "meals": "Meals",
            "incidents": "Staff Management ya Children mein Care Incidents",
            "risk": "AI & Monitoring Tools mein Child Risk Scoring",
            "donations": "Donations ya Payment History; summary ke liye Reports",
            "sponsorships": "Sponsorships",
            "staff": "Staff Management",
            "account": "Users ya apna profile menu",
            "records": "Children, Health, Education, ya Reports",
        }[area]
        return f"Main chat mein kisi child ya user ki private details nahi dikhata. Admin dashboard mein {page} kholen aur record wahin khud dekhein."
    if role == AccountProfile.ROLE_STAFF:
        staff_pages = {
            "teacher": {"education": "Results ya My Students", "attendance": "Attendance", "staff": "My Salary ya Leave Requests"},
            "doctor": {"health": "My Patients", "incidents": "Care Incidents", "staff": "My Salary ya Leave Requests"},
            "caretaker": {
                "health": "Health Tracking",
                "education": "Education Tracking",
                "attendance": "Education Tracking",
                "meals": "Daily Care",
                "incidents": "Incident Reports",
                "staff": "My Salary ya Leave Requests",
            },
        }
        page = staff_pages.get(staff_kind, {}).get(area)
        if page:
            return f"Main private details chat mein nahi dikhata. Apne assigned role ke mutabiq staff portal mein {page} kholen aur authorized record wahin dekhein."
        return "Yeh information aapke staff role ke access mein nahi. Agar access ghalat lagta hai to Contact Admin se rabta karein."
    if role == AccountProfile.ROLE_SPONSOR:
        if area in {"health", "education", "attendance", "meals", "incidents", "risk", "records"}:
            return "Main child ki private details chat mein nahi batata. Sponsor portal mein My Sponsorships kholen, apni active sponsorship wala child chunein, phir available tracking page par khud dekhein."
        return "Yeh maloomat sponsor portal ke is chatbot mein share nahi hoti. Apne role ke liye My Sponsorships, Payments, Profile, ya Contact Admin kholen."
    if role == AccountProfile.ROLE_DONOR:
        if area == "donations":
            return "Main donation ya receipt ki details chat mein nahi dikhata. Nayi donation ke liye Make a Donation, aur apni history ke liye My Donations ya Receipts kholen."
        return "Child aur care records donor portal mein available nahi. Apni donations ke liye My Donations, receipts ke liye Receipts, ya madad ke liye Contact Admin kholen."
    if role == AccountProfile.ROLE_CHILD:
        pages = {
            "health": "Health mein Health Summary ya Check-up History",
            "education": "Education mein My Results, My Attendance, ya My Class",
            "attendance": "Education mein My Attendance",
            "meals": "Meals mein Meal History ya Dietary Notes",
        }
        page = pages.get(area)
        if page:
            return f"Main private details chat mein nahi dikhata. Apne Child Portal mein {page} khol kar apni maloomat khud dekhein."
        return "Yeh maloomat aapke Child Portal ke role mein available nahi. Apne dashboard ke Education, Health, ya Meals sections dekhein."
    return "Main private portal records chat mein nahi dikhata. Apne account mein sign in karke role ke mutabiq section kholen."


def _urdu_navigation(role, staff_kind, area):
    if role == AccountProfile.ROLE_ADMIN:
        page = {
            "health": "Health",
            "education": "Education یا Children",
            "attendance": "Children یا Education",
            "meals": "Meals",
            "incidents": "Care Incidents",
            "risk": "AI & Monitoring Tools میں Child Risk Scoring",
            "donations": "Donations یا Payment History",
            "sponsorships": "Sponsorships",
            "staff": "Staff Management",
            "account": "Users یا اپنا profile menu",
            "records": "Children، Health، Education یا Reports",
        }[area]
        return f"میں چیٹ میں کسی بچے یا صارف کی نجی معلومات نہیں دکھا سکتا۔ ایڈمن ڈیش بورڈ میں {page} کھولیں اور ریکارڈ وہیں دیکھیں۔"
    if role == AccountProfile.ROLE_SPONSOR and area in {"health", "education", "attendance", "meals", "incidents", "risk", "records"}:
        return "میں بچے کی نجی معلومات چیٹ میں نہیں بتا سکتا۔ Sponsor portal میں My Sponsorships کھولیں، اپنی active sponsorship والا بچہ منتخب کریں، پھر دستیاب tracking page دیکھیں۔"
    if role == AccountProfile.ROLE_DONOR and area in {"health", "education", "attendance", "meals", "incidents", "risk", "records"}:
        return "بچوں کی health اور care معلومات donor portal میں دستیاب نہیں۔ میں آپ کو My Donations، Receipts، Impact یا Contact Admin تک رہنمائی دے سکتا ہوں۔"
    if role == AccountProfile.ROLE_CHILD and area == "health":
        return "میں health کی تفصیلات چیٹ میں نہیں دکھاتا۔ اپنے Child Portal میں Health کھولیں، پھر Health Summary یا Check-up History دیکھیں۔"
    if role == AccountProfile.ROLE_STAFF:
        return "میں نجی ریکارڈ چیٹ میں نہیں دکھاتا۔ اپنے assigned role کے مطابق staff portal میں متعلقہ section کھولیں؛ دوسرے role کی معلومات دستیاب نہیں۔"
    return "میں نجی portal records چیٹ میں نہیں دکھاتا۔ اپنے account میں sign in کرکے اپنے role کے مطابق section کھولیں۔"


def local_record_reply(request, message):
    """Give navigation only; never query the database or expose private values."""
    if not is_record_lookup(message):
        return None
    role, staff_kind = _role_and_staff_kind(request)
    if re.search(r"[\u0600-\u06ff]", message):
        return _urdu_navigation(role, staff_kind, _record_area(message))
    if re.search(r"\b(kya|ka|ki|ke|bach\w*|sehat|batao|bataein|mujhe|kahan|hai|hain|mera|meri)\b", message, re.I):
        return _roman_urdu_navigation(role, staff_kind, _record_area(message))
    return _navigation_for(role, staff_kind, _record_area(message))
