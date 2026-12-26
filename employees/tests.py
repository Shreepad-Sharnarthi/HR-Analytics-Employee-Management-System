from django.contrib.auth.models import Permission, User
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from .models import Employee


class EmployeeModelTests(TestCase):
    def test_string_representation(self):
        employee = Employee.objects.create(
            name="Jane Doe", email="jane@example.com", department="Engineering", salary=50000
        )
        self.assertEqual(str(employee), "Jane Doe (Engineering)")

    def test_department_is_normalized_on_save(self):
        employee = Employee.objects.create(
            name="Jane Doe", email="JANE@EXAMPLE.COM", department="  engineering ", salary=50000
        )
        self.assertEqual(employee.department, "Engineering")
        self.assertEqual(employee.email, "jane@example.com")

    def test_negative_or_zero_salary_is_invalid(self):
        employee = Employee(name="Jane Doe", email="jane@example.com", department="IT", salary=0)
        with self.assertRaises(ValidationError):
            employee.full_clean()

    def test_default_status_is_active(self):
        employee = Employee.objects.create(
            name="Jane Doe", email="jane@example.com", department="IT", salary=50000
        )
        self.assertEqual(employee.status, Employee.Status.ACTIVE)


class AuthenticationTests(TestCase):
    def test_dashboard_redirects_anonymous_user_to_login(self):
        response = self.client.get(reverse("home"))
        self.assertRedirects(response, f"{reverse('login')}?next={reverse('home')}")

    def test_login_with_valid_credentials(self):
        User.objects.create_user(username="staffuser", password="strong-pass-123")
        response = self.client.post(
            reverse("login"), {"username": "staffuser", "password": "strong-pass-123"}
        )
        self.assertRedirects(response, reverse("home"))

    def test_login_with_invalid_credentials_shows_error(self):
        response = self.client.post(
            reverse("login"), {"username": "nobody", "password": "wrong"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Please enter a correct", status_code=200)


class EmployeeCRUDPermissionTests(TestCase):
    """Verifies that Add/Edit/Delete are actually gated by Django permissions,
    not just hidden in the template."""

    def setUp(self):
        self.employee = Employee.objects.create(
            name="Jane Doe", email="jane@example.com", department="IT", salary=50000
        )
        self.viewer = User.objects.create_user(username="viewer", password="pass-123456")
        self.editor = User.objects.create_user(username="editor", password="pass-123456")
        self.editor.user_permissions.add(
            Permission.objects.get(codename="add_employee"),
            Permission.objects.get(codename="change_employee"),
            Permission.objects.get(codename="delete_employee"),
        )

    def test_user_without_permission_cannot_add_employee(self):
        self.client.login(username="viewer", password="pass-123456")
        response = self.client.get(reverse("add_employee"))
        self.assertEqual(response.status_code, 403)

    def test_user_with_permission_can_add_employee(self):
        self.client.login(username="editor", password="pass-123456")
        response = self.client.post(reverse("add_employee"), {
            "name": "John Smith",
            "email": "john@example.com",
            "department": "Sales",
            "salary": 45000,
            "status": Employee.Status.ACTIVE,
            "date_joined": "2026-01-01",
        })
        self.assertRedirects(response, reverse("home"))
        self.assertTrue(Employee.objects.filter(email="john@example.com").exists())

    def test_delete_requires_post_not_get(self):
        """GET on the delete URL must only show a confirmation page — it
        must NOT delete the record. This guards against the state-changing
        GET request anti-pattern."""
        self.client.login(username="editor", password="pass-123456")
        response = self.client.get(reverse("delete_employee", args=[self.employee.id]))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(Employee.objects.filter(id=self.employee.id).exists())

    def test_delete_via_post_removes_record(self):
        self.client.login(username="editor", password="pass-123456")
        response = self.client.post(reverse("delete_employee", args=[self.employee.id]))
        self.assertRedirects(response, reverse("home"))
        self.assertFalse(Employee.objects.filter(id=self.employee.id).exists())


class CSVImportExportTests(TestCase):
    def setUp(self):
        self.editor = User.objects.create_user(username="editor", password="pass-123456")
        self.editor.user_permissions.add(
            Permission.objects.get(codename="add_employee"),
            Permission.objects.get(codename="view_employee"),
        )
        self.client.login(username="editor", password="pass-123456")

    def test_export_returns_csv(self):
        Employee.objects.create(name="Jane", email="jane@example.com", department="IT", salary=50000)
        response = self.client.get(reverse("export_employees"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "text/csv")

    def test_import_creates_valid_rows_and_skips_invalid_ones(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        csv_content = (
            "name,email,department,salary\n"
            "Valid User,valid@example.com,Engineering,60000\n"
            "Bad Salary,bad@example.com,Sales,not-a-number\n"
        )
        upload = SimpleUploadedFile(
            "import.csv", csv_content.encode("utf-8"), content_type="text/csv"
        )
        response = self.client.post(reverse("import_employees"), {"csv_file": upload})
        self.assertRedirects(response, reverse("home"))
        self.assertTrue(Employee.objects.filter(email="valid@example.com").exists())
        self.assertFalse(Employee.objects.filter(email="bad@example.com").exists())


class EmployeeAPITests(APITestCase):
    def setUp(self):
        self.employee = Employee.objects.create(
            name="Jane Doe", email="jane@example.com", department="IT", salary=50000
        )
        self.editor = User.objects.create_user(username="editor", password="pass-123456")
        self.editor.user_permissions.add(
            Permission.objects.get(codename="view_employee"),
            Permission.objects.get(codename="add_employee"),
            Permission.objects.get(codename="change_employee"),
            Permission.objects.get(codename="delete_employee"),
        )

    def test_unauthenticated_request_is_rejected(self):
        response = self.client.get("/api/employees/")
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_authenticated_user_can_list_employees(self):
        self.client.login(username="editor", password="pass-123456")
        response = self.client.get("/api/employees/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 1)

    def test_stats_endpoint_returns_aggregates(self):
        self.client.login(username="editor", password="pass-123456")
        response = self.client.get("/api/employees/stats/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["total_employees"], 1)

    def test_create_employee_via_api(self):
        self.client.login(username="editor", password="pass-123456")
        response = self.client.post("/api/employees/", {
            "name": "New Hire",
            "email": "new@example.com",
            "department": "Marketing",
            "salary": 40000,
            "status": Employee.Status.ACTIVE,
            "date_joined": "2026-01-01",
        })
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(Employee.objects.filter(email="new@example.com").exists())


# ---------------------------------------------------------------------------
# Regression tests for bugs found in the 2026-12-26 audit + leave/analytics
# ---------------------------------------------------------------------------

from datetime import date, timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.utils import timezone

from .analytics import get_dashboard_analytics
from .models import LeaveRequest


def make_user(username, *codenames):
    user = User.objects.create_user(username=username, password="pass-123456")
    for codename in codenames:
        user.user_permissions.add(Permission.objects.get(codename=codename))
    return user


class BugRegressionTests(TestCase):
    def setUp(self):
        self.editor = make_user(
            "editor", "view_employee", "add_employee",
            "change_employee", "delete_employee",
        )
        self.viewer = make_user("viewer")

    def test_dashboard_chart_data_is_rendered(self):
        """json_script tags were outside the content block and discarded,
        so every dashboard chart threw a JS error and never drew."""
        Employee.objects.create(
            name="Jane", email="jane@example.com", department="IT", salary=50000
        )
        self.client.force_login(self.viewer)
        response = self.client.get(reverse("home"))
        self.assertContains(response, 'id="department-labels"')
        self.assertContains(response, 'id="status-colors"')
        self.assertContains(response, 'id="hiring-labels"')

    def test_status_chart_colors_match_status(self):
        Employee.objects.create(
            name="Ina", email="ina@example.com", department="IT",
            salary=1, status=Employee.Status.INACTIVE,
        )
        analytics = get_dashboard_analytics()
        self.assertEqual(analytics["status_labels"], ["Inactive"])
        self.assertEqual(analytics["status_colors"], ["#dc2626"])

    def test_payroll_excludes_inactive_employees(self):
        Employee.objects.create(
            name="Act", email="act@example.com", department="IT", salary=60000
        )
        Employee.objects.create(
            name="Ina", email="ina@example.com", department="IT",
            salary=90000, status=Employee.Status.INACTIVE,
        )
        analytics = get_dashboard_analytics()
        self.assertEqual(analytics["total_salary"], 60000)
        self.assertEqual(analytics["average_salary"], 60000)

    def test_duplicate_email_rejected_case_insensitively_in_form(self):
        Employee.objects.create(
            name="Jane", email="jane@example.com", department="IT", salary=50000
        )
        self.client.force_login(self.editor)
        response = self.client.post(reverse("add_employee"), {
            "name": "Jane Two", "email": "JANE@EXAMPLE.COM",
            "department": "IT", "salary": 50000,
            "status": "active", "date_joined": "2026-01-01",
        })
        self.assertEqual(response.status_code, 200)  # form re-rendered
        self.assertEqual(Employee.objects.filter(email="jane@example.com").count(), 1)

    def test_anonymous_user_redirected_to_login_not_403(self):
        for url_name in ("add_employee", "import_employees", "leave_apply"):
            response = self.client.get(reverse(url_name))
            self.assertEqual(response.status_code, 302, url_name)
            self.assertIn(reverse("login"), response.url)

    def test_export_requires_view_permission(self):
        Employee.objects.create(
            name="Jane", email="jane@example.com", department="IT", salary=50000
        )
        self.client.force_login(self.viewer)
        self.assertEqual(
            self.client.get(reverse("export_employees")).status_code, 403
        )

    def test_empty_export_still_has_header(self):
        self.client.force_login(self.editor)
        response = self.client.get(reverse("export_employees"))
        self.assertIn(b"id,name,email,department,salary,status,date_joined",
                      response.content)

    def test_export_neutralizes_formula_injection(self):
        Employee.objects.create(
            name="=2+5", email="evil@example.com", department="IT", salary=1
        )
        self.client.force_login(self.editor)
        response = self.client.get(reverse("export_employees"))
        self.assertIn(b"'=2+5", response.content)

    def test_future_date_joined_rejected(self):
        employee = Employee(
            name="Future", email="f@example.com", department="IT", salary=1,
            date_joined=timezone.localdate() + timedelta(days=30),
        )
        with self.assertRaises(ValidationError):
            employee.full_clean()

    def test_pagination_preserves_encoded_search(self):
        for i in range(8):
            Employee.objects.create(
                name=f"A&B {i}", email=f"ab{i}@example.com",
                department="IT", salary=1000,
            )
        self.client.force_login(self.viewer)
        response = self.client.get(reverse("home"), {"search": "A&B"})
        self.assertContains(response, "search=A%26B")


class CSVImportRegressionTests(TestCase):
    def setUp(self):
        self.editor = make_user("editor", "view_employee", "add_employee")
        self.client.force_login(self.editor)

    def _import(self, content, name="import.csv"):
        upload = SimpleUploadedFile(name, content.encode("utf-8"),
                                      content_type="text/csv")
        return self.client.post(reverse("import_employees"), {"csv_file": upload})

    def test_blank_name_and_invalid_email_rows_skipped(self):
        # Blank cells used to become the literal string "nan"; invalid
        # emails were imported unchecked.
        self._import(
            "name,email,department,salary\n"
            ",noname@example.com,Sales,40000\n"
            "Bad Email,not-an-email,Sales,40000\n"
            "Good,good@example.com,Sales,40000\n"
        )
        self.assertFalse(Employee.objects.filter(name="nan").exists())
        self.assertFalse(Employee.objects.filter(email="not-an-email").exists())
        self.assertTrue(Employee.objects.filter(email="good@example.com").exists())

    def test_duplicate_emails_skipped_in_file_and_db(self):
        Employee.objects.create(
            name="Jane", email="jane@example.com", department="IT", salary=1
        )
        self._import(
            "name,email,department,salary\n"
            "Jane Again,JANE@example.com,IT,70000\n"
            "New,new@example.com,IT,70000\n"
            "New Again,new@example.com,IT,70000\n"
        )
        self.assertEqual(Employee.objects.filter(email="jane@example.com").count(), 1)
        self.assertEqual(Employee.objects.filter(email="new@example.com").count(), 1)

    def test_status_and_date_joined_columns_honoured(self):
        self._import(
            "name,email,department,salary,status,date_joined\n"
            "Old,old@example.com,IT,70000,inactive,2019-05-05\n"
            "Bad Status,bs@example.com,IT,70000,retired,2019-05-05\n"
            "Bad Date,bd@example.com,IT,70000,active,2999-01-01\n"
        )
        old = Employee.objects.get(email="old@example.com")
        self.assertEqual(old.status, Employee.Status.INACTIVE)
        self.assertEqual(old.date_joined, date(2019, 5, 5))
        self.assertFalse(Employee.objects.filter(email="bs@example.com").exists())
        self.assertFalse(Employee.objects.filter(email="bd@example.com").exists())

    def test_fractional_salary_skipped_whole_float_accepted(self):
        self._import(
            "name,email,department,salary\n"
            "Frac,frac@example.com,IT,60000.50\n"
            "Whole,whole@example.com,IT,60000.0\n"
        )
        self.assertFalse(Employee.objects.filter(email="frac@example.com").exists())
        self.assertTrue(Employee.objects.filter(email="whole@example.com").exists())


class LeaveManagementTests(TestCase):
    def setUp(self):
        self.employee = Employee.objects.create(
            name="Jane Doe", email="jane@example.com", department="IT", salary=50000
        )
        self.hr = make_user(
            "hr", "view_leaverequest", "add_leaverequest", "change_leaverequest"
        )
        self.viewer = make_user("viewer")
        self.today = timezone.localdate()

    def _leave(self, start_offset=7, end_offset=9, **kwargs):
        return LeaveRequest.objects.create(
            employee=self.employee,
            start_date=self.today + timedelta(days=start_offset),
            end_date=self.today + timedelta(days=end_offset),
            **kwargs,
        )

    def test_days_is_inclusive(self):
        self.assertEqual(self._leave(0, 0).days, 1)
        self.assertEqual(self._leave(10, 12).days, 3)

    def test_end_before_start_invalid(self):
        leave = LeaveRequest(
            employee=self.employee,
            start_date=self.today + timedelta(days=5),
            end_date=self.today + timedelta(days=1),
        )
        with self.assertRaises(ValidationError):
            leave.full_clean()

    def test_overlapping_pending_leave_invalid(self):
        self._leave(7, 11)
        overlapping = LeaveRequest(
            employee=self.employee,
            start_date=self.today + timedelta(days=10),
            end_date=self.today + timedelta(days=14),
        )
        with self.assertRaises(ValidationError):
            overlapping.full_clean()

    def test_rejected_leave_does_not_block_new_request(self):
        self._leave(7, 11, status=LeaveRequest.Status.REJECTED)
        new = LeaveRequest(
            employee=self.employee,
            start_date=self.today + timedelta(days=8),
            end_date=self.today + timedelta(days=9),
        )
        new.full_clean()  # must not raise

    def test_approve_current_leave_sets_employee_on_leave(self):
        leave = self._leave(-1, 2)
        leave.approve(self.hr)
        self.employee.refresh_from_db()
        self.assertEqual(leave.status, LeaveRequest.Status.APPROVED)
        self.assertEqual(leave.reviewed_by, self.hr)
        self.assertEqual(self.employee.status, Employee.Status.ON_LEAVE)

    def test_approve_future_leave_keeps_employee_active(self):
        self._leave(30, 32).approve(self.hr)
        self.employee.refresh_from_db()
        self.assertEqual(self.employee.status, Employee.Status.ACTIVE)

    def test_cannot_review_twice(self):
        leave = self._leave()
        leave.reject(self.hr)
        with self.assertRaises(ValueError):
            leave.approve(self.hr)

    def test_apply_and_approve_via_web(self):
        self.client.force_login(self.hr)
        response = self.client.post(reverse("leave_apply"), {
            "employee": self.employee.id,
            "leave_type": "annual",
            "start_date": (self.today + timedelta(days=7)).isoformat(),
            "end_date": (self.today + timedelta(days=9)).isoformat(),
            "reason": "Trip",
        })
        self.assertRedirects(response, reverse("leave_list"))
        leave = LeaveRequest.objects.get()
        self.assertEqual(leave.status, LeaveRequest.Status.PENDING)

        response = self.client.post(reverse("leave_approve", args=[leave.id]))
        self.assertRedirects(response, reverse("leave_list"))
        leave.refresh_from_db()
        self.assertEqual(leave.status, LeaveRequest.Status.APPROVED)

    def test_review_requires_permission_and_post(self):
        leave = self._leave()
        self.client.force_login(self.viewer)
        self.assertEqual(
            self.client.post(reverse("leave_approve", args=[leave.id])).status_code,
            403,
        )
        self.client.force_login(self.hr)
        self.assertEqual(
            self.client.get(reverse("leave_approve", args=[leave.id])).status_code,
            405,
        )
        leave.refresh_from_db()
        self.assertEqual(leave.status, LeaveRequest.Status.PENDING)


class AnalyticsTests(TestCase):
    def test_hiring_trend_and_salary_distribution(self):
        today = timezone.localdate()
        Employee.objects.create(
            name="New", email="new@example.com", department="IT",
            salary=120000, date_joined=today,
        )
        Employee.objects.create(
            name="Old", email="old@example.com", department="Sales",
            salary=40000, date_joined=today - timedelta(days=900),
        )
        analytics = get_dashboard_analytics()
        self.assertEqual(len(analytics["hiring_labels"]), 12)
        self.assertEqual(analytics["hiring_counts"][-1], 1)
        self.assertEqual(
            dict(zip(analytics["salary_labels"], analytics["salary_counts"])),
            {"< ₹50k": 1, "₹50k–75k": 0, "₹75k–100k": 0, "₹100k+": 1},
        )
        self.assertGreater(analytics["average_tenure_years"], 0)

    def test_leave_widgets(self):
        employee = Employee.objects.create(
            name="Jane", email="jane@example.com", department="IT", salary=1
        )
        today = timezone.localdate()
        LeaveRequest.objects.create(
            employee=employee, start_date=today - timedelta(days=1),
            end_date=today + timedelta(days=1),
            status=LeaveRequest.Status.APPROVED,
        )
        LeaveRequest.objects.create(
            employee=employee, start_date=today + timedelta(days=10),
            end_date=today + timedelta(days=11),
        )
        analytics = get_dashboard_analytics()
        self.assertEqual(analytics["on_leave_today_count"], 1)
        self.assertEqual(analytics["pending_leave_count"], 1)


class LeaveAPITests(APITestCase):
    def setUp(self):
        self.employee = Employee.objects.create(
            name="Jane Doe", email="jane@example.com", department="IT", salary=50000
        )
        self.hr = make_user(
            "hr", "view_employee", "view_leaverequest",
            "add_leaverequest", "change_leaverequest", "delete_leaverequest",
        )
        self.today = timezone.localdate()
        self.client.force_login(self.hr)

    def test_create_and_approve_leave_via_api(self):
        response = self.client.post("/api/leave-requests/", {
            "employee": self.employee.id,
            "leave_type": "sick",
            "start_date": (self.today - timedelta(days=1)).isoformat(),
            "end_date": (self.today + timedelta(days=1)).isoformat(),
            "reason": "Fever",
        })
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["days"], 3)
        leave_id = response.data["id"]

        response = self.client.post(f"/api/leave-requests/{leave_id}/approve/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["status"], "approved")
        self.employee.refresh_from_db()
        self.assertEqual(self.employee.status, Employee.Status.ON_LEAVE)

        # Reviewing again is a 400, not a silent success.
        response = self.client.post(f"/api/leave-requests/{leave_id}/reject/")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_overlapping_leave_rejected_by_api(self):
        LeaveRequest.objects.create(
            employee=self.employee,
            start_date=self.today + timedelta(days=7),
            end_date=self.today + timedelta(days=11),
        )
        response = self.client.post("/api/leave-requests/", {
            "employee": self.employee.id,
            "leave_type": "annual",
            "start_date": (self.today + timedelta(days=10)).isoformat(),
            "end_date": (self.today + timedelta(days=12)).isoformat(),
        })
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_api_read_requires_view_permission(self):
        self.client.force_login(make_user("noperms"))
        self.assertEqual(self.client.get("/api/employees/").status_code, 403)
        self.assertEqual(self.client.get("/api/leave-requests/").status_code, 403)

    def test_duplicate_email_case_insensitive_api_400_not_500(self):
        response = self.client.post("/api/employees/", {
            "name": "Jane Two", "email": "JANE@EXAMPLE.COM",
            "department": "IT", "salary": 1, "status": "active",
            "date_joined": "2026-01-01",
        })
        # add_employee permission not granted to hr -> 403 is also acceptable
        # proof it is not a 500; grant it and check the real validation path.
        self.assertIn(response.status_code, (400, 403))
        self.hr.user_permissions.add(Permission.objects.get(codename="add_employee"))
        response = self.client.post("/api/employees/", {
            "name": "Jane Two", "email": "JANE@EXAMPLE.COM",
            "department": "IT", "salary": 1, "status": "active",
            "date_joined": "2026-01-01",
        })
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)


class DemoSeedTests(TestCase):
    def test_create_demo_user_seeds_employees_and_leaves_idempotently(self):
        call_command("create_demo_user")
        call_command("create_demo_user")
        self.assertEqual(Employee.objects.count(), 12)
        self.assertEqual(LeaveRequest.objects.count(), 6)
        self.assertTrue(
            LeaveRequest.objects.filter(status=LeaveRequest.Status.PENDING).exists()
        )
        analytics = get_dashboard_analytics()
        self.assertEqual(analytics["on_leave_today_count"], 2)
        self.assertEqual(analytics["pending_leave_count"], 2)
        demo = User.objects.get(username="demo")
        self.assertTrue(demo.check_password("demo1234"))
