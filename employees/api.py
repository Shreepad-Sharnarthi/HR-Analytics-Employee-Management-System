from django.db.models import Avg, Count, Sum
from rest_framework import filters, permissions, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from .models import Employee
from .serializers import EmployeeSerializer


class EmployeeViewSet(viewsets.ModelViewSet):
    """
    Full CRUD REST API for Employee records.

    Reuses the same Django model permissions (add/change/delete Employee)
    that gate the server-rendered views, so API access follows the same
    role-based rules as the web UI.

    Query params:
      ?search=<term>     matches name, email, or department
      ?ordering=<field>  e.g. -salary, name, department

    Extra endpoint:
      GET /api/employees/stats/  -> dashboard-style aggregate analytics
    """

    queryset = Employee.objects.all()
    serializer_class = EmployeeSerializer
    permission_classes = [permissions.IsAuthenticated, permissions.DjangoModelPermissions]

    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["name", "email", "department"]
    ordering_fields = ["name", "salary", "department", "date_joined"]
    ordering = ["name"]

    @action(detail=False, methods=["get"])
    def stats(self, request):
        aggregates = Employee.objects.aggregate(
            average_salary=Avg("salary"),
            total_salary=Sum("salary"),
        )
        department_breakdown = list(
            Employee.objects.values("department").annotate(count=Count("id")).order_by("-count")
        )
        status_breakdown = list(
            Employee.objects.values("status").annotate(count=Count("id"))
        )

        return Response({
            "total_employees": Employee.objects.count(),
            "total_departments": Employee.objects.values("department").distinct().count(),
            "average_salary": aggregates["average_salary"] or 0,
            "total_salary": aggregates["total_salary"] or 0,
            "department_breakdown": department_breakdown,
            "status_breakdown": status_breakdown,
        })
