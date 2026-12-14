from functools import wraps

from django.contrib import messages
from django.shortcuts import redirect

from .models import PERMISSIONS


def user_can(user, perm):
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    profile = getattr(user, "profile", None)
    role = getattr(profile, "role", None)
    return bool(role and getattr(role, f"can_{perm}", False))


def perm_map(user):
    return {code: user_can(user, code) for code, _, _ in PERMISSIONS}


def perm_required(*perms):
    """Allow the view if the user holds ANY of the given permissions."""
    def deco(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if any(user_can(request.user, p) for p in perms):
                return view(request, *args, **kwargs)
            messages.error(request, "You don't have access to that page. Please ask the administrator.")
            return redirect("dashboard")
        return wrapper
    return deco
