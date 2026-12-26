from datetime import datetime
from decimal import Decimal, InvalidOperation

import pandas as pd
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin, PermissionRequiredMixin
from django.contrib.auth.views import LoginView, LogoutView, redirect_to_login
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.views.generic import CreateView, DeleteView, ListView, UpdateView, View

from .analytics import get_dashboard_analytics
from .forms import CSVImportForm, EmployeeForm, LeaveRequestForm, StyledAuthenticationForm
from .models import Employee, LeaveRequest, normalize_department_name


class LoginAndPermissionRequiredMixin(LoginRequiredMixin, PermissionRequiredMixin):
    """Anonymous users are redirected to login; authenticated users without
    the permission get 403. (Plain PermissionRequiredMixin with
    raise_exception=True gives anonymous users a bare 403 instead.)"""


    def handle_no_permission(self):
        if not self.request.user.is_authenticated:
            return redirect_to_login(
                self.request.get_full_path(), self.get_login_url()
            )
        raise PermissionDenied(self.get_permission_denied_message())


class PaginationQueryMixin:
    """Exposes current GET params (minus page) URL-encoded, so pagination
    links preserve search/sort/filter values containing &, spaces, etc."""

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        params = self.request.GET.copy()
        params.pop("page", None)
        context["pagination_query"] = params.urlencode()
        return context


# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------

class EmployeeLoginView(LoginView):
    """Django's battle-tested login view, just restyled — handles CSRF and
    session fixation protection for free instead of us hand-rolling it."""

    template_name = "login.html"
    authentication_form = StyledAuthenticationForm
    redirect_authenticated_user = True


class EmployeeLogoutView(LogoutView):
    next_page = reverse_lazy("login")

    def post(self, request, *args, **kwargs):
        response = super().post(request, *args, **kwargs)
        messages.success(request, "Logged out successfully!")
        return response


# ---------------------------------------------------------------------------
# Dashboard / employee list
# ---------------------------------------------------------------------------

class EmployeeListView(LoginRequiredMixin, PaginationQueryMixin, ListView):
    """Dashboard: searchable, sortable, paginated employee list plus the
    aggregate figures the analytics cards and charts render from."""

    model = Employee
    template_name = "home.html"
    context_object_name = "employees"
    paginate_by = 5
    login_url = "login"

    ALLOWED_SORT_FIELDS = {
        "name", "-name", "salary", "-salary",
        "department", "-department", "date_joined", "-date_joined",
    }

    def get_queryset(self):
        queryset = Employee.objects.all()
        search = (self.request.GET.get("search") or "").strip()
        sort = self.request.GET.get("sort")
        status_filter = self.request.GET.get("status")

        if search:
            queryset = queryset.filter(
                Q(name__icontains=search)
                | Q(email__icontains=search)
                | Q(department__icontains=search)
            )
        if status_filter in Employee.Status.values:
            queryset = queryset.filter(status=status_filter)
        if sort in self.ALLOWED_SORT_FIELDS:
            queryset = queryset.order_by(sort)

        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(get_dashboard_analytics())
        context["status_choices"] = Employee.Status.choices
        return context


# ---------------------------------------------------------------------------
# Employee CRUD
# ---------------------------------------------------------------------------
# LoginRequiredMixin must come before PermissionRequiredMixin: anonymous
# users get redirected to login, authenticated users without the permission
# get 403. (Previously anonymous users got a bare 403.)

class EmployeeCreateView(LoginAndPermissionRequiredMixin, CreateView):
    model = Employee
    form_class = EmployeeForm
    template_name = "employee_form.html"
    success_url = reverse_lazy("home")
    permission_required = "employees.add_employee"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["page_title"] = "Add Employee"
        return context

    def form_valid(self, form):
        messages.success(self.request, "Employee added successfully!")
        return super().form_valid(form)


class EmployeeUpdateView(LoginAndPermissionRequiredMixin, UpdateView):
    model = Employee
    form_class = EmployeeForm
    template_name = "employee_form.html"
    success_url = reverse_lazy("home")
    pk_url_kwarg = "id"
    permission_required = "employees.change_employee"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["page_title"] = "Edit Employee"
        return context

    def form_valid(self, form):
        messages.success(self.request, "Employee updated successfully!")
        return super().form_valid(form)


class EmployeeDeleteView(LoginAndPermissionRequiredMixin, DeleteView):
    """Deleting is a two-step, POST-only action: GET renders a confirmation
    page, and only a POST actually removes the record. This replaces the old
    pattern of deleting straight from a GET link, which is both a bad UX
    surprise (crawlers/prefetchers following the link trigger deletes) and a
    well-known anti-pattern for state-changing requests."""

    model = Employee
    template_name = "employee_confirm_delete.html"
    success_url = reverse_lazy("home")
    pk_url_kwarg = "id"
    permission_required = "employees.delete_employee"

    def form_valid(self, form):
        messages.success(self.request, "Employee deleted successfully!")
        return super().form_valid(form)


# ---------------------------------------------------------------------------
# Leave management
# ---------------------------------------------------------------------------

class LeaveRequestListView(LoginRequiredMixin, PaginationQueryMixin, ListView):
    model = LeaveRequest
    template_name = "leave_list.html"
    context_object_name = "leave_requests"
    paginate_by = 10
    login_url = "login"

    def get_queryset(self):
        queryset = LeaveRequest.objects.select_related("employee", "reviewed_by")
        status_filter = self.request.GET.get("status")
        search = (self.request.GET.get("search") or "").strip()
        if status_filter in LeaveRequest.Status.values:
            queryset = queryset.filter(status=status_filter)
        if search:
            queryset = queryset.filter(
                Q(employee__name__icontains=search)
                | Q(employee__department__icontains=search)
            )
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        today = timezone.localdate()
        context.update({
            "status_choices": LeaveRequest.Status.choices,
            "pending_count": LeaveRequest.objects.filter(
                status=LeaveRequest.Status.PENDING
            ).count(),
            "on_leave_today_count": LeaveRequest.objects.filter(
                status=LeaveRequest.Status.APPROVED,
                start_date__lte=today,
                end_date__gte=today,
            ).count(),
        })
        return context


class LeaveRequestCreateView(LoginAndPermissionRequiredMixin, CreateView):
    model = LeaveRequest
    form_class = LeaveRequestForm
    template_name = "leave_form.html"
    success_url = reverse_lazy("leave_list")
    permission_required = "employees.add_leaverequest"

    def form_valid(self, form):
        messages.success(self.request, "Leave request submitted for approval.")
        return super().form_valid(form)


class LeaveReviewView(LoginAndPermissionRequiredMixin, View):
    """Approve/reject a pending leave request. POST-only."""

    permission_required = "employees.change_leaverequest"
    approve = True

    def post(self, request, pk):
        leave = get_object_or_404(
            LeaveRequest.objects.select_related("employee"), pk=pk
        )
        try:
            if self.approve:
                leave.approve(request.user)
                messages.success(
                    request, f"Approved leave for {leave.employee.name}."
                )
            else:
                leave.reject(request.user)
                messages.success(
                    request, f"Rejected leave for {leave.employee.name}."
                )
        except ValueError as exc:
            messages.error(request, str(exc))
        return redirect("leave_list")


# ---------------------------------------------------------------------------
# CSV import / export
# ---------------------------------------------------------------------------

EXPORT_COLUMNS = ["id", "name", "email", "department", "salary", "status", "date_joined"]
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _csv_safe(value):
    """Neutralize spreadsheet formula injection (=cmd, +cmd, @cmd cells)."""
    if isinstance(value, str) and value.startswith(_FORMULA_PREFIXES):
        return "'" + value
    return value


class EmployeeExportView(LoginAndPermissionRequiredMixin, View):
    """Streams all employee records as a downloadable CSV via Pandas.

    Requires the view_employee permission: the export contains every
    employee's email and salary, so any logged-in account must not be
    able to download it.
    """

    permission_required = "employees.view_employee"

    def get(self, request, *args, **kwargs):
        rows = Employee.objects.order_by("name").values(*EXPORT_COLUMNS)
        # Explicit columns so an empty database still exports a header row.
        df = pd.DataFrame(list(rows), columns=EXPORT_COLUMNS)
        for column in ("name", "email", "department", "status"):
            df[column] = df[column].map(_csv_safe)

        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = 'attachment; filename="employees_export.csv"'
        df.to_csv(response, index=False)
        return response


class EmployeeImportView(LoginAndPermissionRequiredMixin, View):
    """Bulk-imports employees from an uploaded CSV using Pandas, skipping
    and reporting on any malformed/duplicate rows rather than failing the
    whole batch. Optional status/date_joined columns are honoured, so an
    export can be re-imported without losing them."""

    template_name = "import_employees.html"
    permission_required = "employees.add_employee"
    required_columns = {"name", "email", "department", "salary"}

    def get(self, request, *args, **kwargs):
        return render(request, self.template_name, {"form": CSVImportForm()})

    def post(self, request, *args, **kwargs):
        form = CSVImportForm(request.POST, request.FILES)
        if not form.is_valid():
            return render(request, self.template_name, {"form": form})

        try:
            # utf-8-sig strips the BOM Excel adds; keep_default_na=False keeps
            # blank cells as "" instead of NaN (which str() turned into the
            # literal name "nan"). dtype=str: parse/validate values ourselves.
            df = pd.read_csv(
                form.cleaned_data["csv_file"],
                encoding="utf-8-sig",
                dtype=str,
                keep_default_na=False,
            )
        except Exception:
            messages.error(request, "Could not read the CSV file. Please check its format.")
            return render(request, self.template_name, {"form": form})

        df.columns = [str(c).strip().lower() for c in df.columns]
        if df.columns.duplicated().any():
            messages.error(request, "CSV has duplicate column names.")
            return render(request, self.template_name, {"form": form})

        missing = self.required_columns - set(df.columns)
        if missing:
            messages.error(
                request,
                f"CSV is missing required column(s): {', '.join(sorted(missing))}",
            )
            return render(request, self.template_name, {"form": form})

        if df.empty:
            messages.error(request, "CSV contains no data rows.")
            return render(request, self.template_name, {"form": form})

        created, skipped, duplicates = self._bulk_create(df)
        messages.success(
            request,
            f"Import complete: {created} employee(s) added, "
            f"{skipped} row(s) skipped due to invalid data, "
            f"{duplicates} duplicate email(s) skipped.",
        )
        return redirect("home")

    @staticmethod
    def _parse_salary(raw):
        text = str(raw).strip().replace(",", "")
        try:
            value = Decimal(text)
        except InvalidOperation:
            raise ValueError("salary is not a number")
        if value != value.to_integral_value():
            raise ValueError("salary must be a whole number")
        return int(value)

    @staticmethod
    def _parse_status(raw):
        text = str(raw or "").strip().lower().replace(" ", "_")
        if not text:
            return Employee.Status.ACTIVE
        if text in Employee.Status.values:
            return text
        raise ValueError("unknown status")

    @staticmethod
    def _parse_date_joined(raw):
        text = str(raw or "").strip()
        if not text:
            return timezone.localdate()
        return datetime.strptime(text, "%Y-%m-%d").date()

    def _bulk_create(self, df):
        existing_emails = set(
            Employee.objects.values_list("email", flat=True)
        )
        seen_emails = set()
        new_employees = []
        skipped = duplicates = 0

        for _, row in df.iterrows():
            try:
                email = str(row["email"]).strip().lower()
                if email in existing_emails or email in seen_emails:
                    duplicates += 1
                    continue
                validate_email(email)
                employee = Employee(
                    name=str(row["name"]).strip(),
                    email=email,
                    department=normalize_department_name(str(row["department"])),
                    salary=self._parse_salary(row["salary"]),
                    status=self._parse_status(row.get("status", "")),
                    date_joined=self._parse_date_joined(row.get("date_joined", "")),
                )
                if not employee.name or not employee.department:
                    raise ValueError("name/department is blank")
                # Full model validation (salary range, future date, lengths,
                # email format) — bulk_create() itself skips all of it.
                employee.full_clean(exclude=["id"])
            except (ValueError, ValidationError, KeyError, TypeError):
                skipped += 1
                continue
            seen_emails.add(email)
            new_employees.append(employee)

        with transaction.atomic():
            Employee.objects.bulk_create(new_employees)
        return len(new_employees), skipped, duplicates
