"""Create/refresh the public demo login, sample employees, and leaves.

Runs on every Render start (see render.yaml startCommand) because the free
tier uses SQLite, which resets on redeploy. Idempotent: safe to run repeatedly.
Credentials can be overridden with DEMO_USERNAME / DEMO_PASSWORD env vars.
"""

import os
from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from django.utils import timezone

from employees.models import Employee, LeaveRequest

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
    help = "Create/refresh the demo superuser and seed sample employees/leaves."

    def handle(self, *args, **options):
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
