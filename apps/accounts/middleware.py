"""
Role-based URL restrictions for Spacio staff.

Admins can go anywhere.
Workers can only access operational pages — sessions, requests, orders, invoices.
Customers are handled by their own middleware.
"""
from django.shortcuts import redirect
from django.urls import reverse
from django.contrib import messages


# URL prefixes that a worker is NOT allowed to access.
# The trailing slash matters — we match by prefix.
WORKER_BLOCKED_PREFIXES = (
    "/rooms/",                      # Room CRUD
    "/reservations/",               # Reservation management (admin-only)
    "/market/products/",            # Product CRUD
    "/market/ingredients/",         # Ingredient management
    "/billing/packages/",           # Package CRUD
    "/admin/",                      # Django admin (superusers only — handled separately)
)


class WorkerRestrictionsMiddleware:
    """
    If the logged-in user is a Worker (not admin), block access to
    admin-only URL prefixes and redirect them to the dashboard with a message.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user and user.is_authenticated and not user.is_superuser:
            # Only restrict users with the receptionist role.
            if getattr(user, "role", None) == "receptionist":
                path = request.path_info
                for prefix in WORKER_BLOCKED_PREFIXES:
                    if path.startswith(prefix):
                        # Don't use messages framework here — it may not be
                        # active yet depending on MIDDLEWARE order.
                        # Store the notice on the request; the dashboard can
                        # show it later if needed.
                        try:
                            messages.error(
                                request,
                                "You don't have access to that page. Please contact an administrator.",
                            )
                        except Exception:
                            pass  # Messages framework not ready — skip silently
                        return redirect(reverse("dashboard"))
        return self.get_response(request)
