from dataclasses import dataclass


@dataclass(frozen=True)
class ReportDefinition:
    slug: str
    title: str
    description: str
    icon: str
    filters: tuple[str, ...]
    builder: str


REPORT_DEFINITIONS = (
    ReportDefinition(
        'monthly-progress',
        'Monthly Progress Report',
        'Review child admissions, attendance, health follow-ups, meals, and sponsorship activity for a month.',
        'bi bi-file-earmark-bar-graph',
        ('month', 'year'),
        'monthly_progress',
    ),
    ReportDefinition(
        'children-demographics',
        'Children Demographics',
        'View child population breakdowns by age, gender, education, health, and sponsorship status.',
        'bi bi-pie-chart',
        ('as_of_date',),
        'children_demographics',
    ),
    ReportDefinition(
        'health-summary',
        'Health Summary Report',
        'Review health activity, follow-ups, and care priorities without exposing diagnosis details.',
        'bi bi-heart-pulse',
        ('start_date', 'end_date', 'health_status', 'priority'),
        'health_summary',
    ),
    ReportDefinition(
        'education-performance',
        'Education Performance',
        'Review scores and recorded attendance by student, class, course, and teacher.',
        'bi bi-graph-up',
        ('start_date', 'end_date', 'academic_year', 'grade', 'course', 'teacher'),
        'education_performance',
    ),
    ReportDefinition(
        'financial',
        'Financial Report',
        'Review completed donations and verified sponsor payments, with pending and failed amounts separated.',
        'bi bi-cash-coin',
        ('start_date', 'end_date', 'status'),
        'financial',
    ),
    ReportDefinition(
        'sponsorship-impact',
        'Sponsorship Impact',
        'Review sponsorships, verified contributions, attendance, and meal activity for a period.',
        'bi bi-heart',
        ('start_date', 'end_date', 'status'),
        'sponsorship_impact',
    ),
    ReportDefinition(
        'staff-performance',
        'Staff Performance',
        'Review staff attendance, leave, coverage, and payroll period totals.',
        'bi bi-person-badge',
        ('start_date', 'end_date', 'department', 'role'),
        'staff_performance',
    ),
    ReportDefinition(
        'annual-summary',
        'Annual Summary',
        'Review the year\'s monthly trends across children, care, education, meals, finance, and sponsorships.',
        'bi bi-calendar-check',
        ('year',),
        'annual_summary',
    ),
)

REPORTS_BY_SLUG = {report.slug: report for report in REPORT_DEFINITIONS}
