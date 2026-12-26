from decimal import Decimal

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
    # Login account for self-service (nullable: not every record has one).
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="employee_profile",
    )
    manager = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="direct_reports",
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

    def clean(self):
        super().clean()
        if self.manager_id:
            if self.pk and self.manager_id == self.pk:
                raise ValidationError({"manager": "An employee cannot manage themselves."})
            # Walk the reporting chain; a cycle would break org-chart logic.
            seen = {self.pk} if self.pk else set()
            node = self.manager
            while node is not None:
                if node.pk in seen:
                    raise ValidationError(
                        {"manager": "This would create a reporting cycle."}
                    )
                seen.add(node.pk)
                node = node.manager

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


# ---------------------------------------------------------------------------
# Attendance
# ---------------------------------------------------------------------------

class Attendance(models.Model):
    """One attendance record per employee per day."""

    class Status(models.TextChoices):
        PRESENT = "present", "Present"
        ABSENT = "absent", "Absent"
        LATE = "late", "Late"
        HALF_DAY = "half_day", "Half Day"
        ON_LEAVE = "on_leave", "On Leave"

    employee = models.ForeignKey(
        Employee, on_delete=models.CASCADE, related_name="attendance_records"
    )
    date = models.DateField(default=timezone.localdate, db_index=True)
    check_in = models.TimeField(null=True, blank=True)
    check_out = models.TimeField(null=True, blank=True)
    status = models.CharField(
        max_length=10, choices=Status.choices, default=Status.PRESENT, db_index=True
    )
    notes = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-date", "employee__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["employee", "date"], name="unique_attendance_employee_date"
            )
        ]
        indexes = [models.Index(fields=["date", "status"])]

    def __str__(self):
        return f"{self.employee.name} {self.date} ({self.get_status_display()})"

    def clean(self):
        super().clean()
        if self.check_in and self.check_out and self.check_out <= self.check_in:
            raise ValidationError(
                {"check_out": "Check-out must be after check-in."}
            )

    @property
    def worked_hours(self):
        if not (self.check_in and self.check_out):
            return None
        from datetime import datetime

        delta = datetime.combine(self.date, self.check_out) - datetime.combine(
            self.date, self.check_in
        )
        return round(delta.total_seconds() / 3600, 2)


# ---------------------------------------------------------------------------
# Payroll
# ---------------------------------------------------------------------------

class PayrollRun(models.Model):
    """A monthly payroll batch: draft -> approved -> paid."""

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        APPROVED = "approved", "Approved"
        PAID = "paid", "Paid"

    # First day of the payroll month, e.g. 2026-11-01.
    month = models.DateField(unique=True)
    status = models.CharField(
        max_length=10, choices=Status.choices, default=Status.DRAFT, db_index=True
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="payroll_runs_created",
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-month"]

    def __str__(self):
        return f"Payroll {self.month:%B %Y} ({self.get_status_display()})"

    def clean(self):
        super().clean()
        if self.month and self.month.day != 1:
            raise ValidationError({"month": "Use the first day of the month."})

    @property
    def total_net(self):
        return sum((p.net_pay for p in self.payslips.all()), Decimal("0.00"))

    @property
    def total_gross(self):
        return sum((p.gross_pay for p in self.payslips.all()), Decimal("0.00"))

    def approve(self):
        if self.status != self.Status.DRAFT:
            raise ValueError("Only a draft payroll can be approved.")
        self.status = self.Status.APPROVED
        self.approved_at = timezone.now()
        self.save(update_fields=["status", "approved_at", "updated_at"])
        return self

    def mark_paid(self):
        if self.status != self.Status.APPROVED:
            raise ValueError("Only an approved payroll can be marked paid.")
        self.status = self.Status.PAID
        self.paid_at = timezone.now()
        self.save(update_fields=["status", "paid_at", "updated_at"])
        return self


class Payslip(models.Model):
    """One employee's pay for one payroll run. All money is Decimal,
    each component rounded to paise (0.01, ROUND_HALF_UP) — see
    employees.services.calculate_payslip for the exact rules."""

    run = models.ForeignKey(
        PayrollRun, on_delete=models.CASCADE, related_name="payslips"
    )
    employee = models.ForeignKey(
        Employee, on_delete=models.CASCADE, related_name="payslips"
    )
    base_salary = models.DecimalField(max_digits=12, decimal_places=2)
    allowances = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    gross_pay = models.DecimalField(max_digits=12, decimal_places=2)
    pf_deduction = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    tax_deduction = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    unpaid_leave_days = models.PositiveIntegerField(default=0)
    unpaid_leave_deduction = models.DecimalField(
        max_digits=12, decimal_places=2, default=0
    )
    net_pay = models.DecimalField(max_digits=12, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["employee__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["run", "employee"], name="unique_payslip_run_employee"
            )
        ]

    def __str__(self):
        return f"Payslip {self.employee.name} {self.run.month:%b %Y}: ₹{self.net_pay}"

    @property
    def total_deductions(self):
        return self.pf_deduction + self.tax_deduction + self.unpaid_leave_deduction


# ---------------------------------------------------------------------------
# Recruitment (ATS-lite)
# ---------------------------------------------------------------------------

class JobPosting(models.Model):
    class Status(models.TextChoices):
        OPEN = "open", "Open"
        CLOSED = "closed", "Closed"

    title = models.CharField(max_length=120)
    department = models.CharField(max_length=50, db_index=True)
    openings = models.PositiveIntegerField(
        default=1, validators=[MinValueValidator(1)]
    )
    description = models.TextField(blank=True)
    status = models.CharField(
        max_length=10, choices=Status.choices, default=Status.OPEN, db_index=True
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.title} ({self.department})"

    def save(self, *args, **kwargs):
        if self.department:
            self.department = normalize_department_name(self.department)
        self.title = self.title.strip()
        super().save(*args, **kwargs)


class Candidate(models.Model):
    class Stage(models.TextChoices):
        APPLIED = "applied", "Applied"
        SCREENING = "screening", "Screening"
        INTERVIEW = "interview", "Interview"
        OFFER = "offer", "Offer"
        HIRED = "hired", "Hired"
        REJECTED = "rejected", "Rejected"

    # Allowed forward moves; hired/rejected are terminal.
    ALLOWED_TRANSITIONS = {
        Stage.APPLIED: {Stage.SCREENING, Stage.REJECTED},
        Stage.SCREENING: {Stage.INTERVIEW, Stage.REJECTED},
        Stage.INTERVIEW: {Stage.OFFER, Stage.REJECTED},
        Stage.OFFER: {Stage.HIRED, Stage.REJECTED},
        Stage.HIRED: set(),
        Stage.REJECTED: set(),
    }

    job = models.ForeignKey(
        JobPosting, on_delete=models.CASCADE, related_name="candidates"
    )
    name = models.CharField(max_length=100)
    email = models.EmailField()
    phone = models.CharField(max_length=20, blank=True)
    stage = models.CharField(
        max_length=10, choices=Stage.choices, default=Stage.APPLIED, db_index=True
    )
    rating = models.PositiveSmallIntegerField(
        null=True, blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(5)],
    )
    expected_salary = models.PositiveIntegerField(null=True, blank=True)
    notes = models.TextField(blank=True)
    applied_date = models.DateField(default=timezone.localdate)
    hired_employee = models.ForeignKey(
        Employee, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="hired_from_candidate",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-applied_date", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["job", "email"], name="unique_candidate_job_email"
            )
        ]

    def __str__(self):
        return f"{self.name} — {self.job.title} ({self.get_stage_display()})"

    def save(self, *args, **kwargs):
        self.name = self.name.strip()
        self.email = self.email.strip().lower()
        super().save(*args, **kwargs)

    def move_to(self, new_stage):
        new_stage = self.Stage(new_stage)
        if new_stage == self.stage:
            return self
        if new_stage not in self.ALLOWED_TRANSITIONS[self.Stage(self.stage)]:
            raise ValueError(
                f"Cannot move candidate from {self.get_stage_display()} "
                f"to {new_stage.label}."
            )
        self.stage = new_stage
        self.save(update_fields=["stage", "updated_at"])
        return self


# ---------------------------------------------------------------------------
# Audit log + notifications
# ---------------------------------------------------------------------------

class AuditLog(models.Model):
    """Append-only record of who changed what (written by signals)."""

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="audit_entries",
    )
    action = models.CharField(max_length=20, db_index=True)  # created/updated/...
    model_name = models.CharField(max_length=50, db_index=True)
    object_id = models.CharField(max_length=50, blank=True)
    object_repr = models.CharField(max_length=250, blank=True)
    summary = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Audit log entry"
        verbose_name_plural = "Audit log"

    def __str__(self):
        return f"{self.created_at:%Y-%m-%d %H:%M} {self.action} {self.object_repr}"


class Notification(models.Model):
    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name="notifications",
    )
    title = models.CharField(max_length=150)
    message = models.CharField(max_length=300, blank=True)
    link = models.CharField(max_length=250, blank=True)
    is_read = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.recipient} — {self.title}"
