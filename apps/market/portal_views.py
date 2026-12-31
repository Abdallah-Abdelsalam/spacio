from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.utils.translation import gettext_lazy as _
from django.views.decorators.http import require_POST

from apps.customers.models import Customer
from .models import MarketOrder, Product
from .services import cancel_order, place_order, MarketError


def _customer(request):
    return Customer.objects.filter(user=request.user).first()


@login_required
def shop(request):
    from django.db.models import Q
    customer = _customer(request)
    if not customer:
        return redirect("portal:login")

    q = (request.GET.get("q") or "").strip()

    products = Product.objects.filter(is_active=True, stock_qty__gt=0).order_by("name")
    if q:
        products = products.filter(
            Q(name__icontains=q) | Q(description__icontains=q)
        )

    my_pending = customer.market_orders.filter(status=MarketOrder.Status.PENDING)
    return render(request, "market/shop.html", {
        "products": products,
        "my_pending": my_pending,
        "customer": customer,
        "q": q,
    })

@login_required
@require_POST
def place_order_view(request):
    customer = _customer(request)
    if not customer:
        return redirect("portal:login")

    items = []
    for key, value in request.POST.items():
        if key.startswith("qty_"):
            try:
                pid = int(key.split("_", 1)[1])
                qty = int(value or 0)
            except ValueError:
                continue
            if qty > 0:
                items.append({"product_id": pid, "quantity": qty})

    if not items:
        messages.error(request, _("Please pick a quantity greater than zero."))
        return redirect("market_portal:shop")

    note = request.POST.get("note", "").strip()[:200]
    active_session = customer.active_session()

    try:
        order = place_order(customer, items, note=note, session=active_session)
    except MarketError as e:
        messages.error(request, str(e))
        return redirect("market_portal:shop")

    messages.success(
        request,
        _("Thank you for your order — the admin will deliver it shortly."),
    )
    return redirect("market_portal:shop")


@login_required
@require_POST
def cancel_order_view(request, pk):
    customer = _customer(request)
    if not customer:
        return redirect("portal:login")
    try:
        cancel_order(pk, customer)
        messages.success(request, _("Order cancelled."))
    except MarketError as e:
        messages.error(request, str(e))
    return redirect("market_portal:shop")
