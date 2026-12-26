from django.apps import AppConfig


class EmployeesConfig(AppConfig):
    default = True
    name = 'employees'

    def ready(self):
        from . import signals  # noqa: F401  (registers audit/notification receivers)
