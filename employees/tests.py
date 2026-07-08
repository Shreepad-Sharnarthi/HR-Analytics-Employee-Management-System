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
        self.editor.user_permissions.add(Permission.objects.get(codename="add_employee"))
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
