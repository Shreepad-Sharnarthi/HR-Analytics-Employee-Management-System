from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from .models import Employee, LeaveRequest


class EmployeeSerializer(serializers.ModelSerializer):
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    tenure_years = serializers.IntegerField(read_only=True)

    class Meta:
        model = Employee
        fields = [
            "id", "name", "email", "department", "salary",
            "status", "status_display", "date_joined", "tenure_years",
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
