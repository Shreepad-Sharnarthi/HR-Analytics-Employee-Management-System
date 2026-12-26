from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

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


class EmployeeSerializer(serializers.ModelSerializer):
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    tenure_years = serializers.IntegerField(read_only=True)
    manager_name = serializers.CharField(source="manager.name", read_only=True, default=None)
    username = serializers.CharField(source="user.username", read_only=True, default=None)

    class Meta:
        model = Employee
        fields = [
            "id", "name", "email", "department", "salary",
            "status", "status_display", "date_joined", "tenure_years",
            "manager", "manager_name", "username",
            "created_at", "updated_at",
        ]
        read_only_fields = ["created_at", "updated_at"]

    def validate_email(self, value):
        value = value.strip().lower()
        # DRF's UniqueValidator runs before this method and is case-sensitive,
        # so check case-insensitively here to avoid a DB IntegrityError (500)
        # when only the casing differs from an existing email.
        duplicates = Employee.objects.filter(email__iexact=value)
        if self.instance:
            duplicates = duplicates.exclude(pk=self.instance.pk)
        if duplicates.exists():
            raise serializers.ValidationError(
                "An employee with this email already exists."
            )
        return value

    def validate(self, attrs):
        # Manager cycle check lives in Employee.clean(); DRF skips it.
        instance = self.instance or Employee()
        for field, value in attrs.items():
            setattr(instance, field, value)
        try:
            instance.clean()
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.message_dict)
        return attrs


class LeaveRequestSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source="employee.name", read_only=True)
    department = serializers.CharField(source="employee.department", read_only=True)
    leave_type_display = serializers.CharField(
        source="get_leave_type_display", read_only=True
    )
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    days = serializers.IntegerField(read_only=True)
    reviewed_by_username = serializers.CharField(
        source="reviewed_by.username", read_only=True, default=None
    )

    class Meta:
        model = LeaveRequest
        fields = [
            "id", "employee", "employee_name", "department",
            "leave_type", "leave_type_display",
            "start_date", "end_date", "days", "reason",
            "status", "status_display",
            "reviewed_by", "reviewed_by_username", "reviewed_at",
            "created_at", "updated_at",
        ]
        read_only_fields = [
            "status", "reviewed_by", "reviewed_at", "created_at", "updated_at",
        ]

    def validate(self, attrs):
        # Run the model's clean() (date order + overlap) — DRF does not call
        # it automatically, so without this the API would accept overlapping
        # leave that the web form rejects.
        instance = self.instance or LeaveRequest()
        for field, value in attrs.items():
            setattr(instance, field, value)
        try:
            instance.clean()
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.message_dict)
        return attrs



class AttendanceSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source="employee.name", read_only=True)
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    worked_hours = serializers.FloatField(read_only=True)

    class Meta:
        model = Attendance
        fields = [
            "id", "employee", "employee_name", "date", "check_in", "check_out",
            "status", "status_display", "worked_hours", "notes",
            "created_at", "updated_at",
        ]
        read_only_fields = ["created_at", "updated_at"]

    def validate(self, attrs):
        instance = self.instance or Attendance()
        for field, value in attrs.items():
            setattr(instance, field, value)
        try:
            instance.clean()
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.message_dict)
        return attrs


class PayrollRunSerializer(serializers.ModelSerializer):
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    total_net = serializers.DecimalField(max_digits=14, decimal_places=2, read_only=True)
    total_gross = serializers.DecimalField(max_digits=14, decimal_places=2, read_only=True)
    payslip_count = serializers.SerializerMethodField()

    class Meta:
        model = PayrollRun
        fields = [
            "id", "month", "status", "status_display", "total_net",
            "total_gross", "payslip_count", "approved_at", "paid_at",
            "created_at", "updated_at",
        ]
        read_only_fields = [
            "status", "approved_at", "paid_at", "created_at", "updated_at",
        ]

    def get_payslip_count(self, obj):
        return obj.payslips.count()


class PayslipSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source="employee.name", read_only=True)
    department = serializers.CharField(source="employee.department", read_only=True)
    month = serializers.DateField(source="run.month", read_only=True)
    run_status = serializers.CharField(source="run.status", read_only=True)
    total_deductions = serializers.DecimalField(
        max_digits=12, decimal_places=2, read_only=True
    )

    class Meta:
        model = Payslip
        fields = [
            "id", "run", "month", "run_status", "employee", "employee_name",
            "department", "base_salary", "allowances", "gross_pay",
            "pf_deduction", "tax_deduction", "unpaid_leave_days",
            "unpaid_leave_deduction", "total_deductions", "net_pay",
            "created_at",
        ]
        read_only_fields = fields


class JobPostingSerializer(serializers.ModelSerializer):
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    candidate_count = serializers.SerializerMethodField()

    class Meta:
        model = JobPosting
        fields = [
            "id", "title", "department", "openings", "description",
            "status", "status_display", "candidate_count",
            "created_at", "updated_at",
        ]
        read_only_fields = ["created_at", "updated_at"]

    def get_candidate_count(self, obj):
        return obj.candidates.count()


class CandidateSerializer(serializers.ModelSerializer):
    job_title = serializers.CharField(source="job.title", read_only=True)
    stage_display = serializers.CharField(source="get_stage_display", read_only=True)

    class Meta:
        model = Candidate
        fields = [
            "id", "job", "job_title", "name", "email", "phone", "stage",
            "stage_display", "rating", "expected_salary", "notes",
            "applied_date", "hired_employee", "created_at", "updated_at",
        ]
        read_only_fields = ["stage", "hired_employee", "created_at", "updated_at"]

    def validate_email(self, value):
        return value.strip().lower()


class NotificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Notification
        fields = ["id", "title", "message", "link", "is_read", "created_at"]
        read_only_fields = fields
