"""HRMS business logic: roles, audit/notification helpers, attendance,
payroll calculation, and hiring. Views/API stay thin and call these."""

import calendar
from contextvars import ContextVar
from datetime import date, time, timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.contrib.auth.models import Group, Permission
from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone

from .models import (
    Attendance,
    Candidate,
    Employee,
    LeaveRequest,
    Notification,
    PayrollRun,
    Payslip,
)

# ---------------------------------------------------------------------------
# Request-scoped context (set by middleware / seed command)
# ---------------------------------------------------------------------------

_current_user = ContextVar("hrms_current_user", default=None)
_audit_suppressed = ContextVar("hrms_audit_suppressed", default=False)


def set_current_user(user):
    return _current_user.set(user)


def reset_current_user(token):
    _current_user.reset(token)


def get_current_user():
    user = _current_user.get()
    return user if user is not None and getattr(user, "is_authenticated", False) else None


class suppress_audit:
    """Context manager: seed/demo data should not flood the audit log."""

    def __enter__(self):
        self._token = _audit_suppressed.set(True)
        return self

    def __exit__(self, *exc):
        _audit_suppressed.reset(self._token)
        return False


def audit_is_suppressed():
    return _audit_suppressed.get()


# ---------------------------------------------------------------------------
# Roles
# ---------------------------------------------------------------------------

ROLE_HR_ADMIN = "HR Admin"
ROLE_MANAGER = "Manager"
ROLE_EMPLOYEE = "Employee"

_ALL_MODELS = [
    "employee", "leaverequest", "attendance", "payrollrun", "payslip",
    "jobposting", "candidate", "auditlog", "notification",
]

ROLE_PERMISSIONS = {
    ROLE_HR_ADMIN: [
        f"{action}_{model}"
        for model in _ALL_MODELS
        for action in ("add", "change", "delete", "view")
    ],
    ROLE_MANAGER: [
        "view_employee", "view_leaverequest", "change_leaverequest",
        "add_leaverequest", "view_attendance", "add_attendance",
        "change_attendance", "view_payslip", "view_payrollrun",
        "view_jobposting", "view_candidate", "add_candidate",
        "change_candidate", "view_notification",
    ],
    ROLE_EMPLOYEE: [
        "add_leaverequest", "view_leaverequest", "view_attendance",
        "add_attendance", "change_attendance", "view_payslip",
        "view_notification",
    ],
}


def ensure_role_groups():
    """Create/refresh the three role groups with their permissions."""
    groups = {}
    for role, codenames in ROLE_PERMISSIONS.items():
        group, _ = Group.objects.get_or_create(name=role)
        perms = Permission.objects.filter(
            content_type__app_label="employees", codename__in=codenames
        )
        group.permissions.set(perms)
        groups[role] = group
    return groups


def _in_group(user, name):
    return user.is_authenticated and user.groups.filter(name=name).exists()


def is_hr_admin(user):
    return user.is_authenticated and (user.is_superuser or _in_group(user, ROLE_HR_ADMIN))


def is_manager(user):
    return user.is_authenticated and _in_group(user, ROLE_MANAGER)


def is_employee_role(user):
    return user.is_authenticated and _in_group(user, ROLE_EMPLOYEE)


def linked_employee(user):
    if not user.is_authenticated:
        return None
    return Employee.objects.filter(user=user).first()


def visible_employees(user, queryset=None):
    """Object-level scoping: HR sees everyone, managers see their reports
    (+ self), employee-role users see only themselves. Users with no HRMS
    role keep the legacy behaviour (dashboard visible to staff accounts)."""
    qs = queryset if queryset is not None else Employee.objects.all()
    if is_hr_admin(user):
        return qs
    me = linked_employee(user)
    if is_manager(user) and me is not None:
        return qs.filter(Q(manager=me) | Q(pk=me.pk))
    if is_employee_role(user):
        return qs.filter(pk=me.pk) if me else qs.none()
    return qs


def can_access_employee(user, employee):
    if employee is None:
        return False
    return visible_employees(user).filter(pk=employee.pk).exists()


def scope_by_employee(user, queryset, employee_field="employee"):
    """Scope a queryset that has an employee FK the same way."""
    if is_hr_admin(user):
        return queryset
    me = linked_employee(user)
    if is_manager(user) and me is not None:
        return queryset.filter(
            Q(**{f"{employee_field}__manager": me}) | Q(**{employee_field: me})
        )
    if is_employee_role(user):
        return queryset.filter(**{employee_field: me}) if me else queryset.none()
    return queryset


# ---------------------------------------------------------------------------
# Notifications
# ---------------------------------------------------------------------------

def notify(user, title, message="", link=""):
    if user is None:
        return None
    return Notification.objects.create(
        recipient=user, title=title[:150], message=message[:300], link=link[:250]
    )


def notify_group(group_name, title, message="", link=""):
    from django.contrib.auth import get_user_model

    users = get_user_model().objects.filter(groups__name=group_name, is_active=True)
    return [notify(u, title, message, link) for u in users]


# ---------------------------------------------------------------------------
# Attendance
# ---------------------------------------------------------------------------

def work_start_time():
    raw = getattr(settings, "WORK_START_TIME", "09:30")
    hour, minute = raw.split(":")
    return time(int(hour), int(minute))


def approved_leave_on(employee, day):
    return LeaveRequest.objects.filter(
        employee=employee,
        status=LeaveRequest.Status.APPROVED,
        start_date__lte=day,
        end_date__gte=day,
    ).first()


def check_in(employee, when=None):
    """Check an employee in for today. Approved leave wins (on-leave, no
    double-count); late is measured against WORK_START_TIME + grace."""
    when = when or timezone.localtime()
    today = when.date()
    record, _ = Attendance.objects.get_or_create(employee=employee, date=today)
    if approved_leave_on(employee, today):
        record.status = Attendance.Status.ON_LEAVE
        record.save(update_fields=["status", "updated_at"])
        return record, "on_leave"
    if record.check_in:
        return record, "already_checked_in"
    record.check_in = when.time().replace(microsecond=0)
    grace = timedelta(minutes=getattr(settings, "LATE_GRACE_MINUTES", 15))
    from datetime import datetime

    deadline = datetime.combine(today, work_start_time()) + grace
    record.status = (
        Attendance.Status.LATE if when.replace(tzinfo=None) > deadline
        else Attendance.Status.PRESENT
    )
    record.save(update_fields=["check_in", "status", "updated_at"])
    return record, "checked_in"


def check_out(employee, when=None):
    when = when or timezone.localtime()
    today = when.date()
    record = Attendance.objects.filter(employee=employee, date=today).first()
    if record is None or not record.check_in:
        raise ValueError("No check-in found for today. Check in first.")
    if record.check_out:
        return record, "already_checked_out"
    record.check_out = when.time().replace(microsecond=0)
    if record.check_out <= record.check_in:
        raise ValueError("Check-out must be after check-in.")
    if record.worked_hours is not None and record.worked_hours < 4:
        record.status = Attendance.Status.HALF_DAY
    record.save(update_fields=["check_out", "status", "updated_at"])
    return record, "checked_out"


def attendance_summary(year, month, queryset=None):
    """Per-employee monthly counts: present/late/half-day/absent/on-leave."""
    qs = queryset if queryset is not None else Attendance.objects.all()
    rows = (
        qs.filter(date__year=year, date__month=month)
        .values("employee_id", "employee__name", "employee__department", "status")
        .annotate(total=Count("id"))
    )
    summary = {}
    for row in rows:
        entry = summary.setdefault(
            row["employee_id"],
            {
                "employee_id": row["employee_id"],
                "name": row["employee__name"],
                "department": row["employee__department"],
                "present": 0, "late": 0, "half_day": 0, "absent": 0, "on_leave": 0,
            },
        )
        entry[row["status"]] = row["total"]
    for entry in summary.values():
        entry["working_days_present"] = (
            entry["present"] + entry["late"] + entry["half_day"] * 0.5
        )
    return sorted(summary.values(), key=lambda e: e["name"])


def attendance_today_counts(queryset=None):
    today = timezone.localdate()
    qs = queryset if queryset is not None else Attendance.objects.all()
    counts = {
        row["status"]: row["total"]
        for row in qs.filter(date=today).values("status").annotate(total=Count("id"))
    }
    # Employees on approved leave today count as on-leave even before an
    # attendance row exists for them.
    on_leave_ids = set(
        LeaveRequest.objects.filter(
            status=LeaveRequest.Status.APPROVED,
            start_date__lte=today, end_date__gte=today,
        ).values_list("employee_id", flat=True)
    )
    recorded_on_leave = set(
        qs.filter(date=today, status=Attendance.Status.ON_LEAVE)
        .values_list("employee_id", flat=True)
    )
    counts[Attendance.Status.ON_LEAVE] = len(on_leave_ids | recorded_on_leave)
    return {
        "present": counts.get(Attendance.Status.PRESENT, 0),
        "late": counts.get(Attendance.Status.LATE, 0),
        "half_day": counts.get(Attendance.Status.HALF_DAY, 0),
        "absent": counts.get(Attendance.Status.ABSENT, 0),
        "on_leave": counts.get(Attendance.Status.ON_LEAVE, 0),
    }


# ---------------------------------------------------------------------------
# Payroll
# ---------------------------------------------------------------------------

PAISE = Decimal("0.01")


def _money(value):
    return Decimal(value).quantize(PAISE, rounding=ROUND_HALF_UP)


def unpaid_leave_days_in_month(employee, year, month):
    first = date(year, month, 1)
    last = date(year, month, calendar.monthrange(year, month)[1])
    days = 0
    leaves = LeaveRequest.objects.filter(
        employee=employee,
        leave_type=LeaveRequest.LeaveType.UNPAID,
        status=LeaveRequest.Status.APPROVED,
        start_date__lte=last,
        end_date__gte=first,
    )
    for leave in leaves:
        start = max(leave.start_date, first)
        end = min(leave.end_date, last)
        days += (end - start).days + 1
    return days


def calculate_payslip(employee, year, month):
    """Payroll rules (all Decimal, each component rounded HALF_UP to paise):
    base = employee.salary (monthly); allowances = ALLOWANCE% of base;
    gross = base + allowances; PF = PF% of base; tax = TAX% of gross;
    unpaid deduction = base/30 per approved unpaid-leave day in the month;
    net = gross - PF - tax - unpaid deduction."""
    base = _money(employee.salary)
    allowance_pct = Decimal(str(getattr(settings, "PAYROLL_ALLOWANCE_PERCENT", 10)))
    pf_pct = Decimal(str(getattr(settings, "PAYROLL_PF_PERCENT", 12)))
    tax_pct = Decimal(str(getattr(settings, "PAYROLL_TAX_PERCENT", 5)))
    allowances = _money(base * allowance_pct / 100)
    gross = _money(base + allowances)
    pf = _money(base * pf_pct / 100)
    tax = _money(gross * tax_pct / 100)
    unpaid_days = unpaid_leave_days_in_month(employee, year, month)
    unpaid_deduction = _money(base / 30 * unpaid_days)
    net = _money(gross - pf - tax - unpaid_deduction)
    return {
        "base_salary": base,
        "allowances": allowances,
        "gross_pay": gross,
        "pf_deduction": pf,
        "tax_deduction": tax,
        "unpaid_leave_days": unpaid_days,
        "unpaid_leave_deduction": unpaid_deduction,
        "net_pay": net,
    }


@transaction.atomic
def generate_payroll(year, month, user=None):
    """Create/refresh the draft payroll run for a month. Approved/paid runs
    are locked. Inactive employees are excluded."""
    run, _ = PayrollRun.objects.get_or_create(
        month=date(year, month, 1), defaults={"created_by": user}
    )
    if run.status != PayrollRun.Status.DRAFT:
        raise ValueError(
            f"Payroll for {run.month:%B %Y} is {run.status} and cannot be regenerated."
        )
    run.payslips.all().delete()
    employees = Employee.objects.exclude(status=Employee.Status.INACTIVE)
    Payslip.objects.bulk_create(
        [
            Payslip(run=run, employee=emp, **calculate_payslip(emp, year, month))
            for emp in employees
        ]
    )
    return run


# ---------------------------------------------------------------------------
# Recruitment
# ---------------------------------------------------------------------------

@transaction.atomic
def hire_candidate(candidate, salary=None):
    """Move an offer-stage candidate to hired and create/link the Employee.
    Duplicate-safe: an existing employee with the same email is linked,
    never duplicated."""
    if candidate.stage != Candidate.Stage.OFFER:
        raise ValueError("Only candidates at Offer stage can be hired.")
    employee = Employee.objects.filter(email=candidate.email).first()
    if employee is None:
        employee = Employee.objects.create(
            name=candidate.name,
            email=candidate.email,
            department=candidate.job.department,
            salary=salary or candidate.expected_salary or 50000,
            status=Employee.Status.ACTIVE,
            date_joined=timezone.localdate(),
        )
    candidate.hired_employee = employee
    candidate.stage = Candidate.Stage.HIRED
    candidate.save(update_fields=["hired_employee", "stage", "updated_at"])
    return employee


def recruitment_funnel():
    counts = {
        row["stage"]: row["total"]
        for row in Candidate.objects.values("stage").annotate(total=Count("id"))
    }
    stages = [
        {"stage": stage, "label": label, "count": counts.get(stage, 0)}
        for stage, label in Candidate.Stage.choices
    ]
    total = sum(counts.values())
    hired = counts.get(Candidate.Stage.HIRED, 0)
    return {
        "stages": stages,
        "labels": [s["label"] for s in stages],
        "counts": [s["count"] for s in stages],
        "total_candidates": total,
        "open_jobs": 0,  # filled by caller to avoid an extra import cycle
        "hire_conversion_percent": round(hired / total * 100, 1) if total else 0,
    }
