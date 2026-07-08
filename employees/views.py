import pandas as pd
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin, PermissionRequiredMixin
from django.contrib.auth.views import LoginView, LogoutView
from django.db.models import Avg, Count, Q, Sum
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.views.generic import CreateView, DeleteView, ListView, UpdateView, View

from .forms import CSVImportForm, EmployeeForm, StyledAuthenticationForm
from .models import Employee, normalize_department_name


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

    def dispatch(self, request, *args, **kwargs):
        response = super().dispatch(request, *args, **kwargs)
        messages.success(request, "Logged out successfully!")
        return response


# ---------------------------------------------------------------------------
# Dashboard / list
# ---------------------------------------------------------------------------

class EmployeeListView(LoginRequiredMixin, ListView):
    """Dashboard: searchable, sortable, paginated employee list plus the
    aggregate figures the analytics cards and charts render from."""

    model = Employee
    template_name = "home.html"
    context_object_name = "employees"
    paginate_by = 5
    login_url = "login"

    ALLOWED_SORT_FIELDS = {"name", "-name", "salary", "-salary", "department", "-department"}

    def get_queryset(self):
        queryset = Employee.objects.all()
        search = self.request.GET.get("search")
        sort = self.request.GET.get("sort")

        if search:
            queryset = queryset.filter(
                Q(name__icontains=search)
                | Q(email__icontains=search)
                | Q(department__icontains=search)
            )

        if sort in self.ALLOWED_SORT_FIELDS:
            queryset = queryset.order_by(sort)

        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        aggregates = Employee.objects.aggregate(
            average_salary=Avg("salary"),
            total_salary=Sum("salary"),
        )

        department_breakdown = list(
            Employee.objects.values("department").annotate(total=Count("id")).order_by("-total")
        )
        status_breakdown = list(
            Employee.objects.values("status").annotate(total=Count("id"))
        )
        status_display = dict(Employee.Status.choices)

        context.update({
            "total_employees": Employee.objects.count(),
            "total_departments": Employee.objects.values("department").distinct().count(),
            "average_salary": aggregates["average_salary"] or 0,
            "total_salary": aggregates["total_salary"] or 0,
            "department_labels": [d["department"] for d in department_breakdown],
            "department_counts": [d["total"] for d in department_breakdown],
            "status_labels": [status_display.get(s["status"], s["status"]) for s in status_breakdown],
            "status_counts": [s["total"] for s in status_breakdown],
        })
        return context


# ---------------------------------------------------------------------------
# CRUD
# ---------------------------------------------------------------------------

class EmployeeCreateView(PermissionRequiredMixin, CreateView):
    model = Employee
    form_class = EmployeeForm
    template_name = "employee_form.html"
    success_url = reverse_lazy("home")
    permission_required = "employees.add_employee"
    raise_exception = True

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["page_title"] = "Add Employee"
        return context

    def form_valid(self, form):
        messages.success(self.request, "Employee added successfully!")
        return super().form_valid(form)


class EmployeeUpdateView(PermissionRequiredMixin, UpdateView):
    model = Employee
    form_class = EmployeeForm
    template_name = "employee_form.html"
    success_url = reverse_lazy("home")
    pk_url_kwarg = "id"
    permission_required = "employees.change_employee"
    raise_exception = True

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["page_title"] = "Edit Employee"
        return context

    def form_valid(self, form):
        messages.success(self.request, "Employee updated successfully!")
        return super().form_valid(form)


class EmployeeDeleteView(PermissionRequiredMixin, DeleteView):
    """Deleting is now a two-step, POST-only action: GET renders a
    confirmation page, and only a POST actually removes the record. This
    replaces the old pattern of deleting straight from a GET link, which is
    both a bad UX surprise (crawlers/prefetchers following the link trigger
    deletes) and a well-known anti-pattern for state-changing requests."""

    model = Employee
    template_name = "employee_confirm_delete.html"
    success_url = reverse_lazy("home")
    pk_url_kwarg = "id"
    permission_required = "employees.delete_employee"
    raise_exception = True

    def form_valid(self, form):
        messages.success(self.request, "Employee deleted successfully!")
        return super().form_valid(form)


# ---------------------------------------------------------------------------
# CSV import / export
# ---------------------------------------------------------------------------

class EmployeeExportView(LoginRequiredMixin, View):
    """Streams all employee records as a downloadable CSV via Pandas."""

    login_url = "login"

    def get(self, request, *args, **kwargs):
        rows = Employee.objects.all().values(
            "id", "name", "email", "department", "salary", "status", "date_joined"
        )
        df = pd.DataFrame(list(rows))

        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = 'attachment; filename="employees_export.csv"'
        df.to_csv(response, index=False)
        return response


class EmployeeImportView(PermissionRequiredMixin, View):
    """Bulk-imports employees from an uploaded CSV using Pandas, skipping
    and reporting on any malformed rows rather than failing the whole batch."""

    template_name = "import_employees.html"
    permission_required = "employees.add_employee"
    raise_exception = True
    required_columns = {"name", "email", "department", "salary"}

    def get(self, request, *args, **kwargs):
        return render(request, self.template_name, {"form": CSVImportForm()})

    def post(self, request, *args, **kwargs):
        form = CSVImportForm(request.POST, request.FILES)

        if not form.is_valid():
            return render(request, self.template_name, {"form": form})

        csv_file = form.cleaned_data["csv_file"]

        try:
            df = pd.read_csv(csv_file)
        except Exception:
            messages.error(request, "Could not read the CSV file. Please check its format.")
            return render(request, self.template_name, {"form": form})

        df.columns = [c.strip().lower() for c in df.columns]
        missing = self.required_columns - set(df.columns)

        if missing:
            messages.error(
                request,
                f"CSV is missing required column(s): {', '.join(sorted(missing))}"
            )
            return render(request, self.template_name, {"form": form})

        created_count, skipped_count = self._bulk_create(df)

        messages.success(
            request,
            f"Import complete: {created_count} employee(s) added, "
            f"{skipped_count} row(s) skipped due to invalid data."
        )
        return redirect("home")

    def _bulk_create(self, df):
        created_count = 0
        skipped_count = 0
        new_employees = []

        for _, row in df.iterrows():
            try:
                name = str(row["name"]).strip()
                email = str(row["email"]).strip().lower()
                department = str(row["department"]).strip()
                department = normalize_department_name(department) if department else department
                salary = int(row["salary"])

                if not name or not email or not department or salary <= 0:
                    skipped_count += 1
                    continue

                new_employees.append(
                    Employee(name=name, email=email, department=department, salary=salary)
                )
                created_count += 1

            except (ValueError, KeyError, TypeError):
                skipped_count += 1
                continue

        # bulk_create() bypasses each instance's save(), which is exactly why
        # department/email normalization is done inline above before this call.
        Employee.objects.bulk_create(new_employees)
        return created_count, skipped_count
