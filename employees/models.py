from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone


def normalize_department_name(value):
    """Title-cases a department name while preserving short acronyms
    (IT, HR, R&D, ...) that Python's naive str.title() would otherwise
    mangle into "It" / "Hr" / "R&D" -> "R&D" stays, but "IT" -> "It" is wrong.
    """
    words = value.strip().split()
    normalized_words = [
        word if word.isupper() and len(word) <= 4 else word.capitalize()
        for word in words
    ]
    return " ".join(normalized_words)


def validate_not_future(value):
    if value > timezone.localdate():
        raise ValidationError("Date joined cannot be in the future.")


class Employee(models.Model):
    """Represents a single employee record managed through the system."""

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        ON_LEAVE = "on_leave", "On Leave"
        INACTIVE = "inactive", "Inactive"

    name = models.CharField(max_length=100)
    # Unique (case-insensitively, via lower-casing in save()/forms/API) so the
    # same person cannot be created twice by CRUD, the API, or CSV import.
    email = models.EmailField(unique=True)
    department = models.CharField(max_length=50, db_index=True)
    salary = models.PositiveIntegerField(
        validators=[
            MinValueValidator(1, message="Salary must be greater than zero."),
            MaxValueValidator(
                100_000_000, message="Salary looks unrealistically large."
            ),
        ]
    )
    status = models.CharField(
        max_length=10, choices=Status.choices, default=Status.ACTIVE, db_index=True
    )
    date_joined = models.DateField(
        default=timezone.localdate, validators=[validate_not_future]
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "Employee"
        verbose_name_plural = "Employees"
        indexes = [
            models.Index(fields=["department"]),
            models.Index(fields=["status"]),
        ]

    def __str__(self):
        return f"{self.name} ({self.department})"

    @property
    def tenure_years(self):
        """Whole years since joining (never negative)."""
        today = timezone.localdate()
        years = today.year - self.date_joined.year
        if (today.month, today.day) < (self.date_joined.month, self.date_joined.day):
            years -= 1
        return max(years, 0)

    def save(self, *args, **kwargs):
        # Normalize free-text department names (e.g. "finance" / "FINANCE" / "Finance"
        # all collapse to one consistent value, while acronyms like "IT" or "HR"
        # are preserved) so search, grouping, and the analytics charts don't
        # fragment the same department into duplicates.
        if self.department:
            self.department = normalize_department_name(self.department)
        self.name = self.name.strip()
        self.email = self.email.strip().lower()
        super().save(*args, **kwargs)


class LeaveRequest(models.Model):
    """A leave application with a pending -> approved/rejected workflow."""

    class LeaveType(models.TextChoices):
        ANNUAL = "annual", "Annual"
        SICK = "sick", "Sick"
        CASUAL = "casual", "Casual"
        UNPAID = "unpaid", "Unpaid"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"

    employee = models.ForeignKey(
        Employee, on_delete=models.CASCADE, related_name="leave_requests"
    )
    leave_type = models.CharField(
        max_length=10, choices=LeaveType.choices, default=LeaveType.ANNUAL
    )
    start_date = models.DateField()
    end_date = models.DateField()
    reason = models.TextField(blank=True)
    status = models.CharField(
        max_length=10, choices=Status.choices, default=Status.PENDING, db_index=True
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviewed_leave_requests",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["status", "start_date"]),
            models.Index(fields=["start_date", "end_date"]),
        ]

    def __str__(self):
        return (
            f"{self.employee.name} — {self.get_leave_type_display()} "
            f"{self.start_date} to {self.end_date} ({self.get_status_display()})"
        )

    @property
    def days(self):
        """Inclusive number of calendar days covered by the request."""
        return (self.end_date - self.start_date).days + 1

    def covers(self, day):
        return self.start_date <= day <= self.end_date

    def clean(self):
        super().clean()
        errors = {}
        if self.start_date and self.end_date and self.end_date < self.start_date:
            errors["end_date"] = "End date cannot be before the start date."
        if self.employee_id and self.start_date and self.end_date and not errors:
            # A pending/approved request may not overlap another
            # pending/approved request for the same employee.
            overlapping = LeaveRequest.objects.filter(
                employee_id=self.employee_id,
                status__in=[self.Status.PENDING, self.Status.APPROVED],
                start_date__lte=self.end_date,
                end_date__gte=self.start_date,
            )
            if self.pk:
                overlapping = overlapping.exclude(pk=self.pk)
            if overlapping.exists():
                errors["start_date"] = (
                    "This overlaps an existing pending/approved leave request "
                    "for this employee."
                )
        if errors:
            raise ValidationError(errors)

    def _review(self, user, new_status):
        if self.status != self.Status.PENDING:
            raise ValueError(
                f"Only pending requests can be reviewed (this one is {self.status})."
            )
        self.status = new_status
        self.reviewed_by = user
        self.reviewed_at = timezone.now()
        self.save(update_fields=["status", "reviewed_by", "reviewed_at", "updated_at"])
        # Keep the employee's headline status in sync when approved leave
        # covers today; future-dated leave does not change it yet.
        if new_status == self.Status.APPROVED and self.covers(timezone.localdate()):
            if self.employee.status == Employee.Status.ACTIVE:
                self.employee.status = Employee.Status.ON_LEAVE
                self.employee.save(update_fields=["status", "updated_at"])
        return self

    def approve(self, user):
        return self._review(user, self.Status.APPROVED)

    def reject(self, user):
        return self._review(user, self.Status.REJECTED)
