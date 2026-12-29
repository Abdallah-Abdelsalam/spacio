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
    expenses_total = Expense.objects.aggregate(total=Sum("amount"))["total"] or Decimal("0")
    expenses_today = Expense.objects.filter(paid_on=timezone.localdate()).aggregate(total=Sum("amount"))["total"] or Decimal("0")





    total_revenue = invoice_total + market_total + subscription_revenue
    profit = total_revenue - expenses_total

    today_revenue = invoice_today + market_today

    # ---------- Monthly + today's profit ----------
    from calendar import monthrange
    today_d = timezone.localdate()
    month_start = today_d.replace(day=1)
    month_end   = today_d.replace(day=monthrange(today_d.year, today_d.month)[1])

    # Monthly revenue: invoice total (created in month) + market total (fulfilled in month) + subscription (started in month)
    month_invoices = Invoice.objects.filter(created_at__date__gte=month_start, created_at__date__lte=month_end)
    monthly_invoice_total = month_invoices.aggregate(t=Sum("total_amount"))["t"] or Decimal("0")

    month_market = MarketOrder.objects.filter(
        status=MarketOrder.Status.FULFILLED,
        resolved_at__date__gte=month_start,
        resolved_at__date__lte=month_end,
    )
    monthly_market_total = month_market.aggregate(t=Sum("total_amount"))["t"] or Decimal("0")

    monthly_subscription = CustomerSubscription.objects.filter(
        status__in=[CustomerSubscription.Status.ACTIVE, CustomerSubscription.Status.EXPIRED],
        start_date__gte=month_start,
        start_date__lte=month_end,
    ).aggregate(t=Sum("price_paid"))["t"] or Decimal("0")

    monthly_revenue = monthly_invoice_total + monthly_market_total + monthly_subscription

    monthly_expenses = Expense.objects.filter(
        paid_on__gte=month_start, paid_on__lte=month_end
    ).aggregate(t=Sum("amount"))["t"] or Decimal("0")

    today_profit = today_revenue - expenses_today
    monthly_profit = monthly_revenue - monthly_expenses
    profit = total_revenue - expenses_total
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
        "today_profit": today_profit,
        "monthly_revenue": monthly_revenue,
        "monthly_expenses": monthly_expenses,
        "monthly_profit": monthly_profit,
        "expenses_total": expenses_total,
        "expenses_today": expenses_today,
        "profit": profit,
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

    return render(request, "worker_dashboard.html", {
        "pending_requests": pending_requests,
        "pending_orders": pending_orders,
        "active_sessions": active_sessions,
        "pending_requests_count": RoomRequest.objects.filter(status=RoomRequest.Status.PENDING).count(),
        "pending_orders_count": MarketOrder.objects.filter(status=MarketOrder.Status.PENDING).count(),
        "active_sessions_count": active_sessions.count(),
    })
