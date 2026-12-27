from django.shortcuts import redirect
from django.urls import reverse

# URL prefixes that a customer IS allowed to reach.
CUSTOMER_ALLOWED_PREFIXES = (
    "/portal/",
    "/portal/market/",
    "/accounts/logout/",
    "/admin/",            # Django admin — only superusers get in; customers don't
    "/static/",
    "/media/",
)


class CustomerPortalMiddleware:
    """
    If a logged-in user is a Customer (has a Customer profile), restrict them
    to the /portal/ namespace. Prevents customers from wandering into staff URLs
    even if they type them.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user and user.is_authenticated and not user.is_staff:
            from .models import Customer
            is_customer = Customer.objects.filter(user=user).exists()
            if is_customer:
                path = request.path_info
                if not path.startswith(CUSTOMER_ALLOWED_PREFIXES):
                    return redirect(reverse("portal:home"))
        return self.get_response(request)
