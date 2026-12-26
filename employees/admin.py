from django.contrib import admin, messages

from .models import (
    Attendance,
    AuditLog,
    Candidate,
    Employee,
    JobPosting,
    LeaveRequest,
    Notification,
    PayrollRun,
    Payslip,
)


@admin.register(Employee)
class EmployeeAdmin(admin.ModelAdmin):
    list_display = ("name", "email", "department", "salary", "status", "manager", "date_joined")
    list_filter = ("department", "status")
    search_fields = ("name", "email", "department")
    ordering = ("name",)
    list_per_page = 25
    readonly_fields = ("created_at", "updated_at")
    fieldsets = (
        (None, {"fields": ("name", "email", "department", "salary", "status", "date_joined", "manager", "user")}),
        ("Metadata", {"fields": ("created_at", "updated_at"), "classes": ("collapse",)}),
    )


@admin.register(LeaveRequest)
class LeaveRequestAdmin(admin.ModelAdmin):
    list_display = (
        "employee", "leave_type", "start_date", "end_date", "days",
        "status", "reviewed_by",
    )
    list_filter = ("status", "leave_type")
    search_fields = ("employee__name", "employee__department", "reason")
    ordering = ("-created_at",)
    list_per_page = 25
    readonly_fields = ("reviewed_by", "reviewed_at", "created_at", "updated_at")
    actions = ["approve_selected", "reject_selected"]

    def _review_selected(self, request, queryset, approve):
        reviewed = skipped = 0
        for leave in queryset.select_related("employee"):
            try:
                leave.approve(request.user) if approve else leave.reject(request.user)
                reviewed += 1
            except ValueError:
                skipped += 1
        verb = "Approved" if approve else "Rejected"
        self.message_user(
            request,
            f"{verb} {reviewed} request(s); skipped {skipped} non-pending.",
            messages.SUCCESS if reviewed else messages.WARNING,
        )

    @admin.action(description="Approve selected pending requests")
    def approve_selected(self, request, queryset):
        self._review_selected(request, queryset, approve=True)

    @admin.action(description="Reject selected pending requests")
    def reject_selected(self, request, queryset):
        self._review_selected(request, queryset, approve=False)


@admin.register(Attendance)
class AttendanceAdmin(admin.ModelAdmin):
    list_display = ("employee", "date", "check_in", "check_out", "status")
    list_filter = ("status", "date")
    search_fields = ("employee__name", "employee__department")
    ordering = ("-date",)


class PayslipInline(admin.TabularInline):
    model = Payslip
    extra = 0
    readonly_fields = [f.name for f in Payslip._meta.fields]


@admin.register(PayrollRun)
class PayrollRunAdmin(admin.ModelAdmin):
    list_display = ("month", "status", "total_net", "approved_at", "paid_at")
    list_filter = ("status",)
    inlines = [PayslipInline]


@admin.register(Payslip)
class PayslipAdmin(admin.ModelAdmin):
    list_display = ("employee", "run", "gross_pay", "net_pay")
    list_filter = ("run__status",)
    search_fields = ("employee__name",)


@admin.register(JobPosting)
class JobPostingAdmin(admin.ModelAdmin):
    list_display = ("title", "department", "openings", "status", "created_at")
    list_filter = ("status", "department")
    search_fields = ("title", "department")


@admin.register(Candidate)
class CandidateAdmin(admin.ModelAdmin):
    list_display = ("name", "job", "stage", "rating", "applied_date")
    list_filter = ("stage", "job")
    search_fields = ("name", "email")


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ("created_at", "actor", "action", "model_name", "object_repr")
    list_filter = ("action", "model_name")
    search_fields = ("object_repr", "summary")
    readonly_fields = [f.name for f in AuditLog._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ("recipient", "title", "is_read", "created_at")
    list_filter = ("is_read",)
