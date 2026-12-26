# HR Analytics & Employee Management System (HRMS)

A full-stack Django HRMS — employees, leave, attendance, payroll,
recruitment, audit log and notifications — built with a
production-oriented architecture: class-based views, `ModelForm` validation,
role-based access control enforced at both the view and template layer, a
REST API, CSV bulk import/export, an analytics dashboard, and test coverage.

**Live demo:** https://hr-analytics-employee-management.onrender.com/
(free tier — first load may take ~50s to wake)

**Demo accounts** (all password `demo1234`, seeded automatically on deploy):

| Username   | Role     | Sees |
|------------|----------|------|
| `demo`     | HR Admin | Everything, incl. payroll + audit log |
| `manager`  | Manager  | Own team (direct reports), leave approvals |
| `employee` | Employee | Only own profile/leave/attendance/payslips |

## Highlights

- **Class-based views** (`ListView`, `CreateView`, `UpdateView`, `DeleteView`)
  instead of hand-rolled function views — less boilerplate, consistent
  permission handling via `PermissionRequiredMixin`
- **Django `ModelForm`s** for validation (`employees/forms.py`) instead of
  manually parsing `request.POST` — validation lives in one place and is
  reused by both the create and edit views
- **Delete is POST-only.** The old version deleted a record directly from a
  `GET` link, which is a well-known anti-pattern (crawlers/prefetchers can
  trigger it, and it's not CSRF-protected the way a form submission is).
  Deleting now renders a confirmation page on `GET` and only removes the
  record on `POST`
- **Role-based access control** — view/add/edit/delete (including CSV
  export, which contains salaries) are gated by Django's built-in permission
  system, enforced identically in the web views and the REST API; anonymous
  users are redirected to login, unauthorized users get 403
- **Leave management** — `LeaveRequest` workflow (annual/sick/casual/unpaid,
  pending → approved/rejected) with overlap + date validation in the model,
  approve/reject in web UI, admin bulk actions, and REST API; approving
  leave that covers today flips the employee to On Leave, and the dashboard
  shows pending approvals + who is on leave today
- **REST API** — full CRUD over `/api/employees/` and
  `/api/leave-requests/` (plus approve/reject actions) built with Django
  REST Framework, search/ordering/status/department filters, and a
  `/api/employees/stats/` endpoint mirroring the dashboard's analytics
- **CSV bulk import/export** via Pandas, with full per-row model validation
  (email format, duplicate emails, salary/date/status rules — blank cells,
  BOM files, and fractional salaries handled), optional `status`/
  `date_joined` columns so exports round-trip, formula-injection-safe
  export, and a created/skipped/duplicate summary after upload
- **Analytics dashboard** (`employees/analytics.py`, shared by web + API) —
  headcount, departments, average/total payroll (excluding inactive),
  tenure, pending/on-leave-today widgets, and seven Chart.js charts:
  department distribution, status, avg salary by department, salary
  distribution, 12-month hiring trend, payroll cost trend, and recruitment
  funnel — plus attendance-today / open-jobs / pending-approval widgets — all ORM aggregation
- **Roles + self-service** — HR Admin / Manager / Employee groups, manager
  reporting lines (cycle-safe), user↔employee linking, and My Profile /
  My Leave / My Attendance / My Payslips pages with object-level scoping
  (employees see only their own data; managers see direct reports)
- **Attendance** — daily check-in/out, late detection vs configurable start
  time + grace, half-day detection, approved-leave integration (no
  double-counting), monthly per-employee/department summaries, today widget
- **Payroll** — monthly runs (draft → approved → paid), Decimal money with
  documented rounding, allowances/PF/tax percentages configurable via env,
  unpaid-leave deduction, print-friendly payslips, payroll cost trend chart
- **Recruitment (ATS-lite)** — job postings, candidate pipeline with
  validated stage transitions (applied → screening → interview → offer →
  hired/rejected), funnel analytics + hire conversion, hiring creates/links
  the Employee record duplicate-safely
- **Audit log + notifications** — signal-based audit trail (actor, action,
  object, timestamp; HR Admin only) and in-app notifications on leave
  review, payroll approval, and candidate stage changes
- **Test suite** (`employees/tests.py` + `employees/tests_v3.py`) covering
  models, authentication, permissions/object-level access, CSV edge cases,
  leave/attendance/payroll/recruitment workflows, audit/notifications,
  analytics, demo seeding, and the REST API — 81 tests, all passing
- **Modern UI** — custom design system (`static/css/style.css`) with a
  sidebar layout, status badges, and a consistent card system, instead of
  default Bootstrap components
- **Configured Django admin** (`employees/admin.py`) with search, filters,
  and readonly audit fields

## Tech Stack

| Layer          | Technology                                |
|----------------|--------------------------------------------|
| Backend        | Python, Django 6 (MVT, class-based views)  |
| Forms          | Django `ModelForm`                          |
| API            | Django REST Framework                       |
| Data handling  | Pandas (CSV import/export)                  |
| Frontend       | HTML5, CSS3 (custom design system), Bootstrap 5 utilities, Chart.js |
| Database       | SQLite                                     |
| Auth           | Django's built-in auth + permission system  |
| Testing        | Django `TestCase` + DRF `APITestCase`       |
| Deployment     | Render (Gunicorn + WhiteNoise for static)   |

## Project Structure

```
EmployeeManagementSystem/
├── ems/                          # Project settings, root URLs, WSGI
│   └── settings.py               # Env-driven config, security hardening, logging
├── employees/
│   ├── models.py                 # Employee/Leave/Attendance/Payroll/ATS/Audit models
│   ├── analytics.py              # Shared dashboard/API analytics (ORM aggregation)
│   ├── forms.py                  # Employee/Leave/CSV forms, styled login form
│   ├── services.py               # Roles, attendance, payroll calc, hiring logic
│   ├── signals.py                # Audit log + workflow notifications
│   ├── views.py                  # Class-based views (all modules + self-service)
│   ├── management/commands/      # create_demo_user: demo login + seed data
│   ├── api.py                    # DRF ViewSet (REST API)
│   ├── serializers.py            # DRF serializers
│   ├── admin.py                  # Configured Django admin
│   ├── urls.py                   # App routes + API router
│   ├── tests.py / tests_v3.py    # 81 tests: core + HRMS modules
├── static/css/style.css          # Custom design system (sidebar, cards, badges)
├── templates/
│   ├── base.html                 # Sidebar shell layout
│   ├── partials/                 # Reusable message & pagination includes
│   ├── home.html                 # Dashboard (stats, charts, table)
│   ├── leave_list.html / leave_form.html  # Leave workflow pages
│   ├── employee_form.html        # Shared create/edit form
│   ├── employee_confirm_delete.html
│   ├── import_employees.html
│   ├── login.html
│   ├── 404.html / 500.html       # Custom error pages
├── requirements.txt
├── Procfile                      # Render/Heroku process definition
├── render.yaml                   # Render Blueprint (one-click deploy)
└── manage.py
```

## Local Setup

```bash
git clone https://github.com/Shreepad-Sharnarthi/HR-Analytics-Employee-Management-System.git
cd EmployeeManagementSystem

python -m venv venv
source venv/bin/activate      # venv\Scripts\activate on Windows

pip install -r requirements.txt

python manage.py migrate
python manage.py createsuperuser

python manage.py runserver
```

Visit `http://127.0.0.1:8000/` and log in with the superuser account you created.

## Running Tests

```bash
python manage.py test employees
```

## CSV Import Format

Upload a `.csv` file with these columns (case-insensitive):

```
name,email,department,salary
Jane Doe,jane@example.com,Engineering,65000
```

Optional columns: `status` (active/on_leave/inactive) and `date_joined`
(YYYY-MM-DD). Rows with missing/invalid fields, duplicate emails, or a
fractional/non-positive salary are skipped; you'll see a summary of
created vs. skipped vs. duplicate rows after upload. Employee emails are
unique (case-insensitive) across the UI, API, and import.

## REST API

All endpoints require authentication and respect the same Django model
permissions as the web UI.

| Method | Endpoint                              | Description                             |
|--------|-----------------------------------------|-------------------------------------------|
| GET    | `/api/employees/`                        | List employees (paginated)                |
| GET    | `/api/employees/?search=<term>`          | Search by name, email, or department       |
| GET    | `/api/employees/?ordering=-salary`       | Order by any of: name, salary, department, date_joined |
| POST   | `/api/employees/`                        | Create an employee                         |
| GET    | `/api/employees/{id}/`                   | Retrieve one employee                      |
| PUT    | `/api/employees/{id}/`                   | Update an employee                         |
| DELETE | `/api/employees/{id}/`                   | Delete an employee                         |
| GET    | `/api/employees/stats/`                  | Dashboard-style aggregate analytics        |
| GET/POST | `/api/leave-requests/`                 | List / create leave requests (`?status=`, `?employee=`, `?search=`) |
| POST   | `/api/leave-requests/{id}/approve/`      | Approve (needs `change_leaverequest`)      |
| POST   | `/api/leave-requests/{id}/reject/`       | Reject (needs `change_leaverequest`)       |
| GET/POST | `/api/attendance/`                     | Attendance (role-scoped; `?date=`, `?status=`, `?employee=`) |
| POST   | `/api/attendance/check-in/` · `check-out/` | Self check-in/out for linked employee    |
| GET    | `/api/attendance/summary/`               | Today counts + monthly per-employee summary |
| GET    | `/api/payroll-runs/`                     | Payroll runs with totals                   |
| POST   | `/api/payroll-runs/generate/`            | Generate draft `{year, month}`             |
| POST   | `/api/payroll-runs/{id}/approve/` · `pay/` | Payroll workflow                         |
| GET    | `/api/payslips/`                         | Payslips (employee-role: own only)         |
| GET/POST | `/api/jobs/` · `/api/candidates/`      | Job postings / candidates                  |
| POST   | `/api/candidates/{id}/move/`             | Move stage `{stage}` (hired creates Employee) |
| GET    | `/api/candidates/funnel/`                | Pipeline funnel + conversion               |
| GET    | `/api/notifications/`                    | Own notifications; POST `mark-read/` clears |

Browsable API + login available at `/api-auth/login/` for manual testing.

## Deployment (Render)

1. Push this repo to GitHub.
2. On Render, create a **Blueprint** pointed at the repo — `render.yaml`
   configures the web service automatically (or create a Web Service
   manually using `requirements.txt` / `Procfile`, build command
   `pip install -r requirements.txt && python manage.py collectstatic --noinput`,
   start command `gunicorn ems.wsgi`).
3. If not using the Blueprint, set env vars manually: `SECRET_KEY`,
   `DEBUG=False`, `ALLOWED_HOSTS=<your-app>.onrender.com`.
4. The start command runs migrations + `create_demo_user`, seeding the
   demo accounts (above) and sample data for every module (SQLite resets on redeploy).
   Override with `DEMO_USERNAME` / `DEMO_PASSWORD` env vars, or remove the
   command for a real deployment.

## Author

Shreepad Sharnarthi — [GitHub](https://github.com/Shreepad-Sharnarthi) ·
[LinkedIn](https://linkedin.com/in/shreepadsharnarthi)
