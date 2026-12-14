import threading

from django.conf import settings
from django.shortcuts import redirect

_local = threading.local()


def get_current_user():
    return getattr(_local, "user", None)


def get_current_ip():
    return getattr(_local, "ip", "")


class CurrentUserMiddleware:
    """Remembers who is making the request so every saved record can be traced."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        _local.user = request.user if getattr(request, "user", None) and request.user.is_authenticated else None
        fwd = request.META.get("HTTP_X_FORWARDED_FOR")
        _local.ip = fwd.split(",")[0].strip() if fwd else request.META.get("REMOTE_ADDR", "")
        try:
            return self.get_response(request)
        finally:
            _local.user = None
            _local.ip = ""


class LoginRequiredMiddleware:
    OPEN_PREFIXES = ("/login", "/static/", "/django-admin/")

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not request.user.is_authenticated and not request.path.startswith(self.OPEN_PREFIXES):
            return redirect(f"/login/?next={request.path}")
        return self.get_response(request)
