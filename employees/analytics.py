"""Workforce analytics computed with ORM aggregation.

Single source of truth for the dashboard (web) and /api/employees/stats/,
so the two can never drift apart. Payroll figures cover active + on-leave
employees only — inactive records are historical and must not inflate
current payroll or average salary.
"""

from datetime import date

from django.db.models import Avg, Count, Q, Sum
from django.db.models.functions import TruncMonth
from django.utils import timezone

from . import services
from .models import Employee, JobPosting, LeaveRequest, PayrollRun

STATUS_ORDER = [
    Employee.Status.ACTIVE,
    Employee.Status.ON_LEAVE,
    Employee.Status.INACTIVE,
]
STATUS_COLORS = {
    Employee.Status.ACTIVE: "#16a34a",
    Employee.Status.ON_LEAVE: "#d97706",
    Employee.Status.INACTIVE: "#dc2626",
}
SALARY_BUCKETS = [
    ("< ₹50k", Q(salary__lt=50_000)),
    ("₹50k–75k", Q(salary__gte=50_000, salary__lt=75_000)),
    ("₹75k–100k", Q(salary__gte=75_000, salary__lt=100_000)),
    ("₹100k+", Q(salary__gte=100_000)),
]


def _hiring_trend(months=12):
    """Hires per month for the last `months` months, zero-filled."""
    today = timezone.localdate()
    # First day of the month `months - 1` months ago.
    year, month = today.year, today.month - (months - 1)
    while month <= 0:
        month += 12
        year -= 1
    start = date(year, month, 1)

    rows = (
        Employee.objects.filter(date_joined__gte=start)
        .annotate(month=TruncMonth("date_joined"))
        .values("month")
        .annotate(total=Count("id"))
    )
    by_month = {(r["month"].year, r["month"].month): r["total"] for r in rows}

    labels, counts = [], []
    y, m = start.year, start.month
    for _ in range(months):
        labels.append(date(y, m, 1).strftime("%b %y"))
        counts.append(by_month.get((y, m), 0))
        m += 1
        if m > 12:
            m, y = 1, y + 1
    return labels, counts


def get_dashboard_analytics():
    today = timezone.localdate()
    payroll_qs = Employee.objects.exclude(status=Employee.Status.INACTIVE)

    aggregates = payroll_qs.aggregate(
        average_salary=Avg("salary"), total_salary=Sum("salary")
    )
    department_breakdown = list(
        Employee.objects.values("department")
        .annotate(count=Count("id"), average_salary=Avg("salary"))
        .order_by("-count", "department")
    )
    status_counts = {
        row["status"]: row["total"]
        for row in Employee.objects.values("status").annotate(total=Count("id"))
    }
    status_breakdown = [
        {
            "status": status,
            "label": Employee.Status(status).label,
            "count": status_counts.get(status, 0),
        }
        for status in STATUS_ORDER
        if status_counts.get(status, 0)
    ]

    hiring_labels, hiring_counts = _hiring_trend()

    salary_distribution = [
        {"label": label, "count": payroll_qs.filter(q).count()}
        for label, q in SALARY_BUCKETS
    ]

    joined_dates = list(
        payroll_qs.values_list("date_joined", flat=True)
    )
    if joined_dates:
        tenure_days = [(today - d).days for d in joined_dates]
        average_tenure_years = round(sum(tenure_days) / len(tenure_days) / 365.25, 1)
        longest_tenure_years = round(max(tenure_days) / 365.25, 1)
    else:
        average_tenure_years = longest_tenure_years = 0

    on_leave_today = list(
        LeaveRequest.objects.filter(
            status=LeaveRequest.Status.APPROVED,
            start_date__lte=today,
            end_date__gte=today,
        )
        .select_related("employee")
        .order_by("employee__name")
    )
    leave_type_breakdown = list(
        LeaveRequest.objects.values("leave_type", "status")
        .annotate(count=Count("id"))
        .order_by("leave_type", "status")
    )

    return {
        "total_employees": Employee.objects.count(),
        "active_employees": status_counts.get(Employee.Status.ACTIVE, 0),
        "total_departments": Employee.objects.values("department")
        .distinct()
        .count(),
        "average_salary": round(aggregates["average_salary"] or 0, 2),
        "total_salary": aggregates["total_salary"] or 0,
        "department_breakdown": department_breakdown,
        "department_labels": [d["department"] for d in department_breakdown],
        "department_counts": [d["count"] for d in department_breakdown],
        "department_average_salaries": [
            round(d["average_salary"] or 0) for d in department_breakdown
        ],
        "status_breakdown": status_breakdown,
        "status_labels": [s["label"] for s in status_breakdown],
        "status_counts": [s["count"] for s in status_breakdown],
        "status_colors": [STATUS_COLORS[s["status"]] for s in status_breakdown],
        "hiring_labels": hiring_labels,
        "hiring_counts": hiring_counts,
        "salary_distribution": salary_distribution,
        "salary_labels": [b["label"] for b in salary_distribution],
        "salary_counts": [b["count"] for b in salary_distribution],
        "average_tenure_years": average_tenure_years,
        "longest_tenure_years": longest_tenure_years,
        "pending_leave_count": LeaveRequest.objects.filter(
            status=LeaveRequest.Status.PENDING
        ).count(),
        "on_leave_today": on_leave_today,
        "on_leave_today_count": len(on_leave_today),
        "leave_type_breakdown": leave_type_breakdown,
        **_hrms_analytics(),
    }


def _hrms_analytics():
    """Attendance today, payroll cost trend, recruitment funnel, approvals."""
    funnel = services.recruitment_funnel()
    funnel["open_jobs"] = JobPosting.objects.filter(
        status=JobPosting.Status.OPEN
    ).count()
    runs = list(PayrollRun.objects.order_by("month")[:12])
    runs = list(reversed(runs[-6:])) if len(runs) > 6 else runs
    payroll_labels = [r.month.strftime("%b %y") for r in runs]
    payroll_totals = [float(r.total_net) for r in runs]
    return {
        "attendance_today": services.attendance_today_counts(),
        "payroll_labels": payroll_labels,
        "payroll_totals": payroll_totals,
        "latest_payroll_total": payroll_totals[-1] if payroll_totals else 0,
        "recruitment_funnel": funnel,
        "funnel_labels": funnel["labels"],
        "funnel_counts": funnel["counts"],
        "pending_approvals": LeaveRequest.objects.filter(
            status=LeaveRequest.Status.PENDING
        ).count(),
    }
