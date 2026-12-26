# Employee Management System

A full-stack Django application for managing employee records — built with a
production-oriented architecture: class-based views, `ModelForm` validation,
role-based access control enforced at both the view and template layer, a
REST API, CSV bulk import/export, an analytics dashboard, and test coverage.

**Live demo:** https://hr-analytics-employee-management.onrender.com/
(free tier — first load may take ~50s to wake)

**Demo login:** username `demo` · password `demo1234`
(Sample employees + leave requests are seeded automatically on each deploy.)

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
  tenure, pending/on-leave-today widgets, and five Chart.js charts:
  department distribution, status, avg salary by department, salary
  distribution, and 12-month hiring trend — all ORM aggregation
- **Test suite** (`employees/tests.py`) covering models, authentication,
  permission enforcement, CSV import/export edge cases, leave workflow,
  analytics, demo seeding, and the REST API — 47 tests, all passing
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
│   ├── models.py                 # Employee + LeaveRequest models, validation
│   ├── analytics.py              # Shared dashboard/API analytics (ORM aggregation)
│   ├── forms.py                  # Employee/Leave/CSV forms, styled login form
│   ├── views.py                  # Class-based views (dashboard/CRUD/leave/CSV)
│   ├── management/commands/      # create_demo_user: demo login + seed data
│   ├── api.py                    # DRF ViewSet (REST API)
│   ├── serializers.py            # DRF serializers
│   ├── admin.py                  # Configured Django admin
│   ├── urls.py                   # App routes + API router
│   └── tests.py                  # Model / view / permission / API tests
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
   `demo` / `demo1234` login and sample data (SQLite resets on redeploy).
   Override with `DEMO_USERNAME` / `DEMO_PASSWORD` env vars, or remove the
   command for a real deployment.

## Author

Shreepad Sharnarthi — [GitHub](https://github.com/Shreepad-Sharnarthi) ·
[LinkedIn](https://linkedin.com/in/shreepadsharnarthi)
