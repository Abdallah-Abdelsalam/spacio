from decimal import Decimal
"""
Market business logic.

Fulfillment is atomic and locks product rows so stock can't be oversold.
"""
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from .models import MarketOrder, Product


class MarketError(Exception):
    pass


@transaction.atomic
def place_order(customer, items, note: str = "", session=None, payment_method="cash") -> MarketOrder:
    """
    items: [{"product_id": int, "quantity": int}, ...]
    Validates availability and snapshots prices.
    """
    if not items:
        raise MarketError(_("Order is empty."))

    # Auto-detect the customer's active session if not explicitly provided.
    # This ensures the market order is attached to the current check-in
    # (so the invoice includes it when the customer checks out).
    if session is None and customer is not None:
        try:
            session = customer.active_session()
        except Exception:
            session = None

    order = MarketOrder.objects.create(customer=customer, note=note[:200], session=session, payment_method=payment_method)

    from .models import OrderLine
    for row in items:
        try:
            product = Product.objects.get(pk=row["product_id"])
        except Product.DoesNotExist:
            raise MarketError(_("A product in your order no longer exists."))
        qty = int(row["quantity"])
        if qty <= 0:
            continue
        if not product.is_active:
            raise MarketError(
                _("%(name)s is not available.") % {"name": product.name}
            )
        if product.stock_qty < qty:
            raise MarketError(
                _("Only %(available)s of %(name)s available.") % {
                    "available": product.stock_qty,
                    "name": product.name,
                }
            )

        OrderLine.objects.create(
            order=order,
            product=product,
            quantity=qty,
            unit_price=product.sell_price,
            unit_cost=product.cost_price,
        )

    if not order.lines.exists():
        raise MarketError(_("Order is empty."))

    order.recalc_totals()
    return order


@transaction.atomic
def fulfill_order(order_id: int, actor=None) -> MarketOrder:
    order = MarketOrder.objects.select_for_update().get(pk=order_id)
    if order.status != MarketOrder.Status.PENDING:
        raise MarketError(_("Order is not pending."))

    # Lock product rows first.
    product_ids = list(order.lines.values_list("product_id", flat=True))
    locked_products = {
        p.id: p
        for p in Product.objects.select_for_update().filter(id__in=product_ids)
    }

    # Check product stock.
    for line in order.lines.select_related("product"):
        p = locked_products[line.product_id]
        if p.stock_qty < line.quantity:
            raise MarketError(
                _("Not enough stock for %(name)s (need %(need)s, have %(have)s).") % {
                    "name": p.name,
                    "need": line.quantity,
                    "have": p.stock_qty,
                }
            )

    # Load all recipes for the ordered products.
    from .models import ProductIngredient, Ingredient
    recipes = (
        ProductIngredient.objects
        .filter(product_id__in=product_ids)
        .select_related("ingredient")
    )
    recipes_by_product = {}
    for r in recipes:
        recipes_by_product.setdefault(r.product_id, []).append(r)

    # Compute total ingredient usage across all order lines.
    ingredient_usage = {}
    for line in order.lines.all():
        for r in recipes_by_product.get(line.product_id, []):
            required = r.quantity_per_unit * line.quantity
            ingredient_usage[r.ingredient_id] = ingredient_usage.get(r.ingredient_id, Decimal("0")) + required

    # Lock the ingredient rows and verify stock.
    if ingredient_usage:
        locked_ingredients = {
            i.id: i
            for i in Ingredient.objects.select_for_update().filter(id__in=ingredient_usage.keys())
        }
        for ing_id, required in ingredient_usage.items():
            ing = locked_ingredients[ing_id]
            if ing.stock_quantity < required:
                raise MarketError(
                    _("Not enough %(name)s in stock (need %(need)s %(unit)s, have %(have)s %(unit)s).") % {
                        "name": ing.name,
                        "need": required,
                        "have": ing.stock_quantity,
                        "unit": ing.unit,
                    }
                )
        # Decrement ingredients.
        for ing_id, required in ingredient_usage.items():
            ing = locked_ingredients[ing_id]
            ing.stock_quantity = ing.stock_quantity - required
            ing.save(update_fields=["stock_quantity", "updated_at"])

    # Decrement product stock.
    for line in order.lines.all():
        p = locked_products[line.product_id]
        p.stock_qty = p.stock_qty - line.quantity
        p.save(update_fields=["stock_qty", "updated_at"])

    order.status = MarketOrder.Status.FULFILLED
    order.resolved_at = timezone.now()
    order.save(update_fields=["status", "resolved_at"])
    return order


@transaction.atomic
def reject_order(order_id: int, reason: str = "") -> MarketOrder:
    order = MarketOrder.objects.select_for_update().get(pk=order_id)
    if order.status != MarketOrder.Status.PENDING:
        raise MarketError(_("Order is not pending."))
    order.status = MarketOrder.Status.REJECTED
    order.admin_note = reason[:200]
    order.resolved_at = timezone.now()
    order.save(update_fields=["status", "admin_note", "resolved_at"])
    return order


@transaction.atomic
def cancel_order(order_id: int, customer) -> MarketOrder:
    order = MarketOrder.objects.select_for_update().get(pk=order_id, customer=customer)
    if order.status != MarketOrder.Status.PENDING:
        raise MarketError(_("Only pending orders can be cancelled."))
    order.status = MarketOrder.Status.CANCELLED
    order.resolved_at = timezone.now()
    order.save(update_fields=["status", "resolved_at"])
    return order
