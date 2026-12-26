from django.urls import include, path
from rest_framework.routers import DefaultRouter

from . import views
from .api import EmployeeViewSet, LeaveRequestViewSet

router = DefaultRouter()
router.register(r"employees", EmployeeViewSet, basename="employee-api")
router.register(r"leave-requests", LeaveRequestViewSet, basename="leave-api")

urlpatterns = [
    path("", views.EmployeeListView.as_view(), name="home"),

    path("login/", views.EmployeeLoginView.as_view(), name="login"),
    path("logout/", views.EmployeeLogoutView.as_view(), name="logout"),

    path("add/", views.EmployeeCreateView.as_view(), name="add_employee"),
    path("edit/<int:id>/", views.EmployeeUpdateView.as_view(), name="edit_employee"),
    path("delete/<int:id>/", views.EmployeeDeleteView.as_view(), name="delete_employee"),

    path("leave/", views.LeaveRequestListView.as_view(), name="leave_list"),
    path("leave/apply/", views.LeaveRequestCreateView.as_view(), name="leave_apply"),
    path(
        "leave/<int:pk>/approve/",
        views.LeaveReviewView.as_view(approve=True),
        name="leave_approve",
    ),
    path(
        "leave/<int:pk>/reject/",
        views.LeaveReviewView.as_view(approve=False),
        name="leave_reject",
    ),

    path("export/", views.EmployeeExportView.as_view(), name="export_employees"),
    path("import/", views.EmployeeImportView.as_view(), name="import_employees"),

    path("api/", include(router.urls)),
    path("api-auth/", include("rest_framework.urls")),
]
