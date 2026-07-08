from django import forms
from django.contrib.auth.forms import AuthenticationForm

from .models import Employee


class BootstrapFormMixin:
    """Applies Bootstrap 5 form-control/form-select classes to every field
    automatically, so individual forms don't need to repeat widget styling."""

    def _style_fields(self):
        for field_name, field in self.fields.items():
            widget = field.widget
            existing = widget.attrs.get("class", "")
            if isinstance(widget, (forms.Select, forms.SelectMultiple)):
                css_class = "form-select"
            elif isinstance(widget, forms.CheckboxInput):
                css_class = "form-check-input"
            else:
                css_class = "form-control"
            widget.attrs["class"] = f"{existing} {css_class}".strip()


class EmployeeForm(BootstrapFormMixin, forms.ModelForm):
    """Used for both creating and editing an Employee record."""

    class Meta:
        model = Employee
        fields = ["name", "email", "department", "salary", "status", "date_joined"]
        widgets = {
            "date_joined": forms.DateInput(attrs={"type": "date"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._style_fields()

    def clean_salary(self):
        salary = self.cleaned_data["salary"]
        if salary <= 0:
            raise forms.ValidationError("Salary must be a positive number.")
        return salary


class CSVImportForm(forms.Form):
    """Validates an uploaded CSV before it's handed off to the import view."""

    csv_file = forms.FileField(
        label="CSV File",
        help_text="Columns required: name, email, department, salary",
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
