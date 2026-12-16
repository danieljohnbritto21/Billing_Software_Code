from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import JsonResponse

from accounts.models import AuditLog


def get_client_ip(request) -> str | None:
    if request is None:
        return None
    x_forwarded_for = request.META.get("HTTP_X_FORWARDED_FOR")
    if x_forwarded_for:
        return x_forwarded_for.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")


def log_audit(
    actor,
    action: str,
    target_model: str = "",
    target_id: str = "",
    details: str = "",
    request=None,
) -> AuditLog:
    return AuditLog.objects.create(
        actor=actor if (actor and getattr(actor, "is_authenticated", False)) else None,
        action=action,
        target_model=target_model,
        target_id=str(target_id) if target_id else "",
        details=details,
        ip_address=get_client_ip(request),
    )


def admin_required(view_func):
    """Allow access only to authenticated Admin users."""

    @login_required
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_admin_role:
            if request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.content_type == "application/json":
                return JsonResponse({"error": "Admin permission required."}, status=403)
            raise PermissionDenied("Admin permission required.")
        return view_func(request, *args, **kwargs)

    return _wrapped


def staff_user_required(view_func):
    """Allow access to authenticated active Admin or Cashier users."""

    @login_required
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not (request.user.is_admin_role or request.user.is_cashier_role):
            if request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.content_type == "application/json":
                return JsonResponse({"error": "Authorized staff role required."}, status=403)
            raise PermissionDenied("Authorized staff role required.")
        return view_func(request, *args, **kwargs)

    return _wrapped
