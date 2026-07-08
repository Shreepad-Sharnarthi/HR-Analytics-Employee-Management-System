from django.urls import include, path
from rest_framework.routers import DefaultRouter

from . import views
from .api import EmployeeViewSet

router = DefaultRouter()
router.register(r"employees", EmployeeViewSet, basename="employee-api")

urlpatterns = [
    path("", views.EmployeeListView.as_view(), name="home"),

    path("login/", views.EmployeeLoginView.as_view(), name="login"),
    path("logout/", views.EmployeeLogoutView.as_view(), name="logout"),

    path("add/", views.EmployeeCreateView.as_view(), name="add_employee"),
    path("edit/<int:id>/", views.EmployeeUpdateView.as_view(), name="edit_employee"),
    path("delete/<int:id>/", views.EmployeeDeleteView.as_view(), name="delete_employee"),

    path("export/", views.EmployeeExportView.as_view(), name="export_employees"),
    path("import/", views.EmployeeImportView.as_view(), name="import_employees"),

    path("api/", include(router.urls)),
    path("api-auth/", include("rest_framework.urls")),
]
