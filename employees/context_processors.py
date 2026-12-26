from . import services
from .models import Notification


def hrms_context(request):
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {}
    return {
        "unread_notifications": Notification.objects.filter(
            recipient=user, is_read=False
        ).count(),
        "is_hr_admin": services.is_hr_admin(user),
        "is_manager_role": services.is_manager(user),
        "is_employee_role": services.is_employee_role(user),
        "my_employee": services.linked_employee(user),
    }
