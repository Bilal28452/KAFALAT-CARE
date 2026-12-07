"""Permission checked, local answers for child record questions in the chatbot."""
import re

from accounts.models import AccountProfile


RECORD_TERMS = re.compile(
    r"\b(record|records|report|reports|result|results|health|medical|education|"
    r"attendance|meal|dietary|incident|latest|most recent|student information|child information)\b",
    re.IGNORECASE,
)
HOW_TO_TERMS = re.compile(
    r"\b(how|where|method|steps|process|navigate|find|kahan|kaise|kaisay|kese|kesy|kesay|karun|karon)\b|\bkis\s+tarah\b",
    re.IGNORECASE,
)
CHILD_REF = re.compile(
    r"(?:\b(?:for|of|about)\s+(?:the\s+)?(?:child|student)\s+(?:id\s+)?|"
    r"\b(?:child|student)\s+id\s+)(.+?)\s*[?.!]*$",
    re.I,
)
CHILD_ID_PATTERN = re.compile(r"\b(?=[A-Za-z0-9_-]*[A-Za-z])[A-Za-z0-9][A-Za-z0-9_-]*(?:-[A-Za-z0-9_-]+)+\b")


def _is_record_lookup(message):
    has_specific_id = bool(CHILD_ID_PATTERN.search(message))
    asks_for_child_info = has_specific_id and bool(re.search(r"\b(info|information|details|profile|data|give|show|tell|latest)\b", message, re.I))
    return bool((RECORD_TERMS.search(message) or asks_for_child_info) and not HOW_TO_TERMS.search(message))


def is_record_lookup(message):
    return _is_record_lookup(message)


def _choice(instance, field):
    return getattr(instance, f"get_{field}_display")()


def _requested_domains(text):
    """Choose the requested record domain, ignoring a stray comparison mention."""
    patterns = {
        "health": re.compile(r"\b(?:health|hatlh|helth|heath|halth|medical|sehat|sihat|check[ -]?up|vaccin\w*)\b", re.I),
        "education": re.compile(r"\b(?:education|aducation|aducatoin|educaton|eduction|educational|school|taleem|result|grades?|marks|score|academic)\b", re.I),
        "attendance": re.compile(r"\battendance\b", re.I),
        "meals": re.compile(r"\b(?:meal|dietary|allerg\w*)\b", re.I),
        "incidents": re.compile(r"\bincident\b", re.I),
    }
    mentions = sorted(
        (match.start(), name, match.end())
        for name, pattern in patterns.items()
        for match in pattern.finditer(text)
    )
    domains = {name for _, name, _ in mentions}
    if len(domains) > 1:
        first, second = mentions[0], next(item for item in mentions[1:] if item[1] != mentions[0][1])
        connector = text[first[2]:second[0]]
        explicitly_multiple = re.search(r"\b(?:and|also|both|all|aur|as well as)\b|&", connector, re.I)
        if not explicitly_multiple:
            domains = {first[1]}
    return domains


def _record_reply(child, message, allowed_domains=None, staff_member=None, staff_kind=None):
    from children.models import Attendance, EducationRecord, EducationResult, HealthRecord
    from meals.models import ChildAllergy, MealRecord
    from staff_management.models import CareIncident

    text = message.lower()
    domains = _requested_domains(text)
    health = "health" in domains
    education = "education" in domains
    attendance = "attendance" in domains
    meals = "meals" in domains
    incidents = "incidents" in domains
    items = []
    if health:
        record = HealthRecord.objects.filter(child=child).order_by("-last_checkup", "-pk").first()
        if record:
            detail = [f"{_choice(record, 'record_type')} on {record.last_checkup}", f"status: {_choice(record, 'status')}"]
            for label, value in (("weight", record.weight), ("height", record.height), ("temperature (°C)", record.temperature_c),
                                 ("blood type", record.blood_type), ("vaccinations", _choice(record, 'vaccinations')),
                                 ("medications", record.current_medications), ("allergies", record.allergies),
                                 ("medical history", record.medical_history), ("symptoms", record.symptoms),
                                 ("diagnosis", record.diagnosis), ("treatment plan", record.treatment_plan),
                                 ("doctor", record.doctor_name), ("next check-up", record.next_checkup),
                                 ("follow-up due", record.follow_up_due), ("follow-up status", _choice(record, 'follow_up_status')),
                                 ("guardian notes", record.notes_for_guardian)):
                if value:
                    normalized = re.sub(r"^DEMO-SEED:\s*", "", str(value), flags=re.I)
                    detail.append(f"{label}: {normalized}")
            items.append((record.last_checkup, "Health", "; ".join(detail)))
    if education:
        results = EducationResult.objects.filter(child=child)
        if staff_kind == "teacher":
            results = results.filter(teacher=staff_member)
        result = results.select_related("course").order_by("-created_at", "-pk").first()
        if result:
            detail = [f"{result.course.title if result.course else 'Subject not set'}; {_choice(result, 'term') or 'term not set'}"]
            if result.score is not None:
                detail.append(f"score: {result.score}%")
            if result.grade:
                detail.append(f"grade: {result.grade}")
            if result.remarks:
                detail.append(f"remarks: {result.remarks}")
            items.append((result.created_at.date(), "Education result", "; ".join(detail)))
        profile = EducationRecord.objects.filter(child=child).select_related("class_teacher").first()
        if profile:
            detail = [f"grade: {_choice(profile, 'grade_level') or 'not set'}", f"academic year: {profile.academic_year}", f"attendance: {profile.attendance_percent}%"]
            if profile.class_teacher:
                detail.append(f"class teacher: {profile.class_teacher.user.get_full_name() or profile.class_teacher.user.username}")
            items.append((profile.updated_at.date(), "Education profile", "; ".join(detail)))
    if attendance:
        record = Attendance.objects.filter(child=child).order_by("-date", "-pk").first()
        if record:
            items.append((record.date, "Attendance", f"{_choice(record, 'status')}; {record.remarks or 'no remarks'}"))
    if meals:
        meal = MealRecord.objects.filter(child=child).order_by("-date", "-pk").first()
        if meal:
            items.append((meal.date, "Meal", f"{_choice(meal, 'meal_type')}: {meal.scheduled_food}; {_choice(meal, 'status')}; notes: {meal.activity_notes or 'none'}"))
        allergy = ChildAllergy.objects.filter(child=child).first()
        if allergy and (allergy.allergies or allergy.dietary_restrictions or allergy.notes):
            items.append((allergy.updated_at.date(), "Dietary notes", f"allergies: {allergy.allergies or 'none recorded'}; restrictions: {allergy.dietary_restrictions or 'none recorded'}; notes: {allergy.notes or 'none'}"))
    if incidents:
        incident_records = CareIncident.objects.filter(child=child)
        if staff_kind == "doctor":
            from staff_management.coverage import doctor_incidents_for_staff
            incident_records = doctor_incidents_for_staff(staff_member).filter(child=child)
        elif staff_kind == "caretaker":
            incident_records = incident_records.filter(reported_by=staff_member)
        incident = incident_records.order_by("-created_at", "-pk").first()
        if incident:
            detail = f"{_choice(incident, 'category')}; severity: {_choice(incident, 'severity')}; status: {_choice(incident, 'status')}; description: {incident.description}"
            if incident.immediate_action:
                detail += f"; immediate action: {incident.immediate_action}"
            if incident.review_notes:
                detail += f"; review notes: {incident.review_notes}"
            items.append((incident.created_at.date(), "Care incident", detail))
    all_domains = not (health or education or attendance or meals or incidents)
    if all_domains:
        candidates = []
        h = HealthRecord.objects.filter(child=child).order_by("-last_checkup", "-pk").first()
        education_results = EducationResult.objects.filter(child=child)
        if staff_kind == "teacher":
            education_results = education_results.filter(teacher=staff_member)
        e = education_results.order_by("-created_at", "-pk").first()
        ep = EducationRecord.objects.filter(child=child).first()
        a = Attendance.objects.filter(child=child).order_by("-date", "-pk").first()
        m = MealRecord.objects.filter(child=child).order_by("-date", "-pk").first()
        incident_records = CareIncident.objects.filter(child=child)
        if staff_kind == "doctor":
            from staff_management.coverage import doctor_incidents_for_staff
            incident_records = doctor_incidents_for_staff(staff_member).filter(child=child)
        elif staff_kind == "caretaker":
            incident_records = incident_records.filter(reported_by=staff_member)
        i = incident_records.order_by("-created_at", "-pk").first()
        allergy = ChildAllergy.objects.filter(child=child).first()
        visible_domains = allowed_domains or {"health", "education", "attendance", "meals", "incidents"}
        if h and "health" in visible_domains: candidates.append((h.last_checkup, "Health", f"{_choice(h, 'record_type')}; status: {_choice(h, 'status')}"))
        if e and "education" in visible_domains and (staff_kind != "teacher" or e.teacher_id == staff_member.pk): candidates.append((e.created_at.date(), "Education result", f"{e.course.title if e.course else 'Subject not set'}; score: {e.score if e.score is not None else 'not recorded'}; grade: {e.grade or 'not recorded'}"))
        if ep and "education" in visible_domains: candidates.append((ep.updated_at.date(), "Education profile", f"grade: {_choice(ep, 'grade_level') or 'not set'}; academic year: {ep.academic_year}"))
        if a and "attendance" in visible_domains: candidates.append((a.date, "Attendance", _choice(a, 'status')))
        if m and "meals" in visible_domains: candidates.append((m.date, "Meal", f"{_choice(m, 'meal_type')}: {_choice(m, 'status')}; {m.scheduled_food}"))
        if i and "incidents" in visible_domains and (staff_kind != "caretaker" or i.reported_by_id == staff_member.pk): candidates.append((i.created_at.date(), "Care incident", f"{_choice(i, 'category')}; {_choice(i, 'status')}; {i.description}"))
        if allergy and "meals" in visible_domains and (allergy.allergies or allergy.dietary_restrictions or allergy.notes):
            candidates.append((allergy.updated_at.date(), "Dietary notes", f"allergies: {allergy.allergies or 'none recorded'}; restrictions: {allergy.dietary_restrictions or 'none recorded'}"))
        items = candidates
    if not items:
        return f"No {('health' if health else 'education' if education else 'attendance' if attendance else 'matching')} record is currently available for {child.full_name} ({child.child_id})."
    items.sort(key=lambda entry: entry[0], reverse=True)
    if all_domains:
        latest_domain = items[0][1].lower()
        domain_query = {
            "health": "health record",
            "education result": "education result",
            "education profile": "education record",
            "attendance": "attendance record",
            "meal": "meal record",
            "dietary notes": "dietary record",
            "care incident": "incident report",
        }.get(latest_domain, "record")
        return _record_reply(child, f"most recent {domain_query}", allowed_domains, staff_member, staff_kind)
    answer = f"Most recent record for {child.full_name} ({child.child_id}): " + " | ".join(
        f"{domain} ({date}): {detail}" for date, domain, detail in items
    )
    sections = []
    if staff_kind == "teacher":
        if education:
            sections.append("Results or My Students")
        if attendance:
            sections.append("Attendance")
        portal = "staff portal"
    elif staff_kind == "doctor":
        if health:
            sections.append("My Patients")
        if incidents:
            sections.append("Care Incidents")
        portal = "staff portal"
    elif staff_kind == "caretaker":
        if health:
            sections.append("Health Tracking")
        if education:
            sections.append("Education Tracking")
        if attendance:
            sections.append("Education Tracking")
        if meals:
            sections.append("Daily Care")
        if incidents:
            sections.append("Incident Reports")
        portal = "staff portal"
    else:
        if health:
            sections.append("Health")
        if education or attendance:
            sections.append("Education")
        if meals:
            sections.append("Meals")
        if incidents:
            sections.append("Children")
        if all_domains:
            sections = ["Health", "Education", "Meals", "Reports", "Children"]
        portal = "admin portal"
    sections = list(dict.fromkeys(sections))
    answer += f" For the full record, open the {portal}'s " + ", ".join(sections) + " section."
    return answer


def local_record_reply(request, message):
    """Return None for non-record questions; never send record lookups to the AI provider."""
    if not _is_record_lookup(message):
        return None
    profile = AccountProfile.objects.filter(user=request.user).only("role").first() if request.user.is_authenticated else None
    is_admin = request.user.is_authenticated and (request.user.is_superuser or (profile and profile.role == AccountProfile.ROLE_ADMIN))
    if not is_admin and (not profile or profile.role != AccountProfile.ROLE_STAFF):
        return "Specific child records are available only to administrators or staff assigned to that child."

    allowed_domains = None
    staff_member = None
    staff_kind = None
    children = None
    if not is_admin:
        from staff_management.access import get_active_staff_member, is_caretaker, is_doctor, is_teacher
        from staff_management.coverage import children_for_staff
        from staff_management.models import StaffCoverage

        staff_member = get_active_staff_member(request.user)
        if is_teacher(staff_member):
            staff_kind = "teacher"
            staff_role = StaffCoverage.ROLE_TEACHER
            allowed_domains = {"education", "attendance"}
        elif is_doctor(staff_member):
            staff_kind = "doctor"
            staff_role = StaffCoverage.ROLE_DOCTOR
            allowed_domains = {"health", "incidents"}
        elif is_caretaker(staff_member):
            staff_kind = "caretaker"
            staff_role = StaffCoverage.ROLE_CARETAKER
            allowed_domains = {"health", "education", "attendance", "meals", "incidents"}
        else:
            return "Only active teachers, doctors, or caretakers can look up records for their assigned children."
        children = children_for_staff(staff_member, staff_role)

    child_id_match = CHILD_ID_PATTERN.search(message)
    match = CHILD_REF.search(message)
    identifier = child_id_match.group(0).strip() if child_id_match else match.group(1).strip().strip('"\'') if match else None
    if not identifier:
        return "Would you like instructions for finding a record, or the most recent record for a particular student? Share the student's ID or exact name."
    from children.models import Child
    child_queryset = children if children is not None else Child.objects.all()
    child = child_queryset.filter(child_id__iexact=identifier).first()
    if child is None:
        matches = list(child_queryset.filter(full_name__iexact=identifier)[:2])
        if len(matches) > 1:
            return "More than one assigned student has that name. Please use the student's ID."
        child = matches[0] if matches else None
    if child is None:
        if not is_admin:
            return "No authorized child record matches that ID or exact name."
        return "No student matches that ID or exact name. Please check it and try again."

    if not is_admin:
        requested_domains = _requested_domains(message)
        if requested_domains - allowed_domains:
            return "Your staff portal does not provide chatbot access to that record type. I can show records available for your assigned role."
    from accounts.dashboard import record_audit_log
    record_audit_log(request, "CHATBOT_RECORD_QUERY", "Child Records", record_id=child.child_id,
                     details=f"{staff_kind.title() if staff_kind else 'Administrator'} requested a child record through the chatbot")
    return _record_reply(child, message, allowed_domains, staff_member, staff_kind)
