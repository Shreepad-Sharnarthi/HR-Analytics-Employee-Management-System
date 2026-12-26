from django.urls import include, path
from rest_framework.routers import DefaultRouter

from . import views
from .api import (
    AttendanceViewSet,
    CandidateViewSet,
    EmployeeViewSet,
    JobPostingViewSet,
    LeaveRequestViewSet,
    NotificationViewSet,
    PayrollRunViewSet,
    PayslipViewSet,
)

router = DefaultRouter()
router.register(r"employees", EmployeeViewSet, basename="employee-api")
router.register(r"leave-requests", LeaveRequestViewSet, basename="leave-api")
router.register(r"attendance", AttendanceViewSet, basename="attendance-api")
router.register(r"payroll-runs", PayrollRunViewSet, basename="payroll-api")
router.register(r"payslips", PayslipViewSet, basename="payslip-api")
router.register(r"jobs", JobPostingViewSet, basename="job-api")
router.register(r"candidates", CandidateViewSet, basename="candidate-api")
router.register(r"notifications", NotificationViewSet, basename="notification-api")

urlpatterns = [
    path("", views.EmployeeListView.as_view(), name="home"),

    path("login/", views.EmployeeLoginView.as_view(), name="login"),
    path("logout/", views.EmployeeLogoutView.as_view(), name="logout"),

    path("add/", views.EmployeeCreateView.as_view(), name="add_employee"),
    path("edit/<int:id>/", views.EmployeeUpdateView.as_view(), name="edit_employee"),
    path("delete/<int:id>/", views.EmployeeDeleteView.as_view(), name="delete_employee"),

    path("leave/", views.LeaveRequestListView.as_view(), name="leave_list"),
    path("leave/apply/", views.LeaveRequestCreateView.as_view(), name="leave_apply"),
    path("leave/<int:pk>/approve/", views.LeaveReviewView.as_view(approve=True), name="leave_approve"),
    path("leave/<int:pk>/reject/", views.LeaveReviewView.as_view(approve=False), name="leave_reject"),

    # Self-service
    path("my/profile/", views.MyProfileView.as_view(), name="my_profile"),
    path("my/leave/", views.MyLeaveView.as_view(), name="my_leave"),
    path("my/attendance/", views.MyAttendanceView.as_view(), name="my_attendance"),
    path("my/payslips/", views.MyPayslipsView.as_view(), name="my_payslips"),

    # Attendance
    path("attendance/", views.AttendanceListView.as_view(), name="attendance_list"),
    path("attendance/add/", views.AttendanceCreateView.as_view(), name="attendance_add"),
    path("attendance/check-in/", views.CheckInOutView.as_view(action="in"), name="check_in"),
    path("attendance/check-out/", views.CheckInOutView.as_view(action="out"), name="check_out"),

    # Payroll
    path("payroll/", views.PayrollListView.as_view(), name="payroll_list"),
    path("payroll/<int:pk>/approve/", views.PayrollActionView.as_view(action="approve"), name="payroll_approve"),
    path("payroll/<int:pk>/pay/", views.PayrollActionView.as_view(action="pay"), name="payroll_pay"),
    path("payslips/<int:pk>/", views.PayslipDetailView.as_view(), name="payslip_detail"),

    # Recruitment
    path("recruitment/", views.RecruitmentView.as_view(), name="recruitment"),
    path("recruitment/jobs/add/", views.JobCreateView.as_view(), name="job_add"),
    path("recruitment/candidates/add/", views.CandidateCreateView.as_view(), name="candidate_add"),
    path("recruitment/candidates/<int:pk>/move/", views.CandidateMoveView.as_view(), name="candidate_move"),

    # Audit + notifications
    path("audit/", views.AuditLogListView.as_view(), name="audit_list"),
    path("notifications/", views.NotificationListView.as_view(), name="notifications"),

    path("export/", views.EmployeeExportView.as_view(), name="export_employees"),
    path("import/", views.EmployeeImportView.as_view(), name="import_employees"),

    path("api/", include(router.urls)),
    path("api-auth/", include("rest_framework.urls")),
]
