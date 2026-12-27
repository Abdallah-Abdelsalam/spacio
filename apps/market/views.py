from django.contrib import messages
from django.contrib.auth.decorators import login_required, user_passes_test
from django.db.models import Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext_lazy as _
from django.views.decorators.http import require_POST

from .forms import ProductForm
from .models import MarketOrder, Product
from .services import fulfill_order, reject_order, MarketError
from apps.accounts.decorators import admin_required


def _staff(user):
    return user.is_authenticated and (
        user.is_superuser
        or getattr(user, "role", None) in {"admin", "manager", "receptionist"}
        or user.is_staff
    )


# ---------- Product management ----------

@login_required
@user_passes_test(_staff)
def product_list(request):
    products = Product.objects.all()
    return render(request, "market/product_list.html", {"products": products})


@login_required
@admin_required
@user_passes_test(_staff)
def product_create(request):
    from django.db import transaction
    from .forms import ProductForm, ProductIngredientFormSet

    form = ProductForm(request.POST or None, request.FILES or None)
    formset = ProductIngredientFormSet(request.POST or None, instance=Product())

    if request.method == "POST" and form.is_valid() and formset.is_valid():
        with transaction.atomic():
            product = form.save()
            formset.instance = product
            formset.save()
        messages.success(request, _("Product created."))
        return redirect("market:products")

    return render(request, "market/product_form.html", {
        "form": form,
        "formset": formset,
        "title": _("New product"),
    })


@login_required
@admin_required
@user_passes_test(_staff)
def product_edit(request, pk):
    from django.db import transaction
    from .forms import ProductForm, ProductIngredientFormSet

    product = get_object_or_404(Product, pk=pk)
    form = ProductForm(request.POST or None, request.FILES or None, instance=product)
    formset = ProductIngredientFormSet(request.POST or None, instance=product)

    if request.method == "POST" and form.is_valid() and formset.is_valid():
        with transaction.atomic():
            form.save()
            formset.save()
        messages.success(request, _("Product updated."))
        return redirect("market:products")

    return render(request, "market/product_form.html", {
        "form": form,
        "formset": formset,
        "title": _("Edit %(name)s") % {"name": product.name},
    })


@login_required
@admin_required
@user_passes_test(_staff)
def product_delete(request, pk):
    product = get_object_or_404(Product, pk=pk)
    if request.method == "POST":
        product.delete()
        messages.success(request, _("Product removed."))
        return redirect("market:products")
    return render(request, "market/product_confirm_delete.html", {"product": product})


# ---------- Order queue ----------

@login_required
@user_passes_test(_staff)
def order_queue(request):
    pending = (
        MarketOrder.objects
        .filter(status=MarketOrder.Status.PENDING)
        .select_related("customer")
        .prefetch_related("lines__product")
    )
    recent = (
        MarketOrder.objects
        .exclude(status=MarketOrder.Status.PENDING)
        .select_related("customer")
        .prefetch_related("lines__product")
        .order_by("-resolved_at")[:30]
    )

    fulfilled = MarketOrder.objects.filter(status=MarketOrder.Status.FULFILLED)
    agg = fulfilled.aggregate(revenue=Sum("total_amount"), cost=Sum("total_cost"))
    revenue = agg["revenue"] or 0
    cost = agg["cost"] or 0
    profit = revenue - cost

    return render(request, "market/order_queue.html", {
        "pending": pending,
        "recent": recent,
        "revenue": revenue,
        "cost": cost,
        "profit": profit,
    })


@login_required
@user_passes_test(_staff)
@require_POST
def order_fulfill(request, pk):
    try:
        fulfill_order(pk, actor=request.user)
    except MarketError as e:
        messages.error(request, str(e))
    else:
        messages.success(request, _("Order fulfilled. Stock updated."))
    return redirect("market:orders")


@login_required
@user_passes_test(_staff)
@require_POST
def order_reject(request, pk):
    try:
        reject_order(pk, reason=request.POST.get("reason", "")[:200])
    except MarketError as e:
        messages.error(request, str(e))
    else:
        messages.success(request, _("Order rejected."))
    return redirect("market:orders")
