from . import services


class CurrentUserMiddleware:
    """Expose the request user to audit signals via a context var."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        token = services.set_current_user(getattr(request, "user", None))
        try:
            return self.get_response(request)
        finally:
            services.reset_current_user(token)
