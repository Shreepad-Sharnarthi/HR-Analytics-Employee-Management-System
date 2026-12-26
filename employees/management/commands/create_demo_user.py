"""Create/refresh demo logins (HR/manager/employee) and seed the full HRMS demo.

Runs on every Render start (see render.yaml startCommand) because the free
tier uses SQLite, which resets on redeploy. Idempotent: safe to run repeatedly.
Credentials can be overridden with DEMO_USERNAME / DEMO_PASSWORD env vars.
"""

import os
from datetime import date, time, timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from django.utils import timezone

from employees import services
from employees.models import (
    Attendance,
    Candidate,
    Employee,
    JobPosting,
    LeaveRequest,
    Notification,
    PayrollRun,
)

SAMPLE_EMPLOYEES = [
    ("Aarav Mehta", "aarav.mehta@example.com", "Engineering", 95000, "active", date(2023, 2, 13)),
    ("Priya Sharma", "priya.sharma@example.com", "Engineering", 88000, "active", date(2023, 6, 5)),
    ("Rohan Patil", "rohan.patil@example.com", "Engineering", 72000, "on_leave", date(2024, 1, 15)),
    ("Sneha Kulkarni", "sneha.kulkarni@example.com", "HR", 65000, "active", date(2022, 11, 21)),
    ("Vikram Singh", "vikram.singh@example.com", "Sales", 78000, "active", date(2023, 9, 4)),
    ("Ananya Iyer", "ananya.iyer@example.com", "Sales", 69000, "active", date(2024, 3, 11)),
    ("Kabir Nair", "kabir.nair@example.com", "Finance", 92000, "active", date(2022, 7, 18)),
    ("Meera Joshi", "meera.joshi@example.com", "Finance", 81000, "inactive", date(2021, 5, 24)),
    ("Arjun Desai", "arjun.desai@example.com", "Marketing", 67000, "active", date(2024, 8, 19)),
    ("Ishita Rao", "ishita.rao@example.com", "Marketing", 74000, "on_leave", date(2023, 4, 10)),
    ("Nikhil Verma", "nikhil.verma@example.com", "Operations", 71000, "active", date(2023, 12, 4)),
    ("Sara Thomas", "sara.thomas@example.com", "Operations", 76000, "active", date(2024, 6, 17)),
]


class Command(BaseCommand):
    help = "Create/refresh demo users/roles and seed employees, leave, attendance, payroll, recruitment."

    def handle(self, *args, **options):
        with services.suppress_audit():
            self._seed(*args, **options)

    def _seed(self, *args, **options):
        username = os.environ.get("DEMO_USERNAME", "demo")
        password = os.environ.get("DEMO_PASSWORD", "demo1234")

        user_model = get_user_model()
        user, created = user_model.objects.get_or_create(
            username=username,
            defaults={"email": "demo@example.com"},
        )
        user.is_staff = True
        user.is_superuser = True
        user.is_active = True
        user.set_password(password)
        user.save()
        self.stdout.write(
            f"Demo user '{username}' {'created' if created else 'refreshed'}."
        )

        seeded = 0
        for name, email, department, salary, status, joined in SAMPLE_EMPLOYEES:
            _, was_created = Employee.objects.get_or_create(
                email=email,
                defaults={
                    "name": name,
                    "department": department,
                    "salary": salary,
                    "status": status,
                    "date_joined": joined,
                },
            )
            seeded += int(was_created)
        self.stdout.write(f"Sample employees seeded: {seeded} new.")
        leaves = seed_sample_leaves(user)
        self.stdout.write(f"Sample leave requests seeded: {leaves} new.")
        groups = services.ensure_role_groups()
        user.groups.add(groups[services.ROLE_HR_ADMIN])
        seed_managers_and_users(password, groups)
        self.stdout.write("Role groups + manager/employee demo users ready.")
        self.stdout.write(f"Attendance seeded: {seed_attendance()} new.")
        self.stdout.write(f"Payroll runs seeded: {seed_payroll(user)} new.")
        self.stdout.write(f"Recruitment seeded: {seed_recruitment()} new.")
        seed_notifications(user)


# (email, leave_type, start offset days, end offset days, status, reason)
# Offsets are relative to today so "on leave today" / pending widgets always
# have live-looking data whenever the demo is redeployed.
SAMPLE_LEAVES = [
    ("rohan.patil@example.com", "sick", -1, 2, "approved", "Seeded sample: fever, resting at home."),
    ("ishita.rao@example.com", "annual", -2, 3, "approved", "Seeded sample: family trip."),
    ("priya.sharma@example.com", "annual", 7, 11, "pending", "Seeded sample: planned vacation."),
    ("vikram.singh@example.com", "casual", 3, 3, "pending", "Seeded sample: personal work."),
    ("kabir.nair@example.com", "annual", -30, -26, "approved", "Seeded sample: year-end break."),
    ("arjun.desai@example.com", "casual", -14, -13, "rejected", "Seeded sample: campaign launch week."),
]


def seed_sample_leaves(reviewer):
    today = timezone.localdate()
    seeded = 0
    for email, leave_type, start_off, end_off, status, reason in SAMPLE_LEAVES:
        employee = Employee.objects.filter(email=email).first()
        if employee is None:
            continue
        # Idempotent across restarts even though dates move with "today":
        # one seeded request per employee+reason is enough.
        if LeaveRequest.objects.filter(employee=employee, reason=reason).exists():
            continue
        reviewed = status in ("approved", "rejected")
        LeaveRequest.objects.create(
            employee=employee,
            leave_type=leave_type,
            start_date=today + timedelta(days=start_off),
            end_date=today + timedelta(days=end_off),
            reason=reason,
            status=status,
            reviewed_by=reviewer if reviewed else None,
            reviewed_at=timezone.now() if reviewed else None,
        )
        seeded += 1
    return seeded


# employee email -> manager email
MANAGERS = {
    "priya.sharma@example.com": "aarav.mehta@example.com",
    "rohan.patil@example.com": "aarav.mehta@example.com",
    "ananya.iyer@example.com": "vikram.singh@example.com",
    "meera.joshi@example.com": "kabir.nair@example.com",
    "arjun.desai@example.com": "ishita.rao@example.com",
    "nikhil.verma@example.com": "sara.thomas@example.com",
    "aarav.mehta@example.com": "sneha.kulkarni@example.com",
    "vikram.singh@example.com": "sneha.kulkarni@example.com",
    "kabir.nair@example.com": "sneha.kulkarni@example.com",
    "ishita.rao@example.com": "sneha.kulkarni@example.com",
    "sara.thomas@example.com": "sneha.kulkarni@example.com",
}


def _demo_account(username, password, group, employee_email):
    user_model = get_user_model()
    user, _ = user_model.objects.get_or_create(
        username=username, defaults={"email": employee_email}
    )
    user.is_active = True
    user.is_staff = False
    user.is_superuser = False
    user.set_password(password)
    user.save()
    user.groups.set([group])
    employee = Employee.objects.filter(email=employee_email).first()
    if employee is not None and employee.user_id != user.id:
        employee.user = user
        employee.save(update_fields=["user", "updated_at"])
    return user


def seed_managers_and_users(password, groups):
    by_email = {e.email: e for e in Employee.objects.all()}
    for email, manager_email in MANAGERS.items():
        employee, manager = by_email.get(email), by_email.get(manager_email)
        if employee and manager and employee.manager_id != manager.id:
            employee.manager = manager
            employee.save(update_fields=["manager", "updated_at"])
    # manager/demo1234 = Aarav (Engineering lead), employee/demo1234 = Priya.
    _demo_account("manager", password, groups[services.ROLE_MANAGER],
                  "aarav.mehta@example.com")
    _demo_account("employee", password, groups[services.ROLE_EMPLOYEE],
                  "priya.sharma@example.com")


def seed_attendance():
    """~3 weeks of weekday attendance, deterministic pattern, idempotent."""
    today = timezone.localdate()
    seeded = 0
    employees = list(Employee.objects.exclude(status=Employee.Status.INACTIVE))
    for offset in range(21, -1, -1):
        day = today - timedelta(days=offset)
        if day.weekday() >= 5:  # weekends off
            continue
        for index, employee in enumerate(employees):
            if Attendance.objects.filter(employee=employee, date=day).exists():
                continue
            if services.approved_leave_on(employee, day):
                defaults = {"status": Attendance.Status.ON_LEAVE}
            else:
                pattern = (index * 7 + offset * 3) % 20
                if pattern == 0:
                    defaults = {"status": Attendance.Status.ABSENT}
                elif pattern in (1, 2):
                    defaults = {
                        "status": Attendance.Status.LATE,
                        "check_in": time(10, 5), "check_out": time(18, 30),
                    }
                elif pattern == 3:
                    defaults = {
                        "status": Attendance.Status.HALF_DAY,
                        "check_in": time(9, 20), "check_out": time(13, 0),
                    }
                else:
                    defaults = {
                        "status": Attendance.Status.PRESENT,
                        "check_in": time(9, 15 + (index % 4) * 5),
                        "check_out": time(18, 15) if offset else None,
                    }
                if offset == 0 and defaults["status"] == Attendance.Status.ABSENT:
                    defaults = {
                        "status": Attendance.Status.PRESENT,
                        "check_in": time(9, 25), "check_out": None,
                    }
            Attendance.objects.create(employee=employee, date=day, **defaults)
            seeded += 1
    return seeded


def _month_offset(today, months_back):
    year, month = today.year, today.month - months_back
    while month <= 0:
        month += 12
        year -= 1
    return year, month


def seed_payroll(user):
    """Last month approved + month before paid (trend chart), idempotent."""
    today = timezone.localdate()
    seeded = 0
    for months_back, final_status in ((2, "paid"), (1, "approved")):
        year, month = _month_offset(today, months_back)
        existing = PayrollRun.objects.filter(month=date(year, month, 1)).first()
        if existing is not None:
            continue
        run = services.generate_payroll(year, month, user)
        run.approve()
        if final_status == "paid":
            run.mark_paid()
        seeded += 1
    return seeded


SAMPLE_JOBS = [
    ("Backend Developer", "Engineering", 2, "Django/FastAPI APIs, PostgreSQL."),
    ("Sales Executive", "Sales", 1, "B2B sales, CRM pipeline ownership."),
    ("HR Associate", "HR", 1, "Onboarding, attendance and payroll support."),
]

# (job title, name, email, stage, rating, expected salary)
SAMPLE_CANDIDATES = [
    ("Backend Developer", "Kavya Menon", "kavya.menon@example.com", "interview", 4, 85000),
    ("Backend Developer", "Dev Patel", "dev.patel@example.com", "screening", 3, 78000),
    ("Backend Developer", "Riya Khan", "riya.khan@example.com", "applied", None, 80000),
    ("Backend Developer", "Manav Gupta", "manav.gupta@example.com", "offer", 5, 92000),
    ("Backend Developer", "Tara Bose", "tara.bose@example.com", "rejected", 2, 70000),
    ("Sales Executive", "Aditya Rao", "aditya.rao@example.com", "interview", 4, 65000),
    ("Sales Executive", "Neha Verma", "neha.verma@example.com", "applied", None, 60000),
    ("Sales Executive", "Varun Shah", "varun.shah@example.com", "screening", 3, 62000),
    ("HR Associate", "Pooja Nair", "pooja.nair@example.com", "offer", 4, 52000),
    ("HR Associate", "Sara Thomas", "sara.thomas@example.com", "hired", 5, 76000),
]


def seed_recruitment():
    seeded = 0
    jobs = {}
    for title, department, openings, description in SAMPLE_JOBS:
        job, created = JobPosting.objects.get_or_create(
            title=title,
            defaults={
                "department": department, "openings": openings,
                "description": description, "status": JobPosting.Status.OPEN,
            },
        )
        jobs[title] = job
        seeded += int(created)
    for title, name, email, stage, rating, salary in SAMPLE_CANDIDATES:
        candidate, created = Candidate.objects.get_or_create(
            job=jobs[title], email=email,
            defaults={
                "name": name, "stage": stage, "rating": rating,
                "expected_salary": salary,
                "notes": "Seeded sample candidate.",
            },
        )
        if created and stage == Candidate.Stage.HIRED:
            candidate.hired_employee = Employee.objects.filter(email=email).first()
            candidate.save(update_fields=["hired_employee", "updated_at"])
        seeded += int(created)
    return seeded


def seed_notifications(hr_user):
    samples = [
        (hr_user, "Pending leave approvals",
         "2 leave requests are waiting for review.", "/leave/?status=pending"),
    ]
    user_model = get_user_model()
    manager = user_model.objects.filter(username="manager").first()
    employee = user_model.objects.filter(username="employee").first()
    if manager:
        samples.append((manager, "Team leave pending",
                        "A direct report has a pending leave request.", "/leave/"))
    if employee:
        samples.append((employee, "Payslip ready",
                        "Your latest payslip is available.", "/my/payslips/"))
    for recipient, title, message, link in samples:
        Notification.objects.get_or_create(
            recipient=recipient, title=title,
            defaults={"message": message, "link": link},
        )
