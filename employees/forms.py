from django import forms
from django.contrib.auth.forms import AuthenticationForm

from .models import Attendance, Candidate, Employee, JobPosting, LeaveRequest


class BootstrapFormMixin:
    """Applies Bootstrap 5 form-control/form-select classes to every field
    automatically, so individual forms don't need to repeat widget styling."""

    def _style_fields(self):
        for field in self.fields.values():
            widget = field.widget
            existing = widget.attrs.get("class", "")
            if isinstance(widget, (forms.Select, forms.SelectMultiple)):
                css_class = "form-select"
            elif isinstance(widget, forms.CheckboxInput):
                css_class = "form-check-input"
            else:
                css_class = "form-control"
            if css_class not in existing.split():
                widget.attrs["class"] = f"{existing} {css_class}".strip()


class EmployeeForm(BootstrapFormMixin, forms.ModelForm):
    """Used for both creating and editing an Employee record.

    Salary/date validation lives on the model fields (validators), so the
    form, API serializer, and CSV import all enforce identical rules.
    """

    class Meta:
        model = Employee
        fields = ["name", "email", "department", "salary", "status", "date_joined", "manager"]
        widgets = {
            "date_joined": forms.DateInput(attrs={"type": "date"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            self.fields["manager"].queryset = Employee.objects.exclude(
                pk=self.instance.pk
            )
        self.fields["manager"].required = False
        self._style_fields()

    def clean_email(self):
        # Lower-case before the unique check in _post_clean() so
        # "JANE@example.com" correctly collides with "jane@example.com".
        return self.cleaned_data["email"].strip().lower()


class LeaveRequestForm(BootstrapFormMixin, forms.ModelForm):
    """Apply-for-leave form. Date order and overlap rules live in
    LeaveRequest.clean(), which ModelForm runs via full_clean()."""

    class Meta:
        model = LeaveRequest
        fields = ["employee", "leave_type", "start_date", "end_date", "reason"]
        widgets = {
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
            "reason": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Inactive employees cannot apply for leave.
        self.fields["employee"].queryset = Employee.objects.exclude(
            status=Employee.Status.INACTIVE
        )
        self._style_fields()


class CSVImportForm(forms.Form):
    """Validates an uploaded CSV before it's handed off to the import view."""

    csv_file = forms.FileField(
        label="CSV File",
        help_text="Columns required: name, email, department, salary. "
        "Optional: status, date_joined (YYYY-MM-DD).",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["csv_file"].widget.attrs["class"] = "form-control"
        self.fields["csv_file"].widget.attrs["accept"] = ".csv"

    def clean_csv_file(self):
        csv_file = self.cleaned_data["csv_file"]
        if not csv_file.name.lower().endswith(".csv"):
            raise forms.ValidationError("Only .csv files are supported.")
        if csv_file.size > 5 * 1024 * 1024:
            raise forms.ValidationError("File is too large (5MB max).")
        return csv_file


class StyledAuthenticationForm(AuthenticationForm):
    """Django's built-in login form, restyled with Bootstrap classes and
    friendlier placeholders."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["username"].widget.attrs.update({
            "class": "form-control",
            "placeholder": "Enter your username",
            "autofocus": True,
        })
        self.fields["password"].widget.attrs.update({
            "class": "form-control",
            "placeholder": "Enter your password",
        })


class MyLeaveRequestForm(BootstrapFormMixin, forms.ModelForm):
    """Self-service leave: employee is fixed to the logged-in user."""

    class Meta:
        model = LeaveRequest
        fields = ["leave_type", "start_date", "end_date", "reason"]
        widgets = {
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
            "reason": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, employee=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.employee = employee
        self._style_fields()

    def save(self, commit=True):
        self.instance.employee = self.employee
        return super().save(commit=commit)


class AttendanceForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Attendance
        fields = ["employee", "date", "check_in", "check_out", "status", "notes"]
        widgets = {
            "date": forms.DateInput(attrs={"type": "date"}),
            "check_in": forms.TimeInput(attrs={"type": "time"}),
            "check_out": forms.TimeInput(attrs={"type": "time"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._style_fields()


class PayrollGenerateForm(BootstrapFormMixin, forms.Form):
    month = forms.DateField(
        widget=forms.DateInput(attrs={"type": "month"}),
        help_text="Pick the payroll month.",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._style_fields()


class JobPostingForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = JobPosting
        fields = ["title", "department", "openings", "description", "status"]
        widgets = {"description": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._style_fields()


class CandidateForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Candidate
        fields = [
            "job", "name", "email", "phone", "rating",
            "expected_salary", "notes",
        ]
        widgets = {"notes": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["job"].queryset = JobPosting.objects.filter(
            status=JobPosting.Status.OPEN
        )
        self._style_fields()

    def clean_email(self):
        return self.cleaned_data["email"].strip().lower()
