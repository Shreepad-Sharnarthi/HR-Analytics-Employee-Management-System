"""Create/refresh the public demo login and sample employees.

Runs on every Render start (see render.yaml startCommand) because the free
tier uses SQLite, which resets on redeploy. Idempotent: safe to run repeatedly.
Credentials can be overridden with DEMO_USERNAME / DEMO_PASSWORD env vars.
"""

import os
from datetime import date

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from employees.models import Employee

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
    help = "Create/refresh the demo superuser and seed sample employees."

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
