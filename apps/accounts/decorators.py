"""
Role decorators for Spacio staff permissions.

Workers:
  - Check in/out customers
  - Manage active sessions
  - Approve room requests
  - Fulfill market orders
  - View invoices (no edits)

Admins (or superusers):
  - Everything above + CRUD on rooms, customers, products, packages, subscriptions
  - Delete invoices, manage payments
  - View dashboards, analytics
"""
from functools import wraps
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied


def _require_admin(user):
    return user.is_authenticated and (
        user.is_superuser
        or user.role in {"admin", "manager"}
    )


def _require_staff(user):
    return user.is_authenticated and (
        user.is_superuser
        or user.role in {"admin", "manager", "receptionist"}
        or user.is_staff
    )


def admin_required(view_func):
    """Only admins (and superusers) can access this view."""
    @wraps(view_func)
    @login_required
    def _wrapped(request, *args, **kwargs):
        if not _require_admin(request.user):
            raise PermissionDenied("You don't have permission to access this page.")
        return view_func(request, *args, **kwargs)
    return _wrapped


def staff_required(view_func):
    """Any staff (worker, manager, admin) can access this view."""
    @wraps(view_func)
    @login_required
    def _wrapped(request, *args, **kwargs):
        if not _require_staff(request.user):
            raise PermissionDenied("You don't have permission to access this page.")
        return view_func(request, *args, **kwargs)
    return _wrapped
