from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.decorators import login_required
from django.db import models
from django.db.models import Sum
from django.shortcuts import render
from django.utils import timezone

from apps.attendance.models import AttendanceSession
from apps.rooms.models import Room
from apps.customers.models import Customer, RoomRequest
from apps.reservations.models import Reservation
from apps.billing.models import Invoice, Expense, CustomerSubscription
from apps.market.models import MarketOrder, OrderLine, Ingredient


def _daily_series_from_sessions(days: int = 30):
    """
    Room revenue per day, derived from *closed sessions* (the source of truth
    that exists as soon as a checkout happens, even before an invoice row is read).
    """
    today = timezone.localdate()
    start = today - timedelta(days=days - 1)

    per_day = {start + timedelta(days=i): Decimal("0.00") for i in range(days)}
    qs = AttendanceSession.objects.filter(
        status=AttendanceSession.Status.CLOSED,
        check_out__date__gte=start,
        check_out__date__lte=today,
    ).values_list("check_out", "total_amount")

    for dt, amount in qs:
        key = timezone.localtime(dt).date()
        if key in per_day and amount is not None:
            per_day[key] += Decimal(amount)

    labels = [d.strftime("%b %d") for d in per_day.keys()]
    values = [float(v) for v in per_day.values()]
    return labels, values


def _daily_series_from_market(days: int = 30):
    """Market revenue per day from fulfilled orders (uses resolved_at)."""
    today = timezone.localdate()
    start = today - timedelta(days=days - 1)

    per_day = {start + timedelta(days=i): Decimal("0.00") for i in range(days)}
    qs = MarketOrder.objects.filter(
        status=MarketOrder.Status.FULFILLED,
        resolved_at__date__gte=start,
        resolved_at__date__lte=today,
    ).values_list("resolved_at", "total_amount")

    for dt, amount in qs:
        key = timezone.localtime(dt).date()
        if key in per_day and amount is not None:
            per_day[key] += Decimal(amount)

    labels = [d.strftime("%b %d") for d in per_day.keys()]
    values = [float(v) for v in per_day.values()]
    return labels, values


@login_required
def dashboard_view(request):
    # Workers (receptionists) get a simpler operational dashboard.
    if (
        request.user.is_authenticated
        and getattr(request.user, "role", None) == "receptionist"
        and not request.user.is_superuser
    ):
        return worker_dashboard(request)

    today = timezone.localdate()
    active_sessions = AttendanceSession.objects.filter(status=AttendanceSession.Status.ACTIVE)
    today_invoices = Invoice.objects.filter(created_at__date=today)

    invoice_total = Invoice.objects.aggregate(total=Sum("total_amount"))["total"] or Decimal("0")
    invoice_today = today_invoices.aggregate(total=Sum("total_amount"))["total"] or Decimal("0")

    fulfilled = MarketOrder.objects.filter(status=MarketOrder.Status.FULFILLED)
    market_total = fulfilled.aggregate(total=Sum("total_amount"))["total"] or Decimal("0")
    market_today = fulfilled.filter(resolved_at__date=today).aggregate(total=Sum("total_amount"))["total"] or Decimal("0")

    # Subscription revenue (paid upfront)
    subscription_revenue = (
        CustomerSubscription.objects
        .filter(status__in=[CustomerSubscription.Status.ACTIVE, CustomerSubscription.Status.EXPIRED])
        .aggregate(total=Sum("price_paid"))["total"]
        or Decimal("0")
    )
    # Expenses





    total_revenue = invoice_total + market_total + subscription_revenue


    # ---------- Revenue split: room / market × cash / card / other ----------
    # Room money collected at checkout = invoice.total_amount − invoice.market_total.
    # This is the actual money received for ROOM time only (excluding market items
    # that are billed through the same invoice, which are counted separately in
    # market revenue below — avoiding double counting).
    #
    # We do NOT use `first_hour_charge + additional_charge` because those fields
    # record the room's "list value" even for subscription-covered sessions where
    # the customer paid 0 (subscription covered the room, only market items were
    # paid at checkout).

    room_money_cash  = Decimal("0")
    room_money_card  = Decimal("0")
    room_money_other = Decimal("0")

    today_room_cash  = Decimal("0")
    today_room_card  = Decimal("0")
    today_room_other = Decimal("0")

    month_start_for_split = timezone.localdate().replace(day=1)
    from calendar import monthrange as _mr
    _today_for_split = timezone.localdate()
    month_end_for_split = _today_for_split.replace(day=_mr(_today_for_split.year, _today_for_split.month)[1])
    month_room_cash  = Decimal("0")
    month_room_card  = Decimal("0")
    month_room_other = Decimal("0")

    for inv in Invoice.objects.all():
        room_money = (inv.total_amount or 0) - (inv.market_total or 0)
        method = inv.payment_method or "other"
        is_today = inv.created_at and inv.created_at.date() == today
        is_month = inv.created_at and month_start_for_split <= inv.created_at.date() <= month_end_for_split

        if method == "cash":
            room_money_cash += room_money
            if is_today: today_room_cash += room_money
            if is_month: month_room_cash += room_money
        elif method == "card":
            room_money_card += room_money
            if is_today: today_room_card += room_money
            if is_month: month_room_card += room_money
        else:
            room_money_other += room_money
            if is_today: today_room_other += room_money
            if is_month: month_room_other += room_money

    # Market money by payment method (from MarketOrder.payment_method)
    # Counted ONCE here — the market portion embedded in invoices is excluded
    # from room_money above, so no double counting.
    mkt_cash_total  = MarketOrder.objects.filter(status=MarketOrder.Status.FULFILLED, payment_method="cash").aggregate(t=Sum("total_amount"))["t"] or Decimal("0")
    mkt_card_total  = MarketOrder.objects.filter(status=MarketOrder.Status.FULFILLED, payment_method="card").aggregate(t=Sum("total_amount"))["t"] or Decimal("0")
    mkt_other_total = MarketOrder.objects.filter(status=MarketOrder.Status.FULFILLED, payment_method="other").aggregate(t=Sum("total_amount"))["t"] or Decimal("0")

    today_mkt_cash  = MarketOrder.objects.filter(status=MarketOrder.Status.FULFILLED, payment_method="cash", resolved_at__date=today).aggregate(t=Sum("total_amount"))["t"] or Decimal("0")
    today_mkt_card  = MarketOrder.objects.filter(status=MarketOrder.Status.FULFILLED, payment_method="card", resolved_at__date=today).aggregate(t=Sum("total_amount"))["t"] or Decimal("0")
    today_mkt_other = MarketOrder.objects.filter(status=MarketOrder.Status.FULFILLED, payment_method="other", resolved_at__date=today).aggregate(t=Sum("total_amount"))["t"] or Decimal("0")

    month_mkt_cash  = MarketOrder.objects.filter(status=MarketOrder.Status.FULFILLED, payment_method="cash", resolved_at__date__gte=month_start_for_split, resolved_at__date__lte=month_end_for_split).aggregate(t=Sum("total_amount"))["t"] or Decimal("0")
    month_mkt_card  = MarketOrder.objects.filter(status=MarketOrder.Status.FULFILLED, payment_method="card", resolved_at__date__gte=month_start_for_split, resolved_at__date__lte=month_end_for_split).aggregate(t=Sum("total_amount"))["t"] or Decimal("0")
    month_mkt_other = MarketOrder.objects.filter(status=MarketOrder.Status.FULFILLED, payment_method="other", resolved_at__date__gte=month_start_for_split, resolved_at__date__lte=month_end_for_split).aggregate(t=Sum("total_amount"))["t"] or Decimal("0")

    # Subscription money (paid upfront at purchase; only count active/expired)
    subscription_revenue = CustomerSubscription.objects.filter(
        status__in=[CustomerSubscription.Status.ACTIVE, CustomerSubscription.Status.EXPIRED]
    ).aggregate(t=Sum("price_paid"))["t"] or Decimal("0")

    # Correct totals — no double counting
    room_cash_total  = room_money_cash
    room_card_total  = room_money_card
    room_other_total = room_money_other

    total_cash  = room_money_cash  + mkt_cash_total
    total_card  = room_money_card  + mkt_card_total
    total_other = room_money_other + mkt_other_total

    today_cash  = today_room_cash  + today_mkt_cash
    today_card  = today_room_card  + today_mkt_card
    today_other = today_room_other + today_mkt_other

    total_revenue = total_cash + total_card + total_other + subscription_revenue
    today_revenue = today_cash + today_card + today_other
    monthly_revenue = (month_room_cash + month_room_card + month_room_other
                       + month_mkt_cash + month_mkt_card + month_mkt_other)

    # Per-room revenue with cash/card split
    per_room_split = {}
    for inv in Invoice.objects.select_related("room"):
        room_name = inv.room.name
        if room_name not in per_room_split:
            per_room_split[room_name] = {"cash": Decimal("0"), "card": Decimal("0"), "other": Decimal("0")}
        room_money = (inv.total_amount or 0) - (inv.market_total or 0)
        method = inv.payment_method or "other"
        if method not in per_room_split[room_name]:
            method = "other"
        per_room_split[room_name][method] += room_money

    # ---------- Expenses + profit (today / monthly / all-time) ----------
    # Expenses for today and this month
    today_expenses_qs = Expense.objects.filter(paid_on=today)
    monthly_expenses = Expense.objects.filter(
        paid_on__gte=month_start_for_split,
        paid_on__lte=month_end_for_split,
    ).aggregate(t=Sum("amount"))["t"] or Decimal("0")
    expenses_today = today_expenses_qs.aggregate(t=Sum("amount"))["t"] or Decimal("0")
    expenses_total = Expense.objects.aggregate(t=Sum("amount"))["t"] or Decimal("0")

    # Derived profit numbers (from the new "no double counting" totals above)
    profit = total_revenue - expenses_total
    today_profit = today_revenue - expenses_today
    monthly_profit = monthly_revenue - monthly_expenses

    # ---------- Chart data ----------
    room_labels, room_values = _daily_series_from_sessions(30)
    market_labels, market_values = _daily_series_from_market(30)
    # Both series use the same date labels; room_labels is fine as the x-axis.
    combined_values = [round(r + m, 2) for r, m in zip(room_values, market_values)]

    # ---------- Per-room revenue (all time) ----------
    per_room_qs = (
        AttendanceSession.objects
        .filter(status=AttendanceSession.Status.CLOSED)
        .values("room__name")
        .annotate(total=Sum("total_amount"))
        .order_by("-total")
    )
    room_sales_labels = [row["room__name"] for row in per_room_qs]
    room_sales_values = [float(row["total"] or 0) for row in per_room_qs]

    # ---------- Per-product revenue (fulfilled) ----------
    per_product = {}
    for line in (
        OrderLine.objects
        .filter(order__status=MarketOrder.Status.FULFILLED)
        .select_related("product")
    ):
        per_product[line.product.name] = (
            per_product.get(line.product.name, Decimal("0")) + line.line_total
        )
    ordered = sorted(per_product.items(), key=lambda kv: kv[1], reverse=True)[:10]
    product_sales_labels = [name for name, _ in ordered]
    product_sales_values = [float(total) for _, total in ordered]

    # ---------- Pending approvals (dashboard widget) ----------
    pending_requests = (
        RoomRequest.objects
        .filter(status=RoomRequest.Status.PENDING)
        .select_related("customer", "room")
        .order_by("-created_at")[:10]
    )
    pending_orders = (
        MarketOrder.objects
        .filter(status=MarketOrder.Status.PENDING)
        .select_related("customer", "session__room")
        .prefetch_related("lines__product")
        .order_by("-created_at")[:10]
    )

    # Low-stock ingredients for the dashboard alert.
    low_stock = Ingredient.objects.filter(
        is_active=True,
        stock_quantity__lte=models.F("reorder_threshold"),
    ).order_by("stock_quantity")[:10]


    # Subscription revenue (paid upfront at purchase)
    from decimal import Decimal as _D
    subscription_revenue = (
        CustomerSubscription.objects
        .filter(status__in=[CustomerSubscription.Status.ACTIVE, CustomerSubscription.Status.EXPIRED])
        .aggregate(total=Sum("price_paid"))["total"]
        or _D("0")
    )


    # Today's revenue split by payment method
    today_paid = Invoice.objects.filter(
        paid_at__date=today,
        status=Invoice.Status.PAID,
    )
    cash_today = today_paid.filter(payment_method=Invoice.Method.CASH).aggregate(
        t=Sum("paid_amount")
    )["t"] or Decimal("0")
    card_today = today_paid.filter(payment_method=Invoice.Method.CARD).aggregate(
        t=Sum("paid_amount")
    )["t"] or Decimal("0")
    other_today = today_paid.filter(payment_method=Invoice.Method.OTHER).aggregate(
        t=Sum("paid_amount")
    )["t"] or Decimal("0")

    context = {
        "low_stock_ingredients": low_stock,
        "total_revenue": total_revenue,
        "today_revenue": today_revenue,
        "active_count": active_sessions.count(),
        "total_customers": Customer.objects.count(),
        "available_rooms": Room.objects.filter(is_active=True, is_occupied=False).count(),
        "occupied_rooms": Room.objects.filter(is_occupied=True).count(),
        "today_reservations": Reservation.objects.filter(reserved_for__date=today, status="pending").count(),
        "recent_sessions": AttendanceSession.objects.select_related("customer", "room").order_by("-check_in")[:8],
        "active_sessions": active_sessions.select_related("customer", "room"),
        "subscription_revenue": subscription_revenue,
        "expenses_total": expenses_total,
        "expenses_today": expenses_today,
        "profit": profit,
        "room_cash_total": room_cash_total,
        "room_card_total": room_card_total,
        "room_other_total": room_other_total,
        "mkt_cash_total": mkt_cash_total,
        "mkt_card_total": mkt_card_total,
        "mkt_other_total": mkt_other_total,
        "market_orders_cash_count": MarketOrder.objects.filter(status=MarketOrder.Status.FULFILLED, payment_method="cash").count(),
        "market_orders_card_count": MarketOrder.objects.filter(status=MarketOrder.Status.FULFILLED, payment_method="card").count(),
        "market_orders_other_count": MarketOrder.objects.filter(status=MarketOrder.Status.FULFILLED, payment_method="other").count(),
        "total_cash": total_cash,
        "total_card": total_card,
        "total_other": total_other,
        "today_room_cash": today_room_cash,
        "today_room_card": today_room_card,
        "today_room_other": today_room_other,
        "today_mkt_cash": today_mkt_cash,
        "today_mkt_card": today_mkt_card,
        "today_mkt_other": today_mkt_other,
        "today_cash": today_cash,
        "today_card": today_card,
        "today_other": today_other,
        "per_room_split": per_room_split,
        "today_profit": today_profit,
        "monthly_revenue": monthly_revenue,
        "monthly_expenses": monthly_expenses,
        "monthly_profit": monthly_profit,
        "expenses_total": expenses_total,
        "expenses_today": expenses_today,
        "profit": profit,
        "room_cash_total": room_cash_total,
        "room_card_total": room_card_total,
        "room_other_total": room_other_total,
        "mkt_cash_total": mkt_cash_total,
        "mkt_card_total": mkt_card_total,
        "mkt_other_total": mkt_other_total,
        "market_orders_cash_count": MarketOrder.objects.filter(status=MarketOrder.Status.FULFILLED, payment_method="cash").count(),
        "market_orders_card_count": MarketOrder.objects.filter(status=MarketOrder.Status.FULFILLED, payment_method="card").count(),
        "market_orders_other_count": MarketOrder.objects.filter(status=MarketOrder.Status.FULFILLED, payment_method="other").count(),
        "total_cash": total_cash,
        "total_card": total_card,
        "total_other": total_other,
        "today_room_cash": today_room_cash,
        "today_room_card": today_room_card,
        "today_room_other": today_room_other,
        "today_mkt_cash": today_mkt_cash,
        "today_mkt_card": today_mkt_card,
        "today_mkt_other": today_mkt_other,
        "today_cash": today_cash,
        "today_card": today_card,
        "today_other": today_other,
        "per_room_split": per_room_split,
        "today_profit": today_profit,
        "monthly_revenue": monthly_revenue,
        "monthly_expenses": monthly_expenses,
        "monthly_profit": monthly_profit,
        "cash_today": cash_today,
        "card_today": card_today,
        "other_today": other_today,
        "market_revenue": market_total,
        "market_today": market_today,
        "market_pending": MarketOrder.objects.filter(status=MarketOrder.Status.PENDING).count(),

        # Chart payloads
        "chart_labels": room_labels,
        "chart_room_values": room_values,
        "chart_market_values": market_values,
        "chart_combined_values": combined_values,
        "room_sales_labels": room_sales_labels,
        "room_sales_values": room_sales_values,
        "product_sales_labels": product_sales_labels,
        "product_sales_values": product_sales_values,

        # Pending approvals widget
        "pending_requests": pending_requests,
        "pending_orders": pending_orders,
        "pending_requests_count": RoomRequest.objects.filter(status=RoomRequest.Status.PENDING).count(),
        "pending_orders_count": MarketOrder.objects.filter(status=MarketOrder.Status.PENDING).count(),
    }
    return render(request, "dashboard.html", context)

@login_required
def worker_dashboard(request):
    """
    Simplified operational dashboard for receptionist / worker role.

    Shows:
      - Pending room requests (approve/reject)
      - Pending market orders (fulfill/reject)
      - Active sessions (with check-out)
      - Quick check-in button
    No revenue analytics, no CRUD links.
    """
    from apps.customers.requests_models import RoomRequest

    pending_requests = (
        RoomRequest.objects
        .filter(status=RoomRequest.Status.PENDING)
        .select_related("customer", "room")
        .order_by("-created_at")[:10]
    )
    pending_orders = (
        MarketOrder.objects
        .filter(status=MarketOrder.Status.PENDING)
        .select_related("customer", "session__room")
        .prefetch_related("lines__product")
        .order_by("-created_at")[:10]
    )
    active_sessions = (
        AttendanceSession.objects
        .filter(status=AttendanceSession.Status.ACTIVE)
        .select_related("customer", "room")
        .order_by("-check_in")
    )

    # ---------- Revenue + expenses (read-only for workers) ----------
    from apps.billing.models import Invoice as _Inv, Expense as _Exp, CustomerSubscription as _Sub
    from decimal import Decimal as _D
    from django.db.models import Sum as _Sum

    _today = timezone.localdate()

    def _room_sum_w(qs):
        total = _D("0")
        for inv in qs:
            total += (inv.first_hour_charge or 0) + (inv.additional_charge or 0)
        return total

    w_room_cash = _room_sum_w(_Inv.objects.filter(payment_method=_Inv.Method.CASH))
    w_room_card = _room_sum_w(_Inv.objects.filter(payment_method=_Inv.Method.CARD))
    w_room_other = _room_sum_w(_Inv.objects.filter(payment_method=_Inv.Method.OTHER))

    w_mkt_cash = MarketOrder.objects.filter(status=MarketOrder.Status.FULFILLED, payment_method="cash").aggregate(t=_Sum("total_amount"))["t"] or _D("0")
    w_mkt_card = MarketOrder.objects.filter(status=MarketOrder.Status.FULFILLED, payment_method="card").aggregate(t=_Sum("total_amount"))["t"] or _D("0")
    w_mkt_other = MarketOrder.objects.filter(status=MarketOrder.Status.FULFILLED, payment_method="other").aggregate(t=_Sum("total_amount"))["t"] or _D("0")

    w_subscription_revenue = _Sub.objects.filter(status__in=[_Sub.Status.ACTIVE, _Sub.Status.EXPIRED]).aggregate(t=_Sum("price_paid"))["t"] or _D("0")
    w_expenses_total = _Exp.objects.aggregate(t=_Sum("amount"))["t"] or _D("0")
    w_expenses_today = _Exp.objects.filter(paid_on=_today).aggregate(t=_Sum("amount"))["t"] or _D("0")

    w_total_revenue = w_room_cash + w_room_card + w_room_other + w_mkt_cash + w_mkt_card + w_mkt_other + w_subscription_revenue
    w_today_revenue = (
        _room_sum_w(_Inv.objects.filter(created_at__date=_today, payment_method=_Inv.Method.CASH))
        + _room_sum_w(_Inv.objects.filter(created_at__date=_today, payment_method=_Inv.Method.CARD))
        + _room_sum_w(_Inv.objects.filter(created_at__date=_today, payment_method=_Inv.Method.OTHER))
        + (MarketOrder.objects.filter(status=MarketOrder.Status.FULFILLED, resolved_at__date=_today).aggregate(t=_Sum("total_amount"))["t"] or _D("0"))
    )
    w_profit = w_total_revenue - w_expenses_total
    w_today_profit = w_today_revenue - w_expenses_today

    return render(request, "worker_dashboard.html", {
        "pending_requests": pending_requests,
        "pending_orders": pending_orders,
        "active_sessions": active_sessions,
        "pending_requests_count": RoomRequest.objects.filter(status=RoomRequest.Status.PENDING).count(),
        "pending_orders_count": MarketOrder.objects.filter(status=MarketOrder.Status.PENDING).count(),
        "active_sessions_count": active_sessions.count(),
        "room_cash_total": w_room_cash,
        "room_card_total": w_room_card,
        "room_other_total": w_room_other,
        "mkt_cash_total": w_mkt_cash,
        "mkt_card_total": w_mkt_card,
        "mkt_other_total": w_mkt_other,
        "market_orders_cash_count": MarketOrder.objects.filter(status=MarketOrder.Status.FULFILLED, payment_method="cash").count(),
        "market_orders_card_count": MarketOrder.objects.filter(status=MarketOrder.Status.FULFILLED, payment_method="card").count(),
        "market_orders_other_count": MarketOrder.objects.filter(status=MarketOrder.Status.FULFILLED, payment_method="other").count(),
        "subscription_revenue": w_subscription_revenue,
        "total_revenue": w_total_revenue,
        "today_revenue": w_today_revenue,
        "expenses_total": w_expenses_total,
        "expenses_today": w_expenses_today,
        "profit": w_profit,
        "today_profit": w_today_profit,
        "total_cash": (w_room_cash + w_mkt_cash),
        "total_card": (w_room_card + w_mkt_card),
        "total_other": (w_room_other + w_mkt_other),
    })

@login_required
def pending_counts_api(request):
    """JSON endpoint polled by staff pages (admin + worker) every ~5 seconds.
    Returns pending order / request counts and the latest 3 pending items
    so dashboards can show instant notifications + action buttons.
    """
    from django.http import JsonResponse

    u = getattr(request, "user", None)
    if not u or not u.is_authenticated:
        return JsonResponse({"error": "auth required"}, status=403)
    if not (u.is_superuser or u.is_staff or getattr(u, "role", None) in {"admin", "manager", "receptionist"}):
        return JsonResponse({"error": "forbidden"}, status=403)

    from apps.customers.models import RoomRequest
    from apps.market.models import MarketOrder
    from apps.attendance.models import AttendanceSession

    # Latest 3 pending orders (newest first) with details for the toast
    pending_orders_qs = (
        MarketOrder.objects
        .filter(status=MarketOrder.Status.PENDING)
        .select_related("customer", "session__room")
        .prefetch_related("lines__product")
        .order_by("-created_at")[:3]
    )
    pending_orders_data = []
    for o in pending_orders_qs:
        items_str = ", ".join(f"{l.quantity}× {l.product.name}" for l in o.lines.all()) or "—"
        room_name = ""
        if o.session and o.session.room:
            room_name = o.session.room.name
        pending_orders_data.append({
            "id": o.pk,
            "customer": o.customer.full_name,
            "phone": o.customer.phone,
            "items": items_str,
            "total": str(o.total_amount or 0),
            "room": room_name,
            "created_at": o.created_at.isoformat(),
        })

    # Latest 3 pending requests
    pending_requests_qs = (
        RoomRequest.objects
        .filter(status=RoomRequest.Status.PENDING)
        .select_related("customer", "room")
        .order_by("-created_at")[:3]
    )
    pending_requests_data = []
    for r in pending_requests_qs:
        pending_requests_data.append({
            "id": r.pk,
            "customer": r.customer.full_name,
            "phone": r.customer.phone,
            "room": r.room.name if r.room else "",
            "created_at": r.created_at.isoformat(),
        })

    return JsonResponse({
        "pending_orders_count": MarketOrder.objects.filter(status=MarketOrder.Status.PENDING).count(),
        "pending_requests_count": RoomRequest.objects.filter(status=RoomRequest.Status.PENDING).count(),
        "active_sessions_count": AttendanceSession.objects.filter(status=AttendanceSession.Status.ACTIVE).count(),
        "pending_orders": pending_orders_data,
        "pending_requests": pending_requests_data,
        "server_time": timezone.now().isoformat(),
    })

