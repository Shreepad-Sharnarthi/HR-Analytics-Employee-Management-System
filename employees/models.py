from django.core.validators import MinValueValidator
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


class Employee(models.Model):
    """Represents a single employee record managed through the system."""

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        ON_LEAVE = "on_leave", "On Leave"
        INACTIVE = "inactive", "Inactive"

    name = models.CharField(max_length=100)
    email = models.EmailField()
    department = models.CharField(max_length=50, db_index=True)
    salary = models.PositiveIntegerField(
        validators=[MinValueValidator(1, message="Salary must be greater than zero.")]
    )
    status = models.CharField(
        max_length=10, choices=Status.choices, default=Status.ACTIVE, db_index=True
    )
    date_joined = models.DateField(default=timezone.now)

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
