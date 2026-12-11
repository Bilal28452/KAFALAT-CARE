# KafalatCare

KafalatCare is organized into a Django backend, a Django-rendered frontend, and a
separate Flask AI service. The AI service analyzes health-record patterns, gives
staff review guidance, and raises in-app alerts for high-priority child health cases.

## Project layout

```text
backend/       Django project, apps, management commands, and scripts
frontend/      Shared Django templates and static assets
ai_service/    Flask API, rule-based health analysis, tests, and API contract
media/         User-uploaded files (kept at the repository root)
db.sqlite3     Local database (kept at the repository root)
```

The root `requirements.txt` includes the backend and AI-service dependency files.
Create a local `.env` from `.env.example`; do not commit or share the real `.env`.
Both services load their configuration from that root-level file.

## Setup

Requires Python 3.10+.

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Set `AI_SERVICE_API_KEY` in `.env` to a long random value before using the AI
integration. The Django and Flask services on the same computer must use the same
value. Every classmate should create their own local `.env`; never share or commit
the real `.env` file. The placeholder from `.env.example` is for setup only.

Password reset uses a six-digit email verification code for active accounts with a
usable password, across account roles. Enter the code and new password in the app;
the code expires after 10 minutes and is disabled after five incorrect attempts.
For email delivery, configure `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`,
`EMAIL_HOST_PASSWORD`, and `EMAIL_USE_TLS` in `.env`. For Gmail, use
`EMAIL_HOST=smtp.gmail.com`, `EMAIL_PORT=587`, and `EMAIL_USE_TLS=true`; enable
2-Step Verification and use a Google App Password, not your regular Google password.
Leave `DEFAULT_FROM_EMAIL` blank to use `EMAIL_HOST_USER`, or set it to an address
verified with your mail provider. Sponsor notifications are also emailed when SMTP
is configured. Without complete SMTP settings, Django
uses its development console backend and does not deliver messages to inboxes. SMTP
is only enabled when the host, username, and password are all configured.

## Staff attendance QR scanner

Administrators upload an employee photo while adding a staff member and can
generate a printable two-sided card. The front displays the employee photo and
identification details; the reverse contains only that staff member's signed
attendance QR. The first scan records check-in; the next scan records check-out.
The Staff Attendance page shows the current day's
attendance and per-staff weekly and monthly summaries. Staff can open **My
Attendance** to review their own recent records and weekly/monthly totals; marking
attendance creates an in-app notification for the staff member. The scanner records
the current Asia/Karachi date and time; weekly and monthly summaries open from
their respective buttons. The scanner requires a browser with camera access. QR decoding runs
locally in the browser. Camera access works on `localhost` or an HTTPS deployment.
The bundled jsQR 1.4.0 decoder is licensed under Apache-2.0; see
`frontend/static/js/jsQR-LICENSE.txt`.

## Account profile menu

Every signed-in role can open **My Profile** and **Change Password** from the
top-right account menu. Staff also have a **Show Employee Card** shortcut there.

## Run

From the repository root, start Django in one terminal:

```powershell
python backend\manage.py migrate
python backend\manage.py createsuperuser
python backend\manage.py runserver
```

Create the superuser once for a fresh local database. At the login page, choose
**Admin** and sign in with that account.

In another terminal, start the AI service:

```powershell
python -m ai_service.run
```

Django is available at `http://127.0.0.1:8000/`. The AI health check is
`http://127.0.0.1:5000/health`.

## Local browser push notifications

Install project dependencies, then generate a local VAPID keypair once:

```powershell
python backend\manage.py generate_web_push_keys
python backend\manage.py migrate
```

The command stores the private key in the ignored `.secrets/` directory and adds
the public settings to the ignored root `.env`. Restart Django after generating
the keys. Each signed-in user can choose **Enable push notifications** in the
top bar and allow the browser prompt; the Notifications page also has a **Send
test** button. The subscription is attached to that account and device, so a
new notification can be delivered while the account is signed out. Tapping it
opens the protected notification page and asks the user to sign in. Lock-screen
text is generic and does not expose child, health, or payment details.

Push requires a browser with Web Push support and a secure origin. `localhost`
works for a browser on the same computer. For a phone connecting to this
computer over Wi-Fi, use an HTTPS development tunnel or a certificate trusted
by the phone; plain `http://<computer-ip>` is not sufficient. Browser push
services must be reachable over the internet even though KafalatCare itself is
running locally. iPhone users need to add the site to the Home Screen before
enabling web push.

## Recreate local demo data

After migrations, a classmate can create the same synthetic development data in
their own local SQLite database. Run these from the repository root with
`DEBUG=True` and SafePay configured for a non-production environment:

```powershell
python backend\manage.py seed_test_people --confirm-demo-data
python backend\manage.py seed_progress_demo --confirm-demo-data
python backend\manage.py seed_demo_donations --confirm-demo-data
python backend\manage.py seed_meal_schedule
```

The first command creates clearly marked fictional child, staff, sponsorship,
payment, support, and other demo records. The progress and donation commands add
synthetic history for the monitoring and forecast screens. These commands seed a
new local database; they do not copy this computer's SQLite database or its real
records. The seeding commands refuse to run outside their configured local-demo
conditions. Create a separate administrator account with `createsuperuser`.

## Health-pattern analysis and alerts

Administrators can analyze any child's records. Doctors can analyze their assigned
patients from **My Patients**, and Care Takers can analyze assigned children from
**Health Tracking**. Open **Health Summary & Analysis** and click **Analyze Health
Patterns** to review the saved temperatures, symptoms, and parseable kilogram
weights. Care Takers see a limited summary; diagnoses and treatment notes remain
restricted to Doctors and administrators.

When a child's priority is set to **High** or **Urgent**, or a saved health record is
marked **High** or **Critical**, the app creates in-app notifications for
administrators and the child's assigned or covering Doctor and Care Taker. Saving
or updating a health record also runs the health rules; high-severity findings
create the same notifications. The app shows a summary and doctor-review guidance
after manual analysis. This is transparent, rule-based guidance from saved records,
not a diagnosis or a machine-learning prediction. The care team makes the final
decision.

## Education progress monitoring

Administrators can open **Education > Progress Monitoring** to review transparent
rule-based findings from recorded attendance and course scores. Attendance rates
are shown only when at least five school-day records exist in the last 30 days;
leave days are excluded. Score averages require at least three scored results, and
subject trends compare the latest two saved scores for that course. When the data
does not meet these minimums, the page says more records are needed instead of
guessing. This is not a trained machine-learning model or a prediction; staff
review the evidence and decide what support is appropriate.

## Child wellbeing risk review

Administrators can open **AI & Monitoring Tools > Child Risk Scoring**. Administrators
and doctors or care takers assigned to a child can also open that child's assessment
from the child profile or health timeline. The assessment uses recent health records,
attendance and scored education results, daily-care observations, and open/reviewed
behavior or safety incidents. It shows data coverage and the source signals; it will
not produce a score until at least two of the three domains have adequate records.

The 0–100 value is a normalized, explainable rule-based review-priority score, not a
probability, diagnosis, or trained Random Forest prediction. The provisional point
weights and thresholds are visible in the assessment but have not been validated
against child outcomes. A staff member must
confirm or override the suggested level; changing it requires a reason, and the score,
review decision, and compact evidence snapshot are recorded for audit. The chatbot
answers an explicit child risk-score query locally for administrators and assigned
care staff, without sending the child ID or records to the AI service. A validated
Random Forest remains future work until there are enough genuine, staff-reviewed
outcome labels and the model has been evaluated. Apply the new database migration
with `python backend\manage.py migrate` after pulling the change. Invalid academic
scores outside 0–100 are excluded and disclosed as a data-quality note; review
snapshots include the assessment date and scoring-method version.

## Donation forecasting

Administrators can open **AI & Monitoring Tools > Donation Forecasting** to open
the dedicated forecast page. Its top-right switch lets administrators compare
the generated demo chart with real completed donation history. Selecting Real
shows existing records even before there is enough history to train a model; in
that case the chart explains that an actual-data forecast is not available yet.
The page ends with date-grouped donation history and month/year filters.

The model and training code live in `ai_service/forecasting`; Django aggregates
only completed donations into daily totals and calls the protected AI-service
endpoint. No donor identity or transaction details are sent. The service trains
a Random Forest on up to 365 days of real donation totals after the records span
at least 30 days and include recent activity. It evaluates a chronological
holdout against a same-weekday baseline before using the forecast for a campaign
flag. The displayed confidence band summarizes the available history and holdout
error; it is not a calibrated probability. Django caches successful forecasts
for six hours.

When Demo is selected, the chart uses deterministic synthetic data and labels it
clearly; those values are never added to the donations ledger and must not be
treated as KafalatCare income. Real mode always shows saved completed donation
history, but waits to train until the real-history threshold is met. If a
validated real-data forecast predicts a drop of at least 10% from the latest
30-day total, the page asks an administrator to review and consider a fundraising
campaign. Low-confidence forecasts and observed or projected drops also create
deduplicated in-app admin notifications when the admin dashboard or forecast page
checks real data. They do not create or launch a campaign automatically. Install
AI-service dependencies with `python -m pip install -r ai_service/requirements.txt`.

## Sponsor workflow

Staff and sponsor accounts must provide a valid 13-digit CNIC. Sponsors must also
provide a phone number and accept the displayed minimum-one-month sponsorship terms
when submitting a request. After admin approval
and matching, the sponsor must complete the first installment through Safepay.
Child identity, education and care details, progress tracking, and staff messaging
remain private until a verified Safepay webhook confirms that first payment. After
verification, the active sponsor can access the matched child's profile, health,
education, attendance, and meal progress and message active staff members. Each
account can have only one pending or current sponsorship at a time, and matching
assigns at most one child to that account; another request is allowed after a
request is rejected or a sponsorship ends. Notifications are private to the sponsor,
staff member, or administrator involved; emails contain generic update notices
rather than private child health details.

Run `python backend\manage.py migrate` after pulling changes to create the sponsorship
agreement, conversation, and notification tables.

## Safepay payments

Donor online donations and approved sponsor installments use Safepay hosted checkout.
Checkout sessions default to sandbox. Add the Safepay API key, secret key, and webhook
shared secret to the root `.env` as `SAFEPAY_API_KEY`, `SAFEPAY_SECRET_KEY`, and
`SAFEPAY_WEBHOOK_SECRET`; do not paste or commit these credentials. Set
`SAFEPAY_ENV=sandbox` and `SITE_URL` to the public base URL for this Django instance.
For live transactions, use production credentials and set `SAFEPAY_ENV=production`;
tracker verification uses the same configured environment as checkout.
The origin from `SITE_URL` is trusted for CSRF automatically. For other browser
origins, add their full scheme and hostname (for example, `https://example.test`)
to the comma-separated `CSRF_TRUSTED_ORIGINS` setting. When testing webhooks through
a tunnel, also add that tunnel hostname to `ALLOWED_HOSTS`.

Configure the Safepay sandbox endpoint as `<SITE_URL>/payments/webhook/` and subscribe
to `payment.succeeded` and `payment.failed`. A payment is marked paid only after a
valid HMAC-signed webhook or an authenticated server-side tracker lookup with the
expected tracker, amount, currency, and completed state. Browser return parameters
alone never confirm a payment.

Each checkout charges once. Monthly sponsorship installments and monthly/quarterly
donation selections require a new manual checkout; automatic recurring billing is
not enabled. Admins can continue to record offline donations through the existing
donation management form.

## Staff login

Staff use the shared login page and select **Staff**. An active staff record must be
linked to the account. Accounts whose position contains **Teacher** open the Teacher
Dashboard at `/staff/teacher/dashboard/`; it summarizes only students assigned to
that teacher. Its **My Students** page lists their assigned students' academic
records, and the **Attendance** page records a daily status for those students.
The **Results** page lets teachers record or update marks for assigned students.
Teachers can correct attendance for a past date; future dates are rejected.
Teacher pages use the same dashboard shell and theme as Admin, with teacher-specific
navigation. Administrators assign doctors to children from the child create/edit form;
doctors can then see only their assigned patients and read their health records from
the Doctor workspace at `/staff/doctor/dashboard/`. Doctors can add and edit health
records only for their assigned patients. Administrators can also assign active care
takers to children; at `/staff/caretaker/dashboard/`, the Care Taker workspace records
meal consumption and daily care/handover notes only for those assigned children.
Care Takers can report incidents; the assigned Doctor can review and update their
status. The Care Taker can also view assigned children's allergy and dietary-restriction
notes, read a limited education overview (class and recent attendance, without marks),
and view a restricted health summary. Child Messages shows active sponsorship messages
only for conversations where that Care Taker is the selected staff participant and
the child is assigned to them. Incoming messages for those conversations notify the
selected Care Taker. These pages are read-only; incident reports are not instant
emergency alerts.

## Child portal login

After running migrations, an administrator can create a child login from the child
create/edit form or link an existing account with the **Child** role to that child
record. A child account must be linked to a child record before sign-in is allowed.
Children sign in at `/accounts/child/login/`; their portal is available at
`/accounts/child/dashboard/`. Child accounts can view their own school, attendance,
health-summary, and meal information, but cannot send messages.

## Tests

```powershell
python -m pytest -q ai_service\tests
python backend\manage.py test children.tests
python backend\manage.py test staff_management.tests
```

## AI-service development

1. Put analysis rules in `ai_service/app/services/`.
2. Add HTTP endpoints in `ai_service/app/routes/`.
3. Register routes in `ai_service/app/__init__.py`.
4. Update `ai_service/docs/API_CONTRACT.md`.
