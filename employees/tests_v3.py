"""HRMS v3 tests: roles/self-service, attendance, payroll, recruitment,
audit log and notifications."""

from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.contrib.auth.models import Group, Permission, User
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from . import services
from .models import (
    Attendance,
    AuditLog,
    Candidate,
    Employee,
    JobPosting,
    LeaveRequest,
    Notification,
    PayrollRun,
    Payslip,
)


def make_employee(name="Priya Sharma", email="priya@example.com", **kwargs):
    defaults = {"department": "Engineering", "salary": 60000}
    defaults.update(kwargs)
    return Employee.objects.create(name=name, email=email, **defaults)


def make_role_user(username, role, employee=None):
    groups = services.ensure_role_groups()
    user = User.objects.create(username=username)
    user.groups.add(groups[role])
    if employee is not None:
        employee.user = user
        employee.save(update_fields=["user", "updated_at"])
    return user


class RoleAndSelfServiceTests(TestCase):
    def setUp(self):
        self.manager_emp = make_employee("Aarav Mehta", "aarav@example.com")
        self.employee = make_employee(manager=self.manager_emp)
        self.other = make_employee("Other Person", "other@example.com")
        self.employee_user = make_role_user(
            "priya", services.ROLE_EMPLOYEE, self.employee
        )
        self.manager_user = make_role_user(
            "aarav", services.ROLE_MANAGER, self.manager_emp
        )

    def test_role_groups_seeded_with_permissions(self):
        groups = services.ensure_role_groups()
        self.assertEqual(set(groups), {"HR Admin", "Manager", "Employee"})
        self.assertTrue(
            groups["HR Admin"].permissions.filter(codename="add_payrollrun").exists()
        )
        self.assertFalse(
            groups["Employee"].permissions.filter(codename="add_payrollrun").exists()
        )

    def test_manager_cycle_rejected(self):
        self.manager_emp.manager = self.employee
        with self.assertRaises(ValidationError):
            self.manager_emp.full_clean()

    def test_self_manager_rejected(self):
        self.employee.manager = self.employee
        with self.assertRaises(ValidationError):
            self.employee.full_clean()

    def test_employee_dashboard_shows_only_self(self):
        self.client.force_login(self.employee_user)
        response = self.client.get(reverse("home"))
        names = [e.name for e in response.context["employees"]]
        self.assertEqual(names, ["Priya Sharma"])

    def test_manager_dashboard_shows_reports_and_self(self):
        self.client.force_login(self.manager_user)
        response = self.client.get(reverse("home"))
        names = {e.name for e in response.context["employees"]}
        self.assertEqual(names, {"Aarav Mehta", "Priya Sharma"})

    def test_my_profile_and_leave_apply_for_self_only(self):
        self.client.force_login(self.employee_user)
        response = self.client.get(reverse("my_profile"))
        self.assertContains(response, "Priya Sharma")
        self.assertContains(response, "Aarav Mehta")  # manager shown
        today = timezone.localdate()
        response = self.client.post(reverse("my_leave"), {
            "leave_type": "casual",
            "start_date": today + timedelta(days=10),
            "end_date": today + timedelta(days=11),
            "reason": "Personal",
            # Even if a tampered employee id is posted, it is ignored.
            "employee": self.other.id,
        })
        self.assertRedirects(response, reverse("my_leave"))
        leave = LeaveRequest.objects.get()
        self.assertEqual(leave.employee, self.employee)

    def test_employee_cannot_view_other_payslip(self):
        run = services.generate_payroll(2026, 11)
        own = Payslip.objects.get(run=run, employee=self.employee)
        other = Payslip.objects.get(run=run, employee=self.other)
        self.client.force_login(self.employee_user)
        self.assertEqual(
            self.client.get(reverse("payslip_detail", args=[own.id])).status_code, 200
        )
        self.assertEqual(
            self.client.get(reverse("payslip_detail", args=[other.id])).status_code, 403
        )
        response = self.client.get(reverse("my_payslips"))
        self.assertContains(response, "November 2026", status_code=200)


class AttendanceTests(TestCase):
    def setUp(self):
        self.employee = make_employee()

    def test_unique_employee_date(self):
        Attendance.objects.create(employee=self.employee, date=date(2026, 1, 5))
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Attendance.objects.create(employee=self.employee, date=date(2026, 1, 5))

    def test_checkout_before_checkin_invalid(self):
        record = Attendance(
            employee=self.employee, date=date(2026, 1, 5),
            check_in=time(10, 0), check_out=time(9, 0),
        )
        with self.assertRaises(ValidationError):
            record.full_clean()

    def test_check_in_late_after_grace(self):
        when = timezone.make_aware(datetime(2026, 1, 5, 10, 0))
        record, result = services.check_in(self.employee, when=when)
        self.assertEqual(result, "checked_in")
        self.assertEqual(record.status, Attendance.Status.LATE)

    def test_check_in_on_time_present(self):
        when = timezone.make_aware(datetime(2026, 1, 5, 9, 20))
        record, _ = services.check_in(self.employee, when=when)
        self.assertEqual(record.status, Attendance.Status.PRESENT)

    def test_check_in_on_approved_leave_no_double_count(self):
        LeaveRequest.objects.create(
            employee=self.employee, leave_type="annual",
            start_date=date(2026, 1, 5), end_date=date(2026, 1, 6),
            status=LeaveRequest.Status.APPROVED,
        )
        when = timezone.make_aware(datetime(2026, 1, 5, 9, 20))
        record, result = services.check_in(self.employee, when=when)
        self.assertEqual(result, "on_leave")
        self.assertEqual(record.status, Attendance.Status.ON_LEAVE)
        self.assertIsNone(record.check_in)

    def test_checkout_half_day_and_summary(self):
        services.check_in(
            self.employee, when=timezone.make_aware(datetime(2026, 1, 5, 9, 20))
        )
        record, _ = services.check_out(
            self.employee, when=timezone.make_aware(datetime(2026, 1, 5, 12, 0))
        )
        self.assertEqual(record.status, Attendance.Status.HALF_DAY)
        summary = services.attendance_summary(2026, 1)
        self.assertEqual(summary[0]["half_day"], 1)

    def test_checkout_without_checkin_raises(self):
        with self.assertRaises(ValueError):
            services.check_out(self.employee)


class PayrollTests(TestCase):
    def setUp(self):
        self.employee = make_employee(salary=60000)
        self.inactive = make_employee(
            "Old Employee", "old@example.com", status=Employee.Status.INACTIVE
        )

    def test_decimal_calculation_exact(self):
        calc = services.calculate_payslip(self.employee, 2026, 11)
        self.assertEqual(calc["base_salary"], Decimal("60000.00"))
        self.assertEqual(calc["allowances"], Decimal("6000.00"))
        self.assertEqual(calc["gross_pay"], Decimal("66000.00"))
        self.assertEqual(calc["pf_deduction"], Decimal("7200.00"))
        self.assertEqual(calc["tax_deduction"], Decimal("3300.00"))
        self.assertEqual(calc["net_pay"], Decimal("55500.00"))
        self.assertIsInstance(calc["net_pay"], Decimal)

    def test_unpaid_leave_deduction(self):
        LeaveRequest.objects.create(
            employee=self.employee, leave_type=LeaveRequest.LeaveType.UNPAID,
            start_date=date(2026, 11, 10), end_date=date(2026, 11, 12),
            status=LeaveRequest.Status.APPROVED,
        )
        calc = services.calculate_payslip(self.employee, 2026, 11)
        self.assertEqual(calc["unpaid_leave_days"], 3)
        self.assertEqual(calc["unpaid_leave_deduction"], Decimal("6000.00"))
        self.assertEqual(calc["net_pay"], Decimal("49500.00"))

    def test_generate_excludes_inactive_and_workflow(self):
        run = services.generate_payroll(2026, 11)
        self.assertEqual(run.payslips.count(), 1)
        with self.assertRaises(ValueError):
            run.mark_paid()  # draft cannot be paid
        run.approve()
        with self.assertRaises(ValueError):
            services.generate_payroll(2026, 11)  # approved is locked
        run.mark_paid()
        self.assertEqual(run.status, PayrollRun.Status.PAID)
        self.assertIsNotNone(run.paid_at)


class RecruitmentTests(TestCase):
    def setUp(self):
        self.job = JobPosting.objects.create(
            title="Backend Developer", department="engineering", openings=2
        )
        self.candidate = Candidate.objects.create(
            job=self.job, name="Kavya Menon", email="KAVYA@example.com",
            expected_salary=85000,
        )

    def test_email_lowercased_and_unique_per_job(self):
        self.assertEqual(self.candidate.email, "kavya@example.com")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Candidate.objects.create(
                    job=self.job, name="Copy", email="kavya@example.com"
                )

    def test_stage_transitions_validated(self):
        with self.assertRaises(ValueError):
            self.candidate.move_to(Candidate.Stage.OFFER)  # skips stages
        self.candidate.move_to(Candidate.Stage.SCREENING)
        self.candidate.move_to(Candidate.Stage.INTERVIEW)
        self.candidate.move_to(Candidate.Stage.OFFER)
        self.assertEqual(self.candidate.stage, Candidate.Stage.OFFER)

    def test_hire_creates_employee(self):
        for stage in ("screening", "interview", "offer"):
            self.candidate.move_to(stage)
        employee = services.hire_candidate(self.candidate)
        self.assertEqual(employee.email, "kavya@example.com")
        self.assertEqual(employee.salary, 85000)
        self.assertEqual(employee.department, "Engineering")
        self.candidate.refresh_from_db()
        self.assertEqual(self.candidate.stage, Candidate.Stage.HIRED)
        self.assertEqual(self.candidate.hired_employee, employee)

    def test_hire_duplicate_safe_links_existing(self):
        existing = make_employee("Kavya Menon", "kavya@example.com")
        for stage in ("screening", "interview", "offer"):
            self.candidate.move_to(stage)
        employee = services.hire_candidate(self.candidate)
        self.assertEqual(employee.pk, existing.pk)
        self.assertEqual(Employee.objects.filter(email="kavya@example.com").count(), 1)

    def test_funnel_counts_and_conversion(self):
        Candidate.objects.create(
            job=self.job, name="Hired One", email="hired@example.com",
            stage=Candidate.Stage.HIRED,
        )
        funnel = services.recruitment_funnel()
        self.assertEqual(funnel["total_candidates"], 2)
        self.assertEqual(funnel["hire_conversion_percent"], 50.0)


class AuditNotificationTests(TestCase):
    def test_audit_entries_for_create_update_delete(self):
        employee = make_employee()
        employee.salary = 70000
        employee.save()
        employee.delete()
        actions = list(
            AuditLog.objects.filter(model_name="Employee")
            .order_by("created_at").values_list("action", flat=True)
        )
        self.assertEqual(actions, ["created", "updated", "deleted"])

    def test_leave_approval_notifies_employee(self):
        employee = make_employee()
        user = make_role_user("priya", services.ROLE_EMPLOYEE, employee)
        hr = User.objects.create(username="hr")
        leave = LeaveRequest.objects.create(
            employee=employee, leave_type="annual",
            start_date=timezone.localdate() + timedelta(days=5),
            end_date=timezone.localdate() + timedelta(days=6),
        )
        leave.approve(hr)
        self.assertTrue(
            Notification.objects.filter(recipient=user, title="Leave approved").exists()
        )

    def test_payroll_approval_notifies_employees(self):
        employee = make_employee()
        user = make_role_user("priya", services.ROLE_EMPLOYEE, employee)
        run = services.generate_payroll(2026, 11)
        run.approve()
        self.assertTrue(
            Notification.objects.filter(recipient=user, title="Payslip ready").exists()
        )

    def test_candidate_stage_change_notifies_hr(self):
        hr = make_role_user("hradmin", services.ROLE_HR_ADMIN)
        job = JobPosting.objects.create(title="Dev", department="Engineering")
        candidate = Candidate.objects.create(
            job=job, name="Kavya", email="kavya@example.com"
        )
        candidate.move_to(Candidate.Stage.SCREENING)
        self.assertTrue(
            Notification.objects.filter(
                recipient=hr, title="Candidate stage changed"
            ).exists()
        )

    def test_audit_page_hr_only_and_notifications_own(self):
        employee = make_employee()
        employee_user = make_role_user("priya", services.ROLE_EMPLOYEE, employee)
        hr_user = make_role_user("hradmin", services.ROLE_HR_ADMIN)
        Notification.objects.create(recipient=employee_user, title="Hello")
        self.client.force_login(employee_user)
        self.assertEqual(self.client.get(reverse("audit_list")).status_code, 403)
        response = self.client.get(reverse("notifications"))
        self.assertContains(response, "Hello")
        self.client.post(reverse("notifications"))
        self.assertFalse(
            Notification.objects.filter(recipient=employee_user, is_read=False).exists()
        )
        self.client.force_login(hr_user)
        self.assertEqual(self.client.get(reverse("audit_list")).status_code, 200)


class DashboardV3Tests(TestCase):
    def test_dashboard_widgets_and_new_charts(self):
        user = User.objects.create(username="viewer")
        make_employee()
        self.client.force_login(user)
        response = self.client.get(reverse("home"))
        for text in ("Present Today", "Open Jobs", "Pending Approvals",
                     'id="payroll-labels"', 'id="funnel-labels"'):
            self.assertContains(response, text)


class SeedV3Tests(TestCase):
    def test_seed_all_modules_idempotent(self):
        call_command("create_demo_user")
        counts1 = (
            Employee.objects.count(), Attendance.objects.count(),
            PayrollRun.objects.count(), Payslip.objects.count(),
            JobPosting.objects.count(), Candidate.objects.count(),
        )
        call_command("create_demo_user")
        counts2 = (
            Employee.objects.count(), Attendance.objects.count(),
            PayrollRun.objects.count(), Payslip.objects.count(),
            JobPosting.objects.count(), Candidate.objects.count(),
        )
        self.assertEqual(counts1, counts2)
        self.assertEqual(counts1[0], 12)
        self.assertGreater(counts1[1], 100)
        self.assertEqual(counts1[2:], (2, 22, 3, 10))
        for username in ("demo", "manager", "employee"):
            user = User.objects.get(username=username)
            self.assertTrue(user.check_password("demo1234"), username)
        self.assertTrue(
            PayrollRun.objects.filter(status=PayrollRun.Status.APPROVED).exists()
        )


class HRMSAPITests(APITestCase):
    def setUp(self):
        self.employee = make_employee()
        self.other = make_employee("Other", "other@example.com")
        self.hr = make_role_user("hradmin", services.ROLE_HR_ADMIN)
        self.employee_user = make_role_user(
            "priya", services.ROLE_EMPLOYEE, self.employee
        )

    def test_attendance_check_in_api(self):
        self.client.force_authenticate(self.employee_user)
        response = self.client.post("/api/attendance/check-in/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn(response.data["result"], ("checked_in", "on_leave"))
        response = self.client.get("/api/attendance/summary/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn("today", response.data)

    def test_payroll_generate_approve_api(self):
        self.client.force_authenticate(self.hr)
        response = self.client.post(
            "/api/payroll-runs/generate/", {"year": 2026, "month": 10}, format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        run_id = response.data["id"]
        response = self.client.post(f"/api/payroll-runs/{run_id}/approve/")
        self.assertEqual(response.data["status"], "approved")
        response = self.client.post(f"/api/payroll-runs/{run_id}/pay/")
        self.assertEqual(response.data["status"], "paid")

    def test_payslip_api_scoped_to_own(self):
        services.generate_payroll(2026, 11)
        self.client.force_authenticate(self.employee_user)
        response = self.client.get("/api/payslips/")
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(response.data["results"][0]["employee"], self.employee.id)

    def test_candidate_move_api_validates_transition(self):
        job = JobPosting.objects.create(title="Dev", department="Engineering")
        candidate = Candidate.objects.create(
            job=job, name="Kavya", email="kavya@example.com"
        )
        self.client.force_authenticate(self.hr)
        response = self.client.post(
            f"/api/candidates/{candidate.id}/move/", {"stage": "offer"}, format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        response = self.client.post(
            f"/api/candidates/{candidate.id}/move/", {"stage": "screening"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        response = self.client.get("/api/candidates/funnel/")
        self.assertEqual(response.data["total_candidates"], 1)

    def test_notifications_api_own_only(self):
        Notification.objects.create(recipient=self.employee_user, title="Mine")
        Notification.objects.create(recipient=self.hr, title="HR only")
        self.client.force_authenticate(self.employee_user)
        response = self.client.get("/api/notifications/")
        self.assertEqual(response.data["count"], 1)
        response = self.client.post("/api/notifications/mark-read/")
        self.assertEqual(response.data["marked_read"], 1)
