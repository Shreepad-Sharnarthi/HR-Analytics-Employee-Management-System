from rest_framework import filters, permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from .analytics import get_dashboard_analytics
from .models import Employee, LeaveRequest
from .serializers import EmployeeSerializer, LeaveRequestSerializer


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
        queryset = Employee.objects.all()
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
        queryset = LeaveRequest.objects.select_related("employee", "reviewed_by")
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
