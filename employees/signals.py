"""Audit logging + workflow notifications via signals.

Single place that records changes, so web views, API, and admin all get
audit entries and notifications without duplicating code (and without
double-logging: explicit service calls rely on these model saves).
Actor comes from the request-scoped context set by CurrentUserMiddleware.
"""

from django.db.models.signals import post_delete, post_save, pre_save
from django.dispatch import receiver
from django.urls import reverse

from . import services
from .models import (
    Attendance,
    AuditLog,
    Candidate,
    Employee,
    JobPosting,
    LeaveRequest,
    PayrollRun,
    Payslip,
)

AUDITED_MODELS = (Employee, LeaveRequest, Attendance, PayrollRun, Payslip,
                  JobPosting, Candidate)
# Track status/stage transitions for workflow notifications.
_TRANSITION_FIELD = {
    LeaveRequest: "status",
    PayrollRun: "status",
    Candidate: "stage",
}


def _audit(action, instance, summary=""):
    if services.audit_is_suppressed():
        return
    AuditLog.objects.create(
        actor=services.get_current_user(),
        action=action,
        model_name=instance.__class__.__name__,
        object_id=str(instance.pk or ""),
        object_repr=str(instance)[:250],
        summary=summary[:300],
    )


@receiver(pre_save)
def _capture_old_transition(sender, instance, **kwargs):
    field = _TRANSITION_FIELD.get(sender)
    if field is None or not instance.pk:
        instance._old_transition = None
        return
    old = sender.objects.filter(pk=instance.pk).values_list(field, flat=True).first()
    instance._old_transition = old


@receiver(post_save)
def _audit_save(sender, instance, created, **kwargs):
    if sender not in AUDITED_MODELS:
        return
    _audit("created" if created else "updated", instance)
    _notify_transition(sender, instance, created)


@receiver(post_delete)
def _audit_delete(sender, instance, **kwargs):
    if sender not in AUDITED_MODELS:
        return
    _audit("deleted", instance)


def _notify_transition(sender, instance, created):
    if created or services.audit_is_suppressed():
        return
    old = getattr(instance, "_old_transition", None)

    if sender is LeaveRequest and old == LeaveRequest.Status.PENDING:
        if instance.status in (LeaveRequest.Status.APPROVED, LeaveRequest.Status.REJECTED):
            employee_user = instance.employee.user
            services.notify(
                employee_user,
                f"Leave {instance.status}",
                f"Your {instance.get_leave_type_display()} leave "
                f"{instance.start_date} to {instance.end_date} was {instance.status}.",
                reverse("my_leave"),
            )
    elif sender is PayrollRun and old == PayrollRun.Status.DRAFT \
            and instance.status == PayrollRun.Status.APPROVED:
        for payslip in instance.payslips.select_related("employee__user"):
            services.notify(
                payslip.employee.user,
                "Payslip ready",
                f"Your {instance.month:%B %Y} payslip is approved: ₹{payslip.net_pay}.",
                reverse("my_payslips"),
            )
    elif sender is Candidate and old is not None and old != instance.stage:
        services.notify_group(
            services.ROLE_HR_ADMIN,
            "Candidate stage changed",
            f"{instance.name} moved to {instance.get_stage_display()} "
            f"for {instance.job.title}.",
            reverse("recruitment"),
        )
