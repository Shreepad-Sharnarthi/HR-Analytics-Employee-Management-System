from django.contrib import admin, messages

from .models import Employee, LeaveRequest


@admin.register(Employee)
class EmployeeAdmin(admin.ModelAdmin):
    list_display = ("name", "email", "department", "salary", "status", "date_joined")
    list_filter = ("department", "status")
    search_fields = ("name", "email", "department")
    ordering = ("name",)
    list_per_page = 25
    readonly_fields = ("created_at", "updated_at")
    fieldsets = (
        (None, {"fields": ("name", "email", "department", "salary", "status", "date_joined")}),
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
