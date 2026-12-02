ROLE_CHOICES = (
    ('donor', 'Donor'),
    ('sponsor', 'Sponsor'),
    ('teacher', 'Teacher'),
    ('doctor', 'Doctor'),
    ('caretaker', 'Caretaker'),
)

CATEGORY_CHOICES_BY_ROLE = {
    'donor': (
        ('donation_payment', 'Donation or payment'),
        ('receipt', 'Receipt'),
        ('account', 'Account or access'),
        ('technical', 'Technical issue'),
        ('other', 'Other'),
    ),
    'sponsor': (
        ('sponsorship', 'Sponsorship or application'),
        ('payment', 'Sponsorship payment or receipt'),
        ('account', 'Account or access'),
        ('technical', 'Technical issue'),
        ('other', 'Other'),
    ),
    'teacher': (
        ('attendance_results', 'Attendance, results, or class records'),
        ('leave', 'Leave request'),
        ('payroll', 'Salary or payroll'),
        ('account', 'Account or access'),
        ('technical', 'Technical issue'),
        ('other', 'Other'),
    ),
    'doctor': (
        ('health_incident', 'Health record or incident workflow'),
        ('patient_access', 'Assigned patient access'),
        ('leave', 'Leave request'),
        ('payroll', 'Salary or payroll'),
        ('account', 'Account or access'),
        ('technical', 'Technical issue'),
        ('other', 'Other'),
    ),
    'caretaker': (
        ('incident', 'Incident report'),
        ('care_log', 'Daily care or meal log'),
        ('child_assignment', 'Child assignment or access'),
        ('leave', 'Leave request'),
        ('payroll', 'Salary or payroll'),
        ('account', 'Account or access'),
        ('technical', 'Technical issue'),
        ('other', 'Other'),
    ),
}

ALL_CATEGORY_CHOICES = tuple(dict(
    (choice[0], choice)
    for role_choices in CATEGORY_CHOICES_BY_ROLE.values()
    for choice in role_choices
).values())

STATUS_CHOICES = (
    ('open', 'New'),
    ('in_progress', 'In progress'),
    ('waiting_user', 'Waiting for user'),
    ('closed', 'Closed'),
)

PRIORITY_CHOICES = (
    ('low', 'Low'),
    ('normal', 'Normal'),
    ('high', 'High'),
    ('urgent', 'Urgent'),
)

ADMIN_ROLE_FILTER_CHOICES = (
    ('donor', 'Donor'),
    ('sponsor', 'Sponsor'),
    ('teacher', 'Teacher'),
    ('doctor', 'Doctor'),
    ('caretaker', 'Caretaker'),
)
