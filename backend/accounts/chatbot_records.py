"""Keep private portal records out of chatbot replies and provider prompts."""
import re
from datetime import timedelta

from accounts.models import AccountProfile


PRIVATE_DATA_TERMS = re.compile(
    r"\b(who is|kon ha|kon hai|kaun hai|identity|profile|"
    r"health|medical|sehat|sihat|hatlh|illness|diagnos\w*|medicin\w*|"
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


def _authorized_identity_reply(request, role, staff_kind, message):
    """Return a basic named-child identity summary only for explicitly authorized roles."""
    if not request.user.is_authenticated:
        return None

    from children.models import Child

    if role == AccountProfile.ROLE_CHILD:
        if re.search(r"\b(teacher|doctor|ustad|ustaad|physician|sir)\b", message, re.I):
            return None
        if not re.search(r"\b(myself|my identity|my name|mera name|mera naam|kon main|who am i|main kon)\b", message, re.I):
            return None
        child = Child.objects.filter(portal_user=request.user).first()
    elif role == AccountProfile.ROLE_ADMIN:
        child = _find_named_child(Child.objects.all(), message)
    elif role == AccountProfile.ROLE_STAFF:
        from staff_management.access import get_active_staff_member, is_caretaker, is_teacher
        staff_member = get_active_staff_member(request.user)
        if is_teacher(staff_member):
            allowed = Child.objects.filter(education_record__class_teacher=staff_member)
        elif is_caretaker(staff_member):
            allowed = Child.objects.filter(caretakers=staff_member)
        else:
            allowed = Child.objects.none()
        child = _find_named_child(allowed.distinct(), message)
    elif role == AccountProfile.ROLE_SPONSOR:
        allowed = Child.objects.filter(
            sponsorships__sponsor=request.user,
            sponsorships__status="active",
        )
        child = _find_named_child(allowed.distinct(), message)
    else:
        return None

    if child is None:
        return None

    roman_urdu = bool(re.search(r"\b(kon|kon ha|hai|batao|bataein|kaun|kis)\b", message, re.I))
    if roman_urdu:
        lines = [
            f"{child.full_name} KafalatCare mein registered child hai.",
            f"Child ID: {child.child_id}",
        ]
    else:
        lines = [
            f"{child.full_name} is a registered child in KafalatCare.",
            f"Child ID: {child.child_id}",
        ]

    if child.age:
        lines.append(f"Age: {child.age}")
    if child.gender:
        lines.append(f"Gender: {child.get_gender_display()}")
    if child.education_level:
        lines.append(f"Education level: {child.get_education_level_display()}")
    lines.append(f"Health status: {child.get_health_status_display()}")
    lines.append(f"Support priority: {child.get_priority_level_display()}")
    lines.append(f"Sponsorship status: {child.get_sponsor_status_display()}")
    if child.needs_summary:
        lines.append(f"Recorded needs summary: {child.needs_summary}")
    return "\n".join(lines)


def _authorized_education_reply(request, role, staff_kind, message):
    """Return a clear education summary only for explicitly authorized roles and assigned children."""
    if not request.user.is_authenticated:
        return None

    from children.models import Child

    if role == AccountProfile.ROLE_CHILD:
        child = Child.objects.filter(portal_user=request.user).first()
    elif role == AccountProfile.ROLE_ADMIN:
        child = _find_named_child(Child.objects.all(), message)
    elif role == AccountProfile.ROLE_STAFF:
        from staff_management.access import get_active_staff_member, is_caretaker, is_teacher
        staff_member = get_active_staff_member(request.user)
        if is_teacher(staff_member):
            allowed = Child.objects.filter(education_record__class_teacher=staff_member)
        elif is_caretaker(staff_member):
            allowed = Child.objects.filter(caretakers=staff_member)
        else:
            allowed = Child.objects.none()
        child = _find_named_child(allowed.distinct(), message)
    elif role == AccountProfile.ROLE_SPONSOR:
        allowed = Child.objects.filter(
            sponsorships__sponsor=request.user,
            sponsorships__status="active",
        )
        child = _find_named_child(allowed.distinct(), message)
    else:
        return None

    if child is None:
        return None

    record = getattr(child, "education_record", None)
    recent_results = list(child.education_results.select_related("course", "teacher").order_by("-created_at")[:10])
    attendances = list(child.attendances.all()[:30])
    roman_urdu = bool(re.search(
        r"\b(kya|ka|ki|ke|taleem|education|batao|bataein|meri|mera|mere|mujhe|hai|hain|kaise|kasi|kesi)\b",
        message,
        re.I,
    ))

    if roman_urdu:
        lines = [f"{child.full_name} ki education aur academic position:"]
    else:
        lines = [f"{child.full_name} education and academic status:"]

    if record:
        lines.append(f"Class/Grade: {record.get_grade_level_display() or 'Not recorded'}")
        lines.append(f"Roll number: {record.roll_number or 'Not recorded'}")
        lines.append(f"Academic year: {record.academic_year or 'Not recorded'}")
        lines.append(f"Attendance in record: {record.attendance_percent}%")
        if record.admission_date_to_school:
            lines.append(f"School admission date: {record.admission_date_to_school:%d %b %Y}")
        if record.class_teacher:
            lines.append(f"Class teacher: {record.class_teacher.full_name}")
    else:
        lines.append("No education record has been saved yet.")

    if attendances:
        present = sum(item.status == "present" for item in attendances)
        absent = sum(item.status == "absent" for item in attendances)
        late = sum(item.status == "late" for item in attendances)
        leave = sum(item.status == "leave" for item in attendances)
        lines.append(
            f"Recent attendance ({len(attendances)} records): "
            f"{present} present, {absent} absent, {late} late, {leave} leave"
        )

    if recent_results:
        lines.append("Latest academic results:")
        for result in recent_results[:5]:
            subject = result.course.title if result.course else "Course"
            term = result.get_term_display() if result.term else "Term not recorded"
            score = f"{result.score.normalize():f}% " if result.score is not None else ""
            grade = result.grade or "Grade not recorded"
            line = f"- {subject} | {term} | {score}{grade}"
            if result.remarks:
                line += f" | Remarks: {result.remarks}"
            lines.append(line)
    else:
        lines.append("No education results have been saved yet.")

    return "\n".join(lines)


def _authorized_admin_summary_reply(request, message):
    """Return organization-wide aggregate counts for authorized administrators only."""
    if not request.user.is_authenticated:
        return None
    profile = AccountProfile.objects.filter(user=request.user).only("role").first()
    if not (
        request.user.is_superuser
        or (profile and profile.role == AccountProfile.ROLE_ADMIN)
    ):
        return None

    from django.contrib.auth import get_user_model
    from django.db.models import Count, Sum
    from children.models import Child, HealthRecord, EducationRecord, EducationResult
    from donations.models import Donation
    from sponsorships.models import Sponsorship
    from staff_management.models import StaffMember
    from accounts.models import AuditLog

    text = message.casefold()
    roman_urdu = bool(re.search(r"[\u0600-\u06ff]", text) or re.search(
        r"\b(kya|kitny|kitne|kitni|kitna|batao|bataein|mujhe|total|sab|count)\b",
        text,
    ))

    wants_children = bool(re.search(r"\b(children|child|bachay|bachon|bachy|bache|bacha)\b", text)) and bool(re.search(
        r"\b(how many|number|count|total|kitne|kitni|kitny|kitna|list)\b",
        text,
    ))
    wants_female = bool(re.search(r"\b(female|girls?|ladki|larki|aurat)\b", text))
    wants_male = bool(re.search(r"\b(male|boys?|larka|ladka)\b", text))
    wants_health = bool(re.search(r"\b(health|medical|sehat|sihat|illness|check.?up|vaccination)\b", text))
    wants_sponsorship = bool(re.search(r"\b(sponsor|sponsorship|sponsored)\b", text))
    wants_donation = bool(re.search(r"\b(donation|donations|donor|fund|funds|amount|paid|payment)\b", text))
    wants_staff = bool(re.search(r"\b(staff|employee|employees|teacher|doctor|caretaker|payroll)\b", text))
    wants_education = bool(re.search(r"\b(education|school|class|result|results|attendance|marks)\b", text))
    wants_users = bool(re.search(r"\b(user|users|accounts?|accounts)\b", text))
    wants_audit = bool(re.search(r"\b(audit|logs?|activity|activities)\b", text))
    wants_overview = bool(re.search(
        r"\b(system overview|dashboard summary|organization overview|overall|all summary|full summary|poora summary)\b",
        text,
    ))
    named_child = _find_named_child(Child.objects.all(), message)
    if named_child is not None:
        return None

    if wants_female:
        count = Child.objects.filter(gender="female").count()
        return f"There are {count} female children currently in the system." if not roman_urdu else f"System mein {count} female bachiyan hain."
    if wants_male:
        count = Child.objects.filter(gender="male").count()
        return f"There are {count} male children currently in the system." if not roman_urdu else f"System mein {count} male bachay hain."
    if wants_children:
        total = Child.objects.count()
        gender_counts = dict(Child.objects.values("gender").annotate(count=Count("pk")).values_list("gender", "count"))
        sponsored = Child.objects.filter(sponsor_status="sponsored").count()
        available = Child.objects.filter(sponsor_status="available").count()
        return (
            f"Children summary: {total} total; "
            f"{gender_counts.get('female', 0)} female; {gender_counts.get('male', 0)} male; "
            f"{sponsored} sponsored; {available} available."
            if not roman_urdu else
            f"Bachon ka summary: {total} total; "
            f"{gender_counts.get('female', 0)} female; {gender_counts.get('male', 0)} male; "
            f"{sponsored} sponsored; {available} available."
        )
    if wants_health:
        total_records = HealthRecord.objects.count()
        statuses = dict(Child.objects.values("health_status").annotate(count=Count("pk")).values_list("health_status", "count"))
        by_status = ", ".join(
            f"{child_status or 'Not set'}: {count}"
            for child_status, count in statuses.items()
        ) or "No status records"
        return (
            f"Health summary: {Child.objects.count()} children, {total_records} health records. "
            f"Current child status counts — {by_status}."
        )
    if wants_education:
        education_records = EducationRecord.objects.count()
        results = EducationResult.objects.count()
        return (
            f"Education summary: {education_records} education records and {results} recorded results."
            if not roman_urdu else
            f"Education summary: {education_records} education records aur {results} recorded results hain."
        )
    if wants_sponsorship:
        status_counts = dict(Sponsorship.objects.values("status").annotate(count=Count("pk")).values_list("status", "count"))
        pending = status_counts.get("pending", 0)
        active = status_counts.get("active", 0)
        paused = status_counts.get("paused", 0)
        ended = status_counts.get("ended", 0)
        return (
            f"Sponsorship summary: {Sponsorship.objects.count()} total — "
            f"{active} active, {pending} pending, {paused} paused, {ended} ended."
        )
    if wants_donation:
        completed = Donation.objects.filter(status="completed")
        total = completed.aggregate(total=Sum("amount"))["total"] or 0
        pending = Donation.objects.filter(status="pending").count()
        return (
            f"Donation summary: PKR {total:,.2f} completed; "
            f"{completed.count()} completed donations and {pending} pending donations."
        )
    if wants_staff:
        active = StaffMember.objects.filter(employment_status="active")
        teacher = active.filter(position__icontains="teacher").count()
        doctor = active.filter(position__icontains="doctor").count()
        caretaker = active.filter(position__icontains="caretaker").count()
        return (
            f"Active staff summary: {active.count()} total — "
            f"{teacher} teacher(s), {doctor} doctor(s), and {caretaker} caretaker(s)."
        )
    if wants_users:
        User = get_user_model()
        total = User.objects.count()
        active = User.objects.filter(is_active=True).count()
        return f"Account summary: {total} total users; {active} active accounts."
    if wants_audit:
        return (
            f"Audit summary: {AuditLog.objects.count()} recorded audit entries. "
            "For exact actions, users, dates and blocked accounts, open Audit Logs."
        )
    if wants_overview:
        return (
            f"Admin overview: {Child.objects.count()} children, "
            f"{StaffMember.objects.filter(employment_status='active').count()} active staff, "
            f"{Sponsorship.objects.filter(status='active').count()} active sponsorships, "
            f"{EducationRecord.objects.count()} education records, "
            f"{HealthRecord.objects.count()} health records, "
            f"{Donation.objects.filter(status='completed').count()} completed donations."
        )
    return None


def _authorized_health_reply(request, role, staff_kind, message):
    """Return a detailed health summary only for explicitly authorized roles and records."""
    if not request.user.is_authenticated:
        return None

    from children.health_analysis import health_children_for_user
    from children.models import Child
    from sponsorships.models import Sponsorship

    text = message.strip()

    if role == AccountProfile.ROLE_CHILD:
        child = Child.objects.filter(portal_user=request.user).first()
    elif role == AccountProfile.ROLE_ADMIN:
        child = _find_named_child(Child.objects.all(), text)
    elif role == AccountProfile.ROLE_STAFF and staff_kind in {"doctor", "caretaker"}:
        allowed_children = health_children_for_user(request.user)[0]
        child = _find_named_child(allowed_children, text)
    elif role == AccountProfile.ROLE_SPONSOR:
        sponsored_children = Child.objects.filter(
            sponsorships__sponsor=request.user,
            sponsorships__status="active",
        ).distinct()
        child = _find_named_child(sponsored_children, text)
    else:
        return None

    if child is None:
        return None

    latest = child.health_records.first()
    name = child.full_name
    language_urdu = bool(re.search(r"[\u0600-\u06ff]", message))
    roman_urdu = bool(re.search(
        r"\b(kya|ka|ki|ke|sehat|sihat|tabiyat|batao|bataein|meri|mera|mere|mujhe|hai|hain)\b",
        message,
        re.I,
    ))

    if language_urdu:
        heading = f"{name} کی health position"
        status_label = child.get_health_status_display()
        lines = [
            f"{heading}: {status_label}",
            f"Support priority: {child.get_priority_level_display()}",
        ]
    elif roman_urdu:
        heading = f"{name} ki health position"
        lines = [
            f"{heading}: {child.get_health_status_display()}",
            f"Support priority: {child.get_priority_level_display()}",
        ]
    else:
        heading = f"{name} health position"
        lines = [
            f"{heading}: {child.get_health_status_display()}",
            f"Support priority: {child.get_priority_level_display()}",
        ]

    if latest:
        lines.extend([
            f"Latest record: {latest.get_record_type_display()} on {latest.last_checkup:%d %b %Y}",
            f"Record status: {latest.get_status_display()}",
            f"Clinical priority: {latest.get_priority_level_display()}",
        ])
        if latest.next_checkup:
            lines.append(f"Next check-up: {latest.next_checkup:%d %b %Y}")
        if latest.weight:
            lines.append(f"Weight: {latest.weight}")
        if latest.height:
            lines.append(f"Height: {latest.height}")
        if latest.blood_type:
            lines.append(f"Blood type: {latest.blood_type}")
        if latest.temperature_c is not None:
            lines.append(f"Temperature: {latest.temperature_c} C")
        lines.append(f"Vaccination: {latest.get_vaccinations_display()}")
        if latest.current_medications:
            lines.append(f"Current medications: {latest.current_medications}")
        if latest.allergies:
            lines.append(f"Allergies: {latest.allergies}")
        if latest.symptoms:
            lines.append(f"Symptoms: {latest.symptoms}")
        if latest.diagnosis:
            lines.append(f"Diagnosis: {latest.diagnosis}")
        if latest.treatment_plan:
            lines.append(f"Treatment plan: {latest.treatment_plan}")
        if latest.medical_history:
            lines.append(f"Medical history: {latest.medical_history}")
        if latest.follow_up_due:
            lines.append(
                f"Follow-up: {latest.get_follow_up_status_display()} "
                f"(due {latest.follow_up_due:%d %b %Y})"
            )
        if latest.notes_for_guardian and role in {
            AccountProfile.ROLE_CHILD,
            AccountProfile.ROLE_SPONSOR,
        }:
            lines.append(f"Guardian note: {latest.notes_for_guardian}")
    else:
        lines.append("No health record has been saved yet.")

    return "\n".join(lines)


def own_donor_reply(request, message):
    """Answer a donor's own dashboard, donations, receipts, impact and support data."""
    if not request.user.is_authenticated:
        return None
    profile = AccountProfile.objects.filter(user=request.user).only("role").first()
    if not profile or profile.role != AccountProfile.ROLE_DONOR:
        return None

    from django.db.models import Count, Sum
    from django.utils import timezone
    from donations.models import Donation
    from payments.models import Payment
    from support.models import SupportTicket

    text = message.casefold()
    roman_urdu = bool(re.search(r"[\u0600-\u06ff]", text) or re.search(
        r"\b(kya|kitna|kitni|meri|mera|mere|mujhe|batao|bataein|kab|status|hai|hain|kaun|kon)\b",
        text,
    ))

    wants_profile = bool(re.search(r"\b(profile|password|account|name|username|email|logout)\b", text))
    wants_overview = bool(re.search(r"\b(dashboard|overview|summary|impact|poora|all my|mera sab)\b", text))
    wants_donations = bool(re.search(r"\b(donation|donations|contribution|contributions|donor history|given|de)\b", text))
    wants_receipts = bool(re.search(r"\b(receipt|receipts|download|tax certificate)\b", text))
    wants_support = bool(re.search(r"\b(support|ticket|tickets|contact admin|admin reply|message|problem|issue)\b", text))
    wants_make_donation = bool(re.search(r"\b(make a donation|donate|donation kar|dena|dana|chahiye)\b", text))

    donations = Donation.objects.filter(donor=request.user).order_by("-donated_at", "-created_at")
    completed = donations.filter(status="completed")
    pending = donations.filter(status="pending")
    failed = donations.filter(status="failed")
    completed_total = completed.aggregate(total=Sum("amount"))["total"] or 0
    today = timezone.localdate()
    month_total = completed.filter(
        donated_at__year=today.year,
        donated_at__month=today.month,
    ).aggregate(total=Sum("amount"))["total"] or 0
    paid_receipts = Payment.objects.filter(
        donation__donor=request.user,
        status=Payment.STATUS_PAID,
    ).select_related("donation").order_by("-paid_at", "-created_at")

    if wants_profile:
        name = request.user.get_full_name() or request.user.username
        lines = [
            "Aapki Donor Profile:" if roman_urdu else "Your Donor Profile:",
            f"Name: {name}",
            f"Username: {request.user.username}",
            f"Email: {request.user.email or 'Not recorded'}",
            "Password: Change Password option profile mein available hai." if roman_urdu
            else "Password: Change Password is available in My Profile.",
        ]
        return "\n".join(lines)

    if wants_make_donation:
        return (
            "Aam/general donation ke liye donation form kholen, amount aur allocation chunein, "
            "phir secure payment complete karein. Minimum online donation PKR 100 hai. "
            "Donation confirmed status mein jaane ke baad payment receipt available hoti hai."
            if roman_urdu else
            "To make a donation, open the donor donation form, enter an amount and allocation, "
            "then complete secure payment. The minimum online donation is PKR 100. "
            "A receipt becomes available after the payment is confirmed."
        )

    if wants_receipts:
        lines = [
            "Aapki available receipts:" if roman_urdu else "Your available receipts:",
            f"Paid receipt records: {paid_receipts.count()}",
        ]
        for payment in paid_receipts[:10]:
            lines.append(
                f"- Donation {payment.donation.pk}: PKR {payment.amount:,.2f} | "
                f"Paid {payment.paid_at.strftime('%d %b %Y') if payment.paid_at else 'date not recorded'} | "
                f"Reference {payment.tracker_token or 'Not recorded'}"
            )
        if not paid_receipts:
            lines.append(
                "No paid receipt is available yet."
                if not roman_urdu else
                "Abhi koi paid receipt available nahi hai."
            )
        return "\n".join(lines)

    if wants_support:
        tickets = SupportTicket.objects.filter(
            requester=request.user
        ).select_related("related_donation").order_by("-updated_at", "-pk")
        open_count = tickets.exclude(status=SupportTicket.STATUS_CLOSED).count()
        lines = [
            "Aapke support tickets:" if roman_urdu else "Your support tickets:",
            f"Total: {tickets.count()}",
            f"Open/in-progress: {open_count}",
        ]
        for ticket in tickets[:10]:
            reply_count = ticket.messages.filter(is_internal_note=False).exclude(sender=request.user).count()
            lines.append(
                f"- {ticket.subject} | {ticket.category_label} | "
                f"{ticket.get_status_display()} | {ticket.get_priority_display()} priority | "
                f"{reply_count} admin/other reply(s)"
            )
        if not tickets:
            lines.append("No support ticket has been created.")
        return "\n".join(lines)

    if wants_donations:
        lines = [
            "Aapki donation summary:" if roman_urdu else "Your donation summary:",
            f"Total donations: {donations.count()}",
            f"Completed: {completed.count()}",
            f"Pending: {pending.count()}",
            f"Failed: {failed.count()}",
            f"Completed amount: PKR {completed_total:,.2f}",
            f"This month: PKR {month_total:,.2f}",
            "Recent donations:",
        ]
        for donation in donations[:10]:
            lines.append(
                f"- {donation.donated_at:%d %b %Y} | PKR {donation.amount:,.2f} | "
                f"{donation.get_donation_type_display()} | "
                f"{donation.allocated_to or 'Unallocated'} | "
                f"{donation.get_status_display()}"
            )
        if not donations:
            lines.append("No donations have been recorded.")
        return "\n".join(lines)

    if wants_overview:
        allocation_totals = dict(
            completed.exclude(allocated_to="")
            .values("allocated_to")
            .annotate(total=Sum("amount"))
            .values_list("allocated_to", "total")
        )
        lines = [
            "Aapka Donor overview:" if roman_urdu else "Your Donor overview:",
            f"Total donations: {donations.count()}",
            f"Completed donations: {completed.count()}",
            f"Completed amount: PKR {completed_total:,.2f}",
            f"This month: PKR {month_total:,.2f}",
            f"Available receipts: {paid_receipts.count()}",
        ]
        if allocation_totals:
            lines.append("Completed allocation totals:")
            lines.extend([
                f"- {allocation}: PKR {amount:,.2f}"
                for allocation, amount in allocation_totals.items()
            ])
        else:
            lines.append("No completed allocation totals are recorded.")
        return "\n".join(lines)

    return None


def own_sponsor_reply(request, message):
    """Answer a sponsor's own sponsorship, payment, child and care-team information."""
    if not request.user.is_authenticated:
        return None
    profile = AccountProfile.objects.filter(user=request.user).only("role").first()
    if not profile or profile.role != AccountProfile.ROLE_SPONSOR:
        return None

    from django.db.models import Count, Q, Sum
    from django.utils import timezone
    from children.models import Child, Attendance, EducationResult, HealthRecord
    from meals.models import MealRecord
    from payments.models import Payment
    from sponsorships.models import (
        ChildNeedsContribution,
        Notification,
        Sponsorship,
        SponsorshipConversation,
    )
    from sponsorships.care_contacts import caretaker_contact_for_sponsorship

    text = message.casefold()
    roman_urdu = bool(re.search(r"[\u0600-\u06ff]", text) or re.search(
        r"\b(kya|kya|kitna|kitni|meri|mera|mere|mujhe|batao|bataein|kaun|kon|kab|status|hai|hain)\b",
        text,
    ))

    wants_overview = bool(re.search(r"\b(overview|summary|progress overall|poora|all my|mera sab)\b", text))
    wants_sponsorship = bool(re.search(r"\b(sponsorship status|my sponsorship|sponsorship request|request status|approval)\b", text))
    wants_payment = bool(re.search(r"\b(payment|payments|pay|installment|instalment|qist|receipt|monthly|paid|due)\b", text))
    wants_support = bool(re.search(r"\b(additional support|extra support|child needs|zaroorat|contribution|amount needed)\b", text))
    wants_child = bool(re.search(r"\b(child profile|child details|age|gender|admission|match score|match|care contact|caretaker|care team|doctor)\b", text))
    wants_health = bool(re.search(r"\b(health|medical|sehat|check.?up|vaccination|follow.?up)\b", text))
    wants_education = bool(re.search(r"\b(education|school|class|grade|attendance|result|results|marks|course|teacher)\b", text))
    wants_meals = bool(re.search(r"\b(meal|meals|food|khana|diet|nutrition)\b", text))
    wants_profile = bool(re.search(r"\b(profile|password|account|name|login|logout)\b", text)) and not bool(
        re.search(r"\b(child profile|sponsored child profile|child details)\b", text)
    )
    wants_messages = bool(re.search(r"\b(message|messages|contact|care team|caretaker|chat|support ticket|ticket)\b", text))

    sponsorships = Sponsorship.objects.filter(sponsor=request.user).select_related(
        "child", "assigned_staff__user"
    ).order_by("-created_at")
    active = sponsorships.filter(status="active")
    pending = sponsorships.filter(status="pending")
    current = active.select_related("child").first()
    child = current.child if current and current.child else None
    verified = bool(
        current
        and Payment.objects.filter(
            sponsorship=current,
            status=Payment.STATUS_PAID,
        ).exists()
    )

    if wants_profile:
        name = request.user.get_full_name() or request.user.username
        if roman_urdu:
            return "\n".join([
                "Aapki Sponsor Profile:",
                f"Name: {name}",
                f"Username: {request.user.username}",
                f"Email: {request.user.email or 'Not recorded'}",
                "Password: Password Change page se badla ja sakta hai.",
            ])
        return "\n".join([
            "Your Sponsor Profile:",
            f"Name: {name}",
            f"Username: {request.user.username}",
            f"Email: {request.user.email or 'Not recorded'}",
            "Password: Available in My Profile / Change Password.",
        ])

    if wants_sponsorship:
        lines = [("Aapki sponsorships:" if roman_urdu else "Your sponsorships:")]
        if not sponsorships:
            lines.append("No sponsorship request or sponsorship has been saved." if not roman_urdu else "Abhi koi sponsorship request ya sponsorship save nahi hai.")
        else:
            for item in sponsorships[:10]:
                child_name = item.child.full_name if item.child else "Child not assigned yet"
                child_id = item.child.child_id if item.child else "Not assigned"
                lines.append(
                    f"- {item.sponsor_code} | {item.get_status_display()} | "
                    f"Child: {child_name} ({child_id}) | Monthly PKR {item.monthly_amount:,.2f}"
                )
        if pending:
            lines.append("Pending sponsorship request: approval by the admin is required." if not roman_urdu else "Pending sponsorship request: admin approval zaroori hai.")
        if current:
            end_date = current.minimum_commitment_end_date
            lines.append(
                f"Active sponsorship: verified payment "
                f"{'yes' if verified else 'not yet'}, "
                f"minimum commitment "
                f"{end_date:%d %b %Y}" if end_date else "minimum commitment not recorded"
            )
        return "\n".join(lines)

    if wants_payment:
        payments = Payment.objects.filter(
            Q(sponsorship__sponsor=request.user)
            | Q(child_contribution__sponsorship__sponsor=request.user)
        ).select_related("sponsorship", "child_contribution").order_by("-created_at")
        paid = payments.filter(status=Payment.STATUS_PAID)
        pending_payments = payments.filter(status=Payment.STATUS_PENDING)
        lines = [
            "Your payment summary:" if not roman_urdu else "Aapki payment summary:",
            f"Paid transactions: {paid.count()}",
            f"Pending transactions: {pending_payments.count()}",
            f"Failed transactions: {payments.filter(status=Payment.STATUS_FAILED).count()}",
        ]
        paid_total = paid.aggregate(total=Sum("amount"))["total"] or 0
        pending_total = pending_payments.aggregate(total=Sum("amount"))["total"] or 0
        lines.append(f"Paid total: PKR {paid_total:,.2f}")
        lines.append(f"Pending amount: PKR {pending_total:,.2f}")
        for item in payments[:10]:
            purpose = item.get_purpose_display()
            paid_at = item.paid_at.strftime("%d %b %Y") if item.paid_at else "Not paid"
            lines.append(
                f"- {purpose} | PKR {item.amount:,.2f} | "
                f"{item.get_status_display()} | {paid_at}"
            )
        return "\n".join(lines)

    if wants_support:
        contributions = ChildNeedsContribution.objects.filter(
            sponsorship__sponsor=request.user
        ).select_related("sponsorship", "sponsorship__child").order_by("-created_at")
        paid = contributions.filter(status=ChildNeedsContribution.STATUS_PAID)
        lines = [
            "Your Additional Support / child-needs contributions:",
            f"Total requests: {contributions.count()}",
            f"Paid contributions: {paid.count()}",
        ]
        paid_total = paid.aggregate(total=Sum("amount"))["total"] or 0
        lines.append(f"Paid total: PKR {paid_total:,.2f}")
        for item in contributions[:10]:
            child_name = item.sponsorship.child.full_name if item.sponsorship.child else "Not assigned"
            lines.append(
                f"- {item.title} | {child_name} | PKR {item.amount:,.2f} | "
                f"{item.get_status_display()}"
            )
        return "\n".join(lines)

    if wants_messages:
        conversations = SponsorshipConversation.objects.filter(
            sponsorship__sponsor=request.user
        ).select_related("staff__user", "sponsorship__child").order_by("-updated_at")
        unread = Notification.objects.filter(
            recipient=request.user,
            read_at__isnull=True,
        ).count()
        lines = [
            f"Care-team conversations: {conversations.count()}",
            f"Unread notifications: {unread}",
        ]
        for conversation in conversations[:10]:
            staff_name = conversation.staff.full_name if conversation.staff else "Care team not assigned"
            child_name = conversation.sponsorship.child.full_name if conversation.sponsorship.child else "Child not assigned"
            lines.append(f"- {child_name} | Contact: {staff_name}")
        if current:
            contact = caretaker_contact_for_sponsorship(current)
            staff_member = contact.get("staff")
            if staff_member:
                lines.append(f"Current caretaker contact: {staff_member.full_name}")
                if contact.get("is_temporary"):
                    lines.append("This caretaker is a temporary coverage contact.")
            elif contact.get("on_leave"):
                lines.append("Permanent caretaker is on leave; temporary caretaker is not assigned yet.")
            else:
                lines.append("No active caretaker contact is available.")
        return "\n".join(lines)

    if child is None:
        if wants_overview:
            return (
                f"Sponsor overview: {sponsorships.count()} sponsorship records, "
                f"{pending.count()} pending, {active.count()} active, "
                f"and no child progress child is currently available."
            )
        if wants_sponsorship:
            lines = [("Aapki sponsorships:" if roman_urdu else "Your sponsorships:")]
            for item in sponsorships[:10]:
                child_name = item.child.full_name if item.child else "Child not assigned yet"
                lines.append(
                    f"- {item.sponsor_code} | {item.get_status_display()} | "
                    f"Child: {child_name} | Monthly PKR {item.monthly_amount:,.2f}"
                )
            if not sponsorships:
                lines.append("No sponsorship request or sponsorship has been saved.")
            return "\n".join(lines)
        return None

    if wants_overview:
        health_records = child.health_records.order_by("-last_checkup")
        latest_health = health_records.first()
        education = getattr(child, "education_record", None)
        results = EducationResult.objects.filter(child=child)
        attendances = Attendance.objects.filter(child=child)
        total_attendance = attendances.count()
        attended = attendances.filter(status__in=["present", "late"]).count()
        attendance_percent = round(attended * 100 / total_attendance) if total_attendance else 0
        return "\n".join([
            f"Sponsored child overview: {child.full_name} ({child.child_id})",
            f"Age: {child.age or 'Not recorded'}",
            f"Gender: {child.get_gender_display() or 'Not recorded'}",
            f"Match score: {current.ai_match_score}%",
            f"Class: {education.get_grade_level_display() if education and education.grade_level else 'Not recorded'}",
            f"Attendance: {attendance_percent}% ({attended}/{total_attendance})",
            f"Recorded results: {results.count()}",
            f"Health status: {latest_health.get_status_display() if latest_health else child.get_health_status_display()}",
            f"Sponsorship status: {current.get_status_display()}",
            f"Verified payment: {'Yes' if verified else 'No'}",
        ])

    if wants_health:
        records = child.health_records.order_by("-last_checkup")
        latest = records.first()
        lines = [
            f"{child.full_name} sponsored-child health summary:",
            f"Health status: {child.get_health_status_display()}",
        ]
        if latest:
            lines.extend([
                f"Latest record: {latest.get_record_type_display()} on {latest.last_checkup:%d %b %Y}",
                f"Status: {latest.get_status_display()}",
                f"Doctor: {latest.doctor_name or 'Not recorded'}",
                f"Next check-up: {latest.next_checkup:%d %b %Y}" if latest.next_checkup else "Next check-up: Not scheduled",
                f"Follow-up: {latest.get_follow_up_status_display()}",
            ])
            if latest.follow_up_due:
                lines.append(f"Follow-up due: {latest.follow_up_due:%d %b %Y}")
            lines.append(f"Vaccination: {latest.get_vaccinations_display()}")
        else:
            lines.append("No health records are available yet.")
        return "\n".join(lines)

    if wants_education:
        education = getattr(child, "education_record", None)
        results = EducationResult.objects.filter(child=child).select_related("course").order_by("-created_at")
        attendances = Attendance.objects.filter(child=child).order_by("-date")[:10]
        lines = [f"{child.full_name} sponsored-child education summary:"]
        if education:
            lines.extend([
                f"Grade: {education.get_grade_level_display() or 'Not set'}",
                f"Academic year: {education.academic_year or 'Not recorded'}",
                f"Roll number: {education.roll_number or 'Not recorded'}",
                f"Attendance record: {education.attendance_percent}%",
            ])
        else:
            lines.append("No education record is available yet.")
        if results:
            lines.append("Latest results:")
            for result in results[:10]:
                score = f"{result.score.normalize():f}%" if result.score is not None else "Score not recorded"
                subject = result.course.title if result.course else "Course"
                lines.append(
                    f"- {subject} | {result.get_term_display() if result.term else 'Term not recorded'} | "
                    f"{score} | {result.grade or 'Grade not recorded'}"
                )
        else:
            lines.append("No education results are available.")
        if attendances:
            lines.append("Recent attendance:")
            lines.extend([
                f"- {row.date:%d %b %Y}: {row.get_status_display()}"
                for row in attendances
            ])
        return "\n".join(lines)

    if wants_meals:
        today = timezone.localdate()
        week_start = today - timedelta(days=today.weekday())
        meals = MealRecord.objects.filter(
            child=child,
            date__gte=week_start,
            date__lte=today,
        ).order_by("-date", "meal_type")
        ate_fully = meals.filter(status="ate_fully").count()
        partial = meals.filter(status="partially_ate").count()
        refused = meals.filter(status="refused").count()
        absent = meals.filter(status="absent").count()
        lines = [
            f"{child.full_name} meals this week:",
            f"Meal updates: {meals.count()}",
            f"Ate fully: {ate_fully}",
            f"Partially ate: {partial}",
            f"Refused: {refused}",
            f"Absent/sick: {absent}",
        ]
        for meal in meals[:10]:
            lines.append(
                f"- {meal.date:%d %b %Y} | {meal.get_meal_type_display()} | "
                f"{meal.scheduled_food} | {meal.get_status_display()}"
            )
        return "\n".join(lines)

    if wants_child:
        contact = caretaker_contact_for_sponsorship(current)
        staff_member = contact.get("staff")
        lines = [
            f"Sponsored child profile: {child.full_name}",
            f"Child ID: {child.child_id}",
            f"Age: {child.age or 'Not recorded'}",
            f"Gender: {child.get_gender_display() or 'Not recorded'}",
            f"Admission date: {child.admission_date:%d %b %Y}",
            f"Match score: {current.ai_match_score}%",
            f"Sponsorship: {current.get_status_display()}",
            f"Monthly amount: PKR {current.monthly_amount:,.2f}",
            f"Minimum commitment until: {current.minimum_commitment_end_date:%d %b %Y}" if current.minimum_commitment_end_date else "Minimum commitment: Not recorded",
        ]
        if staff_member:
            lines.append(f"Caretaker contact: {staff_member.full_name}")
            if contact.get("is_temporary"):
                lines.append("Temporary caretaker coverage is currently active.")
        elif contact.get("on_leave"):
            lines.append("Caretaker is on leave; temporary caretaker not assigned.")
        else:
            lines.append("Caretaker contact: Not available")
        return "\n".join(lines)

    if wants_overview:
        return "Sponsor overview is available."
    return None


def own_child_portal_reply(request, message):
    """Answer a child's own portal-visible records for an authenticated child account."""
    if not request.user.is_authenticated:
        return None
    profile = AccountProfile.objects.filter(user=request.user).only("role").first()
    if not profile or profile.role != AccountProfile.ROLE_CHILD:
        return None

    from children.models import Child, Attendance, EducationResult, HealthRecord
    from meals.models import MealRecord, ChildAllergy
    from django.db.models import Count, Q
    from django.utils import timezone

    child = Child.objects.select_related("education_record", "education_record__class_teacher__user").filter(
        portal_user=request.user
    ).first()
    if child is None:
        return None

    text = message.casefold()
    roman_urdu = bool(re.search(r"[\u0600-\u06ff]", text) or re.search(
        r"\b(kya|ki|ka|ke|mujhe|mera|meri|meri|batao|bataein|kasi|kaise|kitna|kitni|hai|hain|kaun|kon)\b",
        text,
    ))

    wants_overview = bool(re.search(
        r"\b(dashboard|overview|summary|progress|progress overall|poora|sab data|all (my )?data|"
        r"meri sari|mere sab|what do i have)\b",
        text,
    ))
    wants_profile = bool(re.search(r"\b(profile|my (name|id|child id|class|admission)|name mera|id mera|meri profile)\b", text))
    wants_class = bool(re.search(r"\b(my class|class info|class information|class teacher|roll number|academic year|meri class|my teacher)\b", text))
    wants_results = bool(re.search(r"\b(result|results|marks|grade|grades|score|scores|remarks|feedback|nateeja)\b", text))
    wants_attendance = bool(re.search(r"\b(attendance|hazri|present|absent|late)\b", text))
    wants_health = bool(re.search(r"\b(health|sehat|sihat|check.?up|vaccination|next check|medical)\b", text))
    wants_meals = bool(re.search(r"\b(meal|meals|food|khana|diet|dietary|allerg)\b", text))

    education = getattr(child, "education_record", None)
    attendances = Attendance.objects.filter(child=child)
    attendance_totals = attendances.aggregate(
        total=Count("pk"),
        attended=Count("pk", filter=Q(status__in=["present", "late"])),
    )
    attendance_percent = (
        round(attendance_totals["attended"] * 100 / attendance_totals["total"])
        if attendance_totals["total"] else 0
    )

    results = EducationResult.objects.filter(child=child).select_related("course", "teacher__user").order_by("-created_at")
    health_records = HealthRecord.objects.filter(child=child).order_by("-last_checkup")
    latest_health = health_records.first()
    today = timezone.localdate()
    upcoming_checkups = health_records.filter(next_checkup__gte=today).order_by("next_checkup")

    meals = MealRecord.objects.filter(child=child).order_by("-date", "meal_type")
    allergy = getattr(child, "allergies", None)

    def score_text(score):
        if score is None:
            return "not recorded"
        return f"{score.normalize():f}%"

    if wants_profile:
        if roman_urdu:
            lines = [
                "Aapki My Profile ki maloomat:",
                f"Child ID: {child.child_id}",
                f"Name: {child.full_name}",
                f"Class: {education.get_grade_level_display() if education and education.grade_level else 'Not set'}",
                f"Academic year: {education.academic_year if education and education.academic_year else 'Not set'}",
                f"Admission date: {child.admission_date:%d %b %Y}",
            ]
        else:
            lines = [
                "Your My Profile information:",
                f"Child ID: {child.child_id}",
                f"Name: {child.full_name}",
                f"Class: {education.get_grade_level_display() if education and education.grade_level else 'Not set'}",
                f"Academic year: {education.academic_year if education and education.academic_year else 'Not set'}",
                f"Admission date: {child.admission_date:%d %b %Y}",
            ]
        return "\n".join(lines)

    if wants_class:
        if education:
            teacher_name = (
                education.class_teacher.full_name
                if education.class_teacher else "Not assigned"
            )
            if roman_urdu:
                return "\n".join([
                    "Aapki My Class ki maloomat:",
                    f"Class: {education.get_grade_level_display() or 'Not set'}",
                    f"Academic year: {education.academic_year or 'Not set'}",
                    f"Roll number: {education.roll_number or 'Not set'}",
                    f"Class teacher: {teacher_name}",
                ])
            return "\n".join([
                "Your My Class information:",
                f"Class: {education.get_grade_level_display() or 'Not set'}",
                f"Academic year: {education.academic_year or 'Not set'}",
                f"Roll number: {education.roll_number or 'Not set'}",
                f"Class teacher: {teacher_name}",
            ])
        return "No class information has been recorded yet." if not roman_urdu else "Abhi aapki class ki koi maloomat recorded nahi hai."

    if wants_results:
        if roman_urdu:
            lines = ["Aapke recorded My Results:"]
        else:
            lines = ["Your recorded My Results:"]
        if not results.exists():
            lines.append("No results have been recorded yet." if not roman_urdu else "Abhi koi result recorded nahi hai.")
        else:
            for item in results[:10]:
                subject = item.course.title if item.course else "Course"
                term = item.get_term_display() if item.term else "Term not recorded"
                grade = item.grade or "Grade not recorded"
                feedback = item.remarks or "No teacher feedback"
                lines.append(f"- {subject} | {term} | Score: {score_text(item.score)} | Grade: {grade} | Feedback: {feedback}")
        return "\n".join(lines)

    if wants_attendance:
        if roman_urdu:
            lines = [
                f"Aapki attendance: {attendance_percent}% "
                f"({attendance_totals['attended']} attended days out of {attendance_totals['total']}).",
                "Recent attendance:",
            ]
        else:
            lines = [
                f"Your attendance: {attendance_percent}% "
                f"({attendance_totals['attended']} attended days out of {attendance_totals['total']}).",
                "Recent attendance:",
            ]
        recent = attendances[:10]
        if not recent:
            lines.append("No attendance records have been recorded." if not roman_urdu else "Abhi koi attendance record nahi hai.")
        else:
            lines.extend([
                f"- {item.date:%d %b %Y}: {item.get_status_display()}"
                for item in recent
            ])
        return "\n".join(lines)

    if wants_health:
        if roman_urdu:
            lines = [
                f"Health status: {child.get_health_status_display()}",
            ]
        else:
            lines = [f"Health status: {child.get_health_status_display()}"]
        if latest_health:
            lines.append(f"Latest vaccination status: {latest_health.get_vaccinations_display()}")
            next_checkup = upcoming_checkups.first()
            lines.append(
                f"Next check-up: {next_checkup.next_checkup:%d %b %Y}"
                if next_checkup and next_checkup.next_checkup else "Next check-up: Not scheduled"
            )
            lines.append("Check-up history:")
            for record in health_records[:12]:
                last = record.last_checkup.strftime("%d %b %Y")
                next_date = record.next_checkup.strftime("%d %b %Y") if record.next_checkup else "Not scheduled"
                lines.append(
                    f"- {record.get_record_type_display()} | Last: {last} | Next: {next_date} | "
                    f"Vaccinations: {record.get_vaccinations_display()}"
                )
        else:
            lines.append("No health or check-up record has been saved yet." if not roman_urdu else "Abhi koi health ya check-up record save nahi hai.")
        return "\n".join(lines)

    if wants_meals:
        week_start = today - timedelta(days=today.weekday())
        week_meals = meals.filter(date__gte=week_start, date__lte=today)
        completed = week_meals.filter(status__in=["ate_fully", "partially_ate"]).count()
        if roman_urdu:
            lines = [f"Is week ki meal updates: {completed} completed out of {week_meals.count()}."]
            lines.append("Recent meal history:")
        else:
            lines = [f"Meals completed this week: {completed} out of {week_meals.count()} updates."]
            lines.append("Recent meal history:")
        if meals.exists():
            for item in meals[:10]:
                lines.append(
                    f"- {item.date:%d %b %Y} | {item.get_meal_type_display()} | "
                    f"{item.scheduled_food} | {item.get_status_display()}"
                )
        else:
            lines.append("No meal updates have been recorded.")
        if allergy:
            lines.append(f"Food allergies: {allergy.allergies or 'None recorded'}")
            lines.append(f"Dietary restrictions: {allergy.dietary_restrictions or 'None recorded'}")
        else:
            lines.append("Food allergies: None recorded")
            lines.append("Dietary restrictions: None recorded")
        return "\n".join(lines)

    if wants_overview:
        week_start = today - timedelta(days=today.weekday())
        week_meals = meals.filter(date__gte=week_start, date__lte=today)
        completed_meals = week_meals.filter(status__in=["ate_fully", "partially_ate"]).count()
        recent_result_count = results.count()
        if roman_urdu:
            lines = [
                f"{child.full_name} ki Child Portal summary:",
                f"Child ID: {child.child_id}",
                f"Class: {education.get_grade_level_display() if education and education.grade_level else 'Not set'}",
                f"Academic year: {education.academic_year if education and education.academic_year else 'Not set'}",
                f"Attendance: {attendance_percent}% ({attendance_totals['attended']} attended days out of {attendance_totals['total']})",
                f"Learning results: {recent_result_count} recorded",
                f"Health status: {child.get_health_status_display()}",
                f"Meals this week: {completed_meals} of {week_meals.count()} updates",
            ]
        else:
            lines = [
                f"{child.full_name} Child Portal summary:",
                f"Child ID: {child.child_id}",
                f"Class: {education.get_grade_level_display() if education and education.grade_level else 'Not set'}",
                f"Academic year: {education.academic_year if education and education.academic_year else 'Not set'}",
                f"Attendance: {attendance_percent}% ({attendance_totals['attended']} attended days out of {attendance_totals['total']})",
                f"Learning results: {recent_result_count} recorded",
                f"Health status: {child.get_health_status_display()}",
                f"Meals this week: {completed_meals} of {week_meals.count()} updates",
            ]
        return "\n".join(lines)

    return None


def _authorized_staff_reply(request, staff_kind, message):
    """Answer staff-position data that is visible in the signed-in staff workspace."""
    if not request.user.is_authenticated:
        return None

    from django.db.models import Avg, Count, Q
    from django.utils import timezone
    from accounts.models import AccountProfile
    from children.models import Attendance, Child, EducationResult, HealthRecord
    from meals.models import MealRecord
    from staff_management.access import get_active_staff_member
    from staff_management.coverage import children_for_staff
    from staff_management.models import (
        CareIncident,
        LeaveRequest,
        SalaryRecord,
        StaffCoverage,
    )

    staff = get_active_staff_member(request.user)
    if staff is None:
        return None

    text = message.casefold()
    roman_urdu = bool(re.search(r"[\u0600-\u06ff]", text) or re.search(
        r"\b(kya|kitny|kitne|kitni|kitna|mera|meri|mere|mujhe|batao|bataein|kaun|kon|hai|hain)\b",
        text,
    ))

    wants_dashboard = bool(re.search(r"\b(dashboard|overview|summary|home|start page)\b", text))
    wants_salary = bool(re.search(r"\b(salary|payroll|pay slip|payslip|amount|base salary|payment status)\b", text))
    wants_leave = bool(re.search(r"\b(leave|chutti|vacation|holiday)\b", text))
    wants_attendance = bool(re.search(r"\b(attendance|hazri|present|absent|late)\b", text))
    wants_results = bool(re.search(r"\b(result|results|marks|grade|grades|score|scores|remarks|feedback)\b", text))
    wants_students = bool(re.search(r"\b(student|students|children|child|bacha|bachay|bachon|class)\b", text))
    wants_health = bool(re.search(r"\b(health|medical|patient|patients|sehat|check.?up|vaccination|follow.?up)\b", text))
    wants_incidents = bool(re.search(r"\b(incident|incidents|injury|safety|care report|alert)\b", text))
    wants_meals = bool(re.search(r"\b(meal|meals|food|khana|diet|nutrition)\b", text))
    wants_courses = bool(re.search(r"\b(course|courses|subject|subjects|course assign|courses assign)\b", text))
    wants_daily_care = bool(re.search(r"\b(daily care|care log|care logs|hygiene|rest|mood|handover)\b", text))

    if re.search(r"\b(risk|risk score|risk assessment|wellbeing)\b", text):
        return "That information is outside the sections available to your staff position. Contact Admin if you need a risk review."

    today = timezone.localdate()

    if wants_salary:
        records = SalaryRecord.objects.filter(staff=staff).order_by("-year", "-month")[:12]
        if roman_urdu:
            lines = [f"{staff.full_name} ki salary/payroll history:"]
        else:
            lines = [f"{staff.full_name} salary and payroll summary:"]
        if not records:
            lines.append("No salary record has been saved." if not roman_urdu else "Abhi koi salary record save nahi hai.")
        else:
            for record in records:
                net = record.net_salary
                paid = record.amount_paid or 0
                lines.append(
                    f"- {record.month:02d}/{record.year}: Net PKR {net:,.2f}, "
                    f"status {record.get_payment_status_display()}, "
                    f"paid PKR {paid:,.2f}"
                )
        return "\n".join(lines)

    if wants_leave:
        leaves = LeaveRequest.objects.filter(staff=staff).order_by("-created_at")
        if roman_urdu:
            lines = [f"{staff.full_name} ki leave requests:"]
        else:
            lines = [f"{staff.full_name} leave requests:"]
        if not leaves:
            lines.append("No leave request has been saved." if not roman_urdu else "Abhi koi leave request save nahi hai.")
        else:
            for leave in leaves[:12]:
                lines.append(
                    f"- {leave.get_leave_type_display()} | "
                    f"{leave.start_date:%d %b %Y} to {leave.end_date:%d %b %Y} | "
                    f"{leave.get_status_display()} | {leave.days_count} day(s)"
                )
        return "\n".join(lines)

    if staff_kind == "teacher":
        from staff_management.coverage import education_records_for_teacher
        from children.models import Course
        records = education_records_for_teacher(staff, today).select_related("child", "class_teacher").order_by("child__full_name")
        children = Child.objects.filter(pk__in=records.values("child_id")).distinct()
        results = EducationResult.objects.filter(
            teacher=staff,
            child__in=children,
        ).select_related("child", "course").order_by("-created_at")

        if wants_courses:
            recorded_courses = Course.objects.filter(results__teacher=staff).distinct().order_by("code")
            available_courses = Course.objects.order_by("code")
            lines = [f"{staff.full_name} course summary:"]
            if recorded_courses:
                lines.append("Courses with recorded results:")
                for course in recorded_courses:
                    result_count = results.filter(course=course).count()
                    student_count = results.filter(course=course).values("child").distinct().count()
                    lines.append(
                        f"- {course.title} ({course.code}): "
                        f"{student_count} assigned student(s), {result_count} recorded result(s)"
                    )
            else:
                lines.append("No course result has been recorded under this teacher yet.")
            lines.append("Courses available in the Results form:")
            lines.extend([
                f"- {course.title} ({course.code})"
                for course in available_courses
            ])
            if not available_courses:
                lines.append("- No courses are configured")
            return "\n".join(lines)

        if wants_dashboard:
            average = results.aggregate(avg=Avg("score"))["avg"] or 0
            return (
                f"Teacher dashboard summary: {records.count()} assigned students, "
                f"{results.count()} recorded results, average score {average:.2f}%."
            )

        if wants_attendance:
            if re.search(r"\btoday|aj|aaj\b", text):
                attendances = Attendance.objects.filter(child__in=children, date=today)
                present = attendances.filter(status__in=["present", "late"]).count()
                absent = attendances.filter(status="absent").count()
                leave = attendances.filter(status="leave").count()
                return (
                    f"{today:%d %b %Y} attendance: {attendances.count()} records — "
                    f"{present} present/late, {absent} absent, {leave} leave."
                )
            child = _find_named_child(children, message)
            if child:
                rows = Attendance.objects.filter(child=child).order_by("-date")[:10]
                if roman_urdu:
                    lines = [f"{child.full_name} ki recent attendance:"]
                else:
                    lines = [f"{child.full_name} recent attendance:"]
                lines.extend([
                    f"- {row.date:%d %b %Y}: {row.get_status_display()}"
                    for row in rows
                ] or ["No attendance records."])
                return "\n".join(lines)
            return (
                f"You have {records.count()} assigned students. "
                "Ask for a named student's attendance or open Attendance to record today's class attendance."
            )

        if wants_results:
            child = _find_named_child(children, message)
            if child:
                rows = results.filter(child=child)[:10]
                lines = [f"{child.full_name} recorded results:"]
                if not rows:
                    lines.append("No results have been recorded.")
                else:
                    for row in rows:
                        subject = row.course.title if row.course else "Course"
                        score = f"{row.score.normalize():f}%" if row.score is not None else "not recorded"
                        lines.append(
                            f"- {subject} | {row.get_term_display() if row.term else 'Term not recorded'} | "
                            f"{score} | {row.grade or 'Grade not recorded'} | "
                            f"{row.remarks or 'No feedback'}"
                        )
                return "\n".join(lines)
            average = results.aggregate(avg=Avg("score"))["avg"] or 0
            return (
                f"Assigned students: {records.count()}. "
                f"Recorded results: {results.count()}. Average score: {average:.2f}%."
            )

        if wants_students or wants_dashboard:
            child = _find_named_child(children, message)
            if child:
                record = records.filter(child=child).first()
                lines = [
                    f"{child.full_name} ({child.child_id})",
                    f"Class: {record.get_grade_level_display() if record and record.grade_level else 'Not set'}",
                    f"Roll number: {record.roll_number if record and record.roll_number else 'Not set'}",
                    f"Health status: {child.get_health_status_display()}",
                ]
                return "\n".join(lines)
            names = list(children.values_list("full_name", "child_id").order_by("full_name")[:50])
            return (
                f"You have {records.count()} assigned students.\n"
                + "\n".join([f"- {name} ({code})" for name, code in names])
            )

    if staff_kind == "doctor":
        from staff_management.coverage import children_for_staff
        children = children_for_staff(staff, StaffCoverage.ROLE_DOCTOR, today).distinct()
        health_records = HealthRecord.objects.filter(child__in=children).select_related("child").order_by("-last_checkup")

        if wants_dashboard:
            critical = health_records.filter(priority_level="critical").count()
            open_incidents = CareIncident.objects.filter(
                child__in=children,
                status="open",
            ).count()
            overdue = health_records.filter(
                follow_up_status="pending",
                follow_up_due__lt=today,
            ).count()
            return (
                f"Doctor dashboard: {children.count()} assigned patients, "
                f"{critical} critical health records, {overdue} overdue follow-ups, "
                f"{open_incidents} open care incidents."
            )

        child = _find_named_child(children, message)
        if wants_health or wants_dashboard or child:
            if child:
                latest = child.health_records.first()
                lines = [
                    f"{child.full_name} health summary:",
                    f"Health status: {child.get_health_status_display()}",
                    f"Priority: {child.get_priority_level_display()}",
                ]
                if latest:
                    lines.extend([
                        f"Latest: {latest.get_record_type_display()} on {latest.last_checkup:%d %b %Y}",
                        f"Status: {latest.get_status_display()}",
                        f"Clinical priority: {latest.get_priority_level_display()}",
                        f"Vaccinations: {latest.get_vaccinations_display()}",
                    ])
                    if latest.next_checkup:
                        lines.append(f"Next check-up: {latest.next_checkup:%d %b %Y}")
                    if latest.weight:
                        lines.append(f"Weight: {latest.weight}")
                    if latest.height:
                        lines.append(f"Height: {latest.height}")
                    if latest.temperature_c is not None:
                        lines.append(f"Temperature: {latest.temperature_c} C")
                    if latest.current_medications:
                        lines.append(f"Medications: {latest.current_medications}")
                    if latest.allergies:
                        lines.append(f"Allergies: {latest.allergies}")
                    if latest.symptoms:
                        lines.append(f"Symptoms: {latest.symptoms}")
                    if latest.diagnosis:
                        lines.append(f"Diagnosis: {latest.diagnosis}")
                    if latest.treatment_plan:
                        lines.append(f"Treatment plan: {latest.treatment_plan}")
                    if latest.follow_up_due:
                        lines.append(
                            f"Follow-up: {latest.get_follow_up_status_display()} "
                            f"(due {latest.follow_up_due:%d %b %Y})"
                        )
                else:
                    lines.append("No health record has been saved.")
                return "\n".join(lines)

            names = list(children.values_list("full_name", "child_id").order_by("full_name")[:50])
            return (
                f"You have {children.count()} assigned patients.\n"
                + "\n".join([f"- {name} ({code})" for name, code in names])
            )

        if wants_incidents:
            incidents = CareIncident.objects.filter(child__in=children).select_related("child").order_by("-created_at")
            open_count = incidents.filter(status="open").count()
            return (
                f"{open_count} open care incidents; {incidents.count()} total incidents for your assigned patients."
            )

    if staff_kind == "caretaker":
        from staff_management.coverage import children_for_staff
        from meals.models import MealRecord, MealSchedule, ChildAllergy
        from staff_management.models import DailyCareLog
        children = children_for_staff(staff, StaffCoverage.ROLE_CARETAKER, today).distinct()
        child = _find_named_child(children, message)

        if wants_dashboard:
            open_incidents = CareIncident.objects.filter(child__in=children, status="open").count()
            todays_meals = MealRecord.objects.filter(child__in=children, date=today)
            return (
                f"Caretaker dashboard: {children.count()} assigned children, "
                f"{todays_meals.count()} today's meal records, "
                f"{todays_meals.filter(status='refused').count()} refused meals, "
                f"{open_incidents} open incidents."
            )

        if wants_meals:
            child = _find_named_child(children, message)
            if child:
                allergy = ChildAllergy.objects.filter(child=child).first()
                rows = MealRecord.objects.filter(child=child).order_by("-date", "meal_type")[:10]
                lines = [f"{child.full_name} meal information:"]
                if rows:
                    for row in rows:
                        lines.append(
                            f"- {row.date:%d %b %Y} | {row.get_meal_type_display()} | "
                            f"{row.scheduled_food} | {row.get_status_display()}"
                        )
                else:
                    lines.append("No meal records have been saved.")
                if allergy:
                    lines.append(f"Allergies: {allergy.allergies or 'None recorded'}")
                    lines.append(f"Dietary restrictions: {allergy.dietary_restrictions or 'None recorded'}")
                else:
                    lines.append("Allergies: None recorded")
                    lines.append("Dietary restrictions: None recorded")
                return "\n".join(lines)

            today_meals = MealRecord.objects.filter(child__in=children, date=today)
            schedules = MealSchedule.objects.filter(is_active=True).order_by("day", "meal_type")
            lines = [
                f"Assigned children: {children.count()}",
                f"Today's meal records: {today_meals.count()}",
                f"Refused: {today_meals.filter(status='refused').count()}",
                f"Ate fully: {today_meals.filter(status='ate_fully').count()}",
                f"Partially ate: {today_meals.filter(status='partially_ate').count()}",
                f"Active meal schedule entries: {schedules.count()}",
            ]
            for schedule in schedules[:20]:
                lines.append(
                    f"- {schedule.get_day_display()} | {schedule.get_meal_type_display()} | {schedule.food_items}"
                )
            return "\n".join(lines)

        if wants_daily_care:
            child = _find_named_child(children, message)
            care_logs = DailyCareLog.objects.filter(
                child__in=children,
                caretaker=staff,
            ).select_related("child").order_by("-date", "-pk")
            if child:
                care_logs = care_logs.filter(child=child)
                lines = [f"{child.full_name} daily care logs:"]
            else:
                lines = ["Your assigned children's daily care logs:"]
            if care_logs:
                for log in care_logs[:12]:
                    lines.append(
                        f"- {log.date:%d %b %Y} | {log.child.full_name} | "
                        f"Hygiene: {log.get_hygiene_status_display()} | "
                        f"Rest: {log.get_rest_status_display()} | "
                        f"Mood: {log.get_mood_display()} | "
                        f"Notes: {log.notes or 'None'}"
                    )
            else:
                lines.append("No daily care logs have been recorded.")
            return "\n".join(lines)

        if wants_students:
            child = _find_named_child(children, message)
            if child:
                record = getattr(child, "education_record", None)
                lines = [
                    f"{child.full_name} ({child.child_id})",
                    f"Class: {record.get_grade_level_display() if record and record.grade_level else 'Not set'}",
                    f"Health status: {child.get_health_status_display()}",
                ]
                return "\n".join(lines)
            names = list(children.values_list("full_name", "child_id").order_by("full_name")[:50])
            return (
                f"You have {children.count()} assigned children.\n"
                + "\n".join([f"- {name} ({code})" for name, code in names])
            )

        if wants_health or child:
            if child:
                latest = child.health_records.first()
                allergies = getattr(child, "allergies", None)
                lines = [
                    f"{child.full_name} health summary:",
                    f"Health status: {child.get_health_status_display()}",
                    f"Priority: {child.get_priority_level_display()}",
                    f"Allergies: {allergies.allergies if allergies and allergies.allergies else 'None recorded'}",
                    f"Dietary restrictions: {allergies.dietary_restrictions if allergies and allergies.dietary_restrictions else 'None recorded'}",
                ]
                if latest:
                    lines.extend([
                        f"Latest: {latest.get_record_type_display()} on {latest.last_checkup:%d %b %Y}",
                        f"Vaccinations: {latest.get_vaccinations_display()}",
                        f"Next check-up: {latest.next_checkup:%d %b %Y}" if latest.next_checkup else "Next check-up: Not scheduled",
                        f"Follow-up: {latest.get_follow_up_status_display()}",
                    ])
                else:
                    lines.append("No health record has been saved.")
                return "\n".join(lines)
            names = list(children.values_list("full_name", "child_id").order_by("full_name")[:50])
            return (
                f"You have {children.count()} assigned children.\n"
                + "\n".join([f"- {name} ({code})" for name, code in names])
            )

        if wants_results or wants_attendance:
            period_start = today - timedelta(days=29)
            rows = children.select_related("education_record").annotate(
                attendance_days=Count(
                    "attendances",
                    filter=Q(attendances__date__gte=period_start, attendances__date__lte=today),
                ),
                present_days=Count(
                    "attendances",
                    filter=Q(attendances__date__gte=period_start, attendances__date__lte=today, attendances__status__in=("present", "late")),
                ),
            ).order_by("full_name")
            lines = ["Assigned children education/attendance summary:"]
            for item in rows:
                rate = round(item.present_days * 100 / item.attendance_days, 1) if item.attendance_days else None
                grade = getattr(item.education_record, "get_grade_level_display", lambda: "Not set")() if hasattr(item, "education_record") else "Not set"
                lines.append(f"- {item.full_name}: {grade}; attendance {rate if rate is not None else 'not recorded'}%")
            return "\n".join(lines)

        if wants_meals:
            meals = MealRecord.objects.filter(child__in=children).order_by("-date", "meal_type")
            today_meals = meals.filter(date=today)
            return (
                f"{today_meals.count()} meal records are saved for today across {children.count()} assigned children; "
                f"{today_meals.filter(status='refused').count()} were marked refused."
            )

        if wants_incidents:
            incidents = CareIncident.objects.filter(child__in=children).select_related("child").order_by("-created_at")
            return (
                f"{incidents.filter(status='open').count()} open incidents; "
                f"{incidents.count()} total incidents for assigned children."
            )

    return None


def _find_named_child(queryset, message):
    """Match an explicit child ID or full name; never return an arbitrary child."""
    text = message.casefold()
    for child in queryset.only("pk", "full_name", "child_id").all():
        name = child.full_name.casefold().strip()
        child_id = child.child_id.casefold().strip()
        if (child_id and re.search(r"(?<![a-z0-9])" + re.escape(child_id) + r"(?![a-z0-9])", text)):
            return child
        if name and re.search(r"(?<![\w])" + re.escape(name) + r"(?![\w])", text):
            return child
    return None


def local_record_reply(request, message):
    """Give only role-authorized record summaries or navigation instructions."""
    if not is_record_lookup(message):
        return None
    role, staff_kind = _role_and_staff_kind(request)
    text = message.casefold()
    if role == AccountProfile.ROLE_STAFF:
        staff_reply = _authorized_staff_reply(request, staff_kind, message)
        if staff_reply is not None:
            return staff_reply
    identity_request = bool(re.search(
        r"\b(who is|kon ha|kon hai|kaun hai|kis ko|identity|profile|naam|name)\b",
        text,
    ))
    education_request = bool(re.search(
        r"education|school|taleem|result|nateeja|marks|grade|academic|class|exam|"
        r"attendance|hazri|performance|progress|پڑہ?ائی|تعلیم|نتیجہ|حاضری",
        text,
    ))
    if identity_request:
        authorized_identity_reply = _authorized_identity_reply(request, role, staff_kind, message)
        if authorized_identity_reply is not None:
            return authorized_identity_reply
    if education_request:
        authorized_education_reply = _authorized_education_reply(request, role, staff_kind, message)
        if authorized_education_reply is not None:
            return authorized_education_reply
    if role == AccountProfile.ROLE_ADMIN:
        admin_reply = _authorized_admin_summary_reply(request, message)
        if admin_reply is not None:
            return admin_reply
    health_request = bool(re.search(
        r"health|medical|sehat|sihat|tabiyat|wellbeing|illness|diagnos|symptom|"
        r"medicin|vaccin|allerg|check.?up|blood|temperature|weight|height|"
        r"صحت|طبی|علاج|دوا",
        text,
    ))
    if health_request:
        authorized_health_reply = _authorized_health_reply(request, role, staff_kind, message)
        if authorized_health_reply is not None:
            return authorized_health_reply
    if re.search(r"[\u0600-\u06ff]", message):
        return _urdu_navigation(role, staff_kind, _record_area(message))
    if re.search(r"\b(kya|ka|ki|ke|bach\w*|sehat|batao|bataein|mujhe|kahan|hai|hain|mera|meri)\b", message, re.I):
        return _roman_urdu_navigation(role, staff_kind, _record_area(message))
    return _navigation_for(role, staff_kind, _record_area(message))
