from functools import wraps

from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.urls import reverse


def staff_required(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        user = request.user
        if not user.is_authenticated:
            return redirect_to_login(request.path, reverse("workspace:login"))
        if not user.is_active or not user.is_staff:
            raise PermissionDenied
        if not user.is_verified():
            return redirect_to_login(request.path, reverse("workspace:login"))
        return view(request, *args, **kwargs)
    return wrapped


def require_permission(user, permission):
    if not user.has_perm(permission):
        raise PermissionDenied
