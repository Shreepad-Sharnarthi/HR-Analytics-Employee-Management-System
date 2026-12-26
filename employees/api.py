from rest_framework import filters, permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from . import services
from .analytics import get_dashboard_analytics
from .models import (
    Attendance,
    Candidate,
    Employee,
    JobPosting,
    LeaveRequest,
    Notification,
    PayrollRun,
    Payslip,
)
from .serializers import (
    AttendanceSerializer,
    CandidateSerializer,
    EmployeeSerializer,
    JobPostingSerializer,
    LeaveRequestSerializer,
    NotificationSerializer,
    PayrollRunSerializer,
    PayslipSerializer,
)


class ModelPermissionsWithView(permissions.DjangoModelPermissions):
    """DjangoModelPermissions leaves GET unrestricted for any authenticated
    user; require the model's view permission for reads too, matching the
    web UI (dashboard data includes salaries)."""

    perms_map = {
        "GET": ["%(app_label)s.view_%(model_name)s"],
        "OPTIONS": [],
        "HEAD": ["%(app_label)s.view_%(model_name)s"],
        "POST": ["%(app_label)s.add_%(model_name)s"],
        "PUT": ["%(app_label)s.change_%(model_name)s"],
        "PATCH": ["%(app_label)s.change_%(model_name)s"],
        "DELETE": ["%(app_label)s.delete_%(model_name)s"],
    }


class EmployeeViewSet(viewsets.ModelViewSet):
    """
    Full CRUD REST API for Employee records.

    Reuses the same Django model permissions (view/add/change/delete
    Employee) that gate the server-rendered views, so API access follows
    the same role-based rules as the web UI.

    Query params:
      ?search=<term>     matches name, email, or department
      ?ordering=<field>  e.g. -salary, name, department
      ?status=<status>   active | on_leave | inactive
      ?department=<name> exact department (case-insensitive)

    Extra endpoint:
      GET /api/employees/stats/  -> dashboard aggregate analytics
    """

    serializer_class = EmployeeSerializer
    permission_classes = [permissions.IsAuthenticated, ModelPermissionsWithView]

    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["name", "email", "department"]
    ordering_fields = ["name", "salary", "department", "date_joined"]
    ordering = ["name"]

    def get_queryset(self):
        queryset = services.visible_employees(self.request.user)
        status_param = self.request.query_params.get("status")
        if status_param in Employee.Status.values:
            queryset = queryset.filter(status=status_param)
        department = self.request.query_params.get("department")
        if department:
            queryset = queryset.filter(department__iexact=department.strip())
        return queryset

    @action(detail=False, methods=["get"])
    def stats(self, request):
        analytics = get_dashboard_analytics()
        # on_leave_today holds model instances; expose names for JSON.
        analytics["on_leave_today"] = [
            {
                "employee": leave.employee.name,
                "department": leave.employee.department,
                "leave_type": leave.leave_type,
                "start_date": leave.start_date,
                "end_date": leave.end_date,
            }
            for leave in analytics["on_leave_today"]
        ]
        return Response(analytics)


class LeaveRequestViewSet(viewsets.ModelViewSet):
    """
    Leave requests: CRUD plus approve/reject workflow actions.

    Query params:
      ?status=<status>   pending | approved | rejected
      ?employee=<id>     only this employee's requests
      ?search=<term>     matches employee name, department, or leave type

    Extra endpoints (require employees.change_leaverequest):
      POST /api/leave-requests/{id}/approve/
      POST /api/leave-requests/{id}/reject/
    """

    serializer_class = LeaveRequestSerializer
    permission_classes = [permissions.IsAuthenticated, ModelPermissionsWithView]

    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["employee__name", "employee__department", "leave_type"]
    ordering_fields = ["start_date", "end_date", "created_at"]
    ordering = ["-created_at"]

    def get_queryset(self):
        queryset = services.scope_by_employee(
            self.request.user,
            LeaveRequest.objects.select_related("employee", "reviewed_by"),
        )
        status_param = self.request.query_params.get("status")
        if status_param in LeaveRequest.Status.values:
            queryset = queryset.filter(status=status_param)
        employee_id = self.request.query_params.get("employee")
        if employee_id and employee_id.isdigit():
            queryset = queryset.filter(employee_id=int(employee_id))
        return queryset

    def _review(self, request, approve):
        # DjangoModelPermissions maps POST to the *add* permission, but
        # reviewing is a change — check it explicitly.
        if not request.user.has_perm("employees.change_leaverequest"):
            return Response(
                {"detail": "You do not have permission to review leave requests."},
                status=status.HTTP_403_FORBIDDEN,
            )
        leave = self.get_object()
        try:
            leave.approve(request.user) if approve else leave.reject(request.user)
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(self.get_serializer(leave).data)

    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        return self._review(request, approve=True)

    @action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        return self._review(request, approve=False)


class AttendanceViewSet(viewsets.ModelViewSet):
    """
    Attendance records (scoped: HR all, manager reports, employee own).
    POST /api/attendance/check-in/ and /check-out/ act on the caller's
    linked employee record.
    """

    serializer_class = AttendanceSerializer
    permission_classes = [permissions.IsAuthenticated, ModelPermissionsWithView]
    filter_backends = [filters.OrderingFilter]
    ordering_fields = ["date"]
    ordering = ["-date"]

    def get_queryset(self):
        qs = services.scope_by_employee(
            self.request.user,
            Attendance.objects.select_related("employee"),
        )
        day = self.request.query_params.get("date")
        status_param = self.request.query_params.get("status")
        employee_id = self.request.query_params.get("employee")
        if day:
            qs = qs.filter(date=day)
        if status_param in Attendance.Status.values:
            qs = qs.filter(status=status_param)
        if employee_id and employee_id.isdigit():
            qs = qs.filter(employee_id=int(employee_id))
        return qs

    def _self_action(self, action):
        employee = services.linked_employee(self.request.user)
        if employee is None:
            return Response(
                {"detail": "Your account is not linked to an employee record."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            record, result = (
                services.check_in(employee) if action == "in"
                else services.check_out(employee)
            )
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        data = self.get_serializer(record).data
        data["result"] = result
        return Response(data)

    @action(detail=False, methods=["post"], url_path="check-in")
    def check_in(self, request):
        return self._self_action("in")

    @action(detail=False, methods=["post"], url_path="check-out")
    def check_out(self, request):
        return self._self_action("out")

    @action(detail=False, methods=["get"])
    def summary(self, request):
        from django.utils import timezone

        today = timezone.localdate()
        year = int(request.query_params.get("year", today.year))
        month = int(request.query_params.get("month", today.month))
        scoped = services.scope_by_employee(request.user, Attendance.objects.all())
        return Response({
            "year": year, "month": month,
            "today": services.attendance_today_counts(scoped),
            "employees": services.attendance_summary(year, month, scoped),
        })


class PayrollRunViewSet(viewsets.ModelViewSet):
    """
    Payroll runs. POST /api/payroll-runs/generate/ {year, month} creates a
    draft; /{id}/approve/ and /{id}/pay/ drive the workflow.
    """

    serializer_class = PayrollRunSerializer
    permission_classes = [permissions.IsAuthenticated, ModelPermissionsWithView]
    queryset = PayrollRun.objects.prefetch_related("payslips").all()
    ordering = ["-month"]

    @action(detail=False, methods=["post"])
    def generate(self, request):
        if not request.user.has_perm("employees.add_payrollrun"):
            return Response({"detail": "No permission to generate payroll."},
                            status=status.HTTP_403_FORBIDDEN)
        try:
            year = int(request.data.get("year"))
            month = int(request.data.get("month"))
            run = services.generate_payroll(year, month, request.user)
        except (TypeError, ValueError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(self.get_serializer(run).data, status=status.HTTP_201_CREATED)

    def _workflow(self, request, action):
        if not request.user.has_perm("employees.change_payrollrun"):
            return Response({"detail": "No permission to change payroll."},
                            status=status.HTTP_403_FORBIDDEN)
        run = self.get_object()
        try:
            run.approve() if action == "approve" else run.mark_paid()
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(self.get_serializer(run).data)

    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        return self._workflow(request, "approve")

    @action(detail=True, methods=["post"])
    def pay(self, request, pk=None):
        return self._workflow(request, "pay")


class PayslipViewSet(viewsets.ReadOnlyModelViewSet):
    """Payslips: HR all, employee-role only their own."""

    serializer_class = PayslipSerializer
    permission_classes = [permissions.IsAuthenticated, ModelPermissionsWithView]

    def get_queryset(self):
        qs = Payslip.objects.select_related("employee", "run")
        if services.is_employee_role(self.request.user) and not services.is_hr_admin(self.request.user):
            me = services.linked_employee(self.request.user)
            qs = qs.filter(employee=me) if me else qs.none()
        run_id = self.request.query_params.get("run")
        if run_id and run_id.isdigit():
            qs = qs.filter(run_id=int(run_id))
        return qs


class JobPostingViewSet(viewsets.ModelViewSet):
    serializer_class = JobPostingSerializer
    permission_classes = [permissions.IsAuthenticated, ModelPermissionsWithView]
    queryset = JobPosting.objects.prefetch_related("candidates").all()
    filter_backends = [filters.SearchFilter]
    search_fields = ["title", "department"]


class CandidateViewSet(viewsets.ModelViewSet):
    """
    Candidates. POST /api/candidates/{id}/move/ {stage} validates the
    pipeline transition; moving to hired creates/links the Employee.
    """

    serializer_class = CandidateSerializer
    permission_classes = [permissions.IsAuthenticated, ModelPermissionsWithView]
    filter_backends = [filters.SearchFilter]
    search_fields = ["name", "email", "job__title"]

    def get_queryset(self):
        qs = Candidate.objects.select_related("job")
        stage = self.request.query_params.get("stage")
        job_id = self.request.query_params.get("job")
        if stage in Candidate.Stage.values:
            qs = qs.filter(stage=stage)
        if job_id and job_id.isdigit():
            qs = qs.filter(job_id=int(job_id))
        return qs

    @action(detail=True, methods=["post"])
    def move(self, request, pk=None):
        if not request.user.has_perm("employees.change_candidate"):
            return Response({"detail": "No permission to move candidates."},
                            status=status.HTTP_403_FORBIDDEN)
        candidate = self.get_object()
        new_stage = request.data.get("stage", "")
        try:
            if new_stage == Candidate.Stage.HIRED:
                services.hire_candidate(candidate)
            else:
                candidate.move_to(new_stage)
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(self.get_serializer(candidate).data)

    @action(detail=False, methods=["get"])
    def funnel(self, request):
        funnel = services.recruitment_funnel()
        funnel["open_jobs"] = JobPosting.objects.filter(
            status=JobPosting.Status.OPEN
        ).count()
        return Response(funnel)


class NotificationViewSet(viewsets.ReadOnlyModelViewSet):
    """Own notifications only. POST /api/notifications/mark-read/ clears unread."""

    serializer_class = NotificationSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return Notification.objects.filter(recipient=self.request.user)

    @action(detail=False, methods=["post"], url_path="mark-read")
    def mark_read(self, request):
        updated = self.get_queryset().filter(is_read=False).update(is_read=True)
        return Response({"marked_read": updated})
