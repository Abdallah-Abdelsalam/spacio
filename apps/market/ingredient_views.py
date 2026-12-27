from django.contrib import messages
from django.contrib.auth.decorators import login_required, user_passes_test
from django.db.models import F
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext_lazy as _

from .models import Ingredient
from apps.accounts.decorators import admin_required


def _staff(user):
    return user.is_authenticated and (
        user.is_superuser
        or getattr(user, "role", None) in {"admin", "manager", "receptionist"}
        or user.is_staff
    )


@login_required
@user_passes_test(_staff)
def ingredient_list(request):
    ingredients = Ingredient.objects.order_by("name")
    return render(request, "market/ingredient_list.html", {"ingredients": ingredients})


@login_required
@admin_required
@user_passes_test(_staff)
def ingredient_create(request):
    if request.method == "POST":
        name = (request.POST.get("name") or "").strip()
        unit = request.POST.get("unit") or "g"
        stock = request.POST.get("stock_quantity") or "0"
        threshold = request.POST.get("reorder_threshold") or "0"
        if not name:
            messages.error(request, _("Name is required."))
        else:
            try:
                ing, created = Ingredient.objects.get_or_create(
                    name=name,
                    defaults={
                        "unit": unit,
                        "stock_quantity": stock,
                        "reorder_threshold": threshold,
                    },
                )
                if not created:
                    messages.warning(request, _("An ingredient with this name already exists."))
                else:
                    messages.success(request, _("Ingredient created."))
                return redirect("market:ingredients")
            except Exception as e:
                messages.error(request, str(e))
    return render(request, "market/ingredient_form.html", {"ingredient": None})


@login_required
@admin_required
@user_passes_test(_staff)
def ingredient_edit(request, pk):
    ing = get_object_or_404(Ingredient, pk=pk)
    if request.method == "POST":
        ing.name = (request.POST.get("name") or ing.name).strip()
        ing.unit = request.POST.get("unit") or ing.unit
        try:
            ing.stock_quantity = request.POST.get("stock_quantity") or ing.stock_quantity
            ing.reorder_threshold = request.POST.get("reorder_threshold") or ing.reorder_threshold
        except Exception:
            pass
        ing.is_active = request.POST.get("is_active") == "on"
        ing.save()
        messages.success(request, _("Ingredient updated."))
        return redirect("market:ingredients")
    return render(request, "market/ingredient_form.html", {"ingredient": ing})


@login_required
@admin_required
@user_passes_test(_staff)
def ingredient_restock(request, pk):
    """Quick restock: add quantity to an ingredient."""
    ing = get_object_or_404(Ingredient, pk=pk)
    if request.method == "POST":
        try:
            amount = float(request.POST.get("amount", "0"))
            if amount <= 0:
                raise ValueError
            ing.stock_quantity = F("stock_quantity") + amount
            ing.save(update_fields=["stock_quantity"])
            ing.refresh_from_db()
            messages.success(request, _("Restocked %(name)s: +%(amt)s %(unit)s.") % {
                "name": ing.name, "amt": amount, "unit": ing.unit,
            })
        except (ValueError, TypeError):
            messages.error(request, _("Enter a positive quantity."))
    return redirect("market:ingredients")
