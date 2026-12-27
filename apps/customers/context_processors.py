def customer_profile(request):
    """
    Adds `customer_profile` to every template context:
      - a Customer instance if the logged-in user is a customer
      - None otherwise (staff, anonymous)
    """
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return {"customer_profile": None}
    from .models import Customer
    return {"customer_profile": Customer.objects.filter(user=user).first()}
