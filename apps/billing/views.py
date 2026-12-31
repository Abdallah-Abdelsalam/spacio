import csv
from decimal import Decimal, InvalidOperation
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import render, get_object_or_404, redirect
from django.contrib import messages
from django.db import transaction
from django.utils import timezone
from .models import Invoice, Payment
from django.utils.translation import gettext_lazy as _


@login_required
def invoice_list(request):
    from django.core.paginator import Paginator
    from django.db.models import Q, Sum

    qs = Invoice.objects.select_related("customer", "room", "session").order_by("-created_at")

    # --- Status filter ---
    status = (request.GET.get("status") or "").strip()
    if status:
        qs = qs.filter(status=status)

    # --- Payment method filter ---
    method = (request.GET.get("method") or "").strip()
    if method:
        qs = qs.filter(payment_method=method)

    # --- Customer search (name or phone) ---
    customer_q = (request.GET.get("customer") or "").strip()
    if customer_q:
        qs = qs.filter(
            Q(customer__full_name__icontains=customer_q)
            | Q(customer__phone__icontains=customer_q)
        )

    # --- Date range ---
    date_from = (request.GET.get("date_from") or "").strip()
    date_to   = (request.GET.get("date_to") or "").strip()
    if date_from:
        qs = qs.filter(created_at__date__gte=date_from)
    if date_to:
        qs = qs.filter(created_at__date__lte=date_to)

    # --- Totals for the filtered set ---
    totals = qs.aggregate(
        total=Sum("total_amount"),
        paid=Sum("paid_amount"),
    )
    filtered_total = totals["total"] or 0
    filtered_paid = totals["paid"] or 0
    filtered_balance = filtered_total - filtered_paid

    # --- Pagination (50 per page) ---
    paginator = Paginator(qs, 50)
    page_obj = paginator.get_page(request.GET.get("page"))

    # Preserve filters across pagination (build a query string without `page`)
    params = request.GET.copy()
    params.pop("page", None)
    filter_qs = params.urlencode()

    context = {
        "invoices": page_obj,
        "page_obj": page_obj,
        "is_paginated": paginator.num_pages > 1,
        "total_count": paginator.count,
        "filtered_total": filtered_total,
        "filtered_paid": filtered_paid,
        "filtered_balance": filtered_balance,
        "status_choices": Invoice.Status.choices,
        "method_choices": Invoice.Method.choices,
        "selected_status": status,
        "selected_method": method,
        "search_customer": customer_q,
        "date_from": date_from,
        "date_to": date_to,
        "filter_qs": filter_qs,
    }
    return render(request, "billing/list.html", context)

@login_required
def invoice_detail(request, pk):
    invoice = get_object_or_404(Invoice.objects.select_related("customer", "room", "session"), pk=pk)
    return render(request, "billing/detail.html", {"invoice": invoice})


@login_required
@transaction.atomic
def invoice_mark_paid(request, pk):
    invoice = get_object_or_404(Invoice.objects.select_for_update(), pk=pk)
    method = request.POST.get("method", Invoice.Method.CASH)
    if request.method == "POST":
        amount = invoice.balance
        if amount > 0:
            Payment.objects.create(invoice=invoice, amount=amount, method=method)
            invoice.paid_amount = invoice.total_amount
            invoice.payment_method = method
            invoice.paid_at = timezone.now()
            invoice.refresh_status()
            invoice.save()
            messages.success(request, _("Invoice marked as paid."))
        return redirect("billing:detail", pk=pk)
    return render(request, "billing/mark_paid.html", {"invoice": invoice})


@login_required
@transaction.atomic
def invoice_record_payment(request, pk):
    invoice = get_object_or_404(Invoice.objects.select_for_update(), pk=pk)
    if request.method == "POST":
        try:
            amount = Decimal(request.POST.get("amount", "0"))
        except InvalidOperation:
            amount = Decimal("0")
        method = request.POST.get("method", Invoice.Method.CASH)
        if amount <= 0:
            messages.error(request, _("Amount must be positive."))
        elif amount > invoice.balance:
            messages.error(request, _("Amount exceeds balance."))
        else:
            Payment.objects.create(invoice=invoice, amount=amount, method=method,
                                   note=request.POST.get("note", ""))
            invoice.paid_amount += amount
            invoice.payment_method = method
            invoice.refresh_status()
            if invoice.status == Invoice.Status.PAID:
                invoice.paid_at = timezone.now()
            invoice.save()
            messages.success(request, _("Payment recorded."))
    return redirect("billing:detail", pk=pk)


@login_required
def export_invoices_csv(request):
    """Export invoices as CSV. Respects the same filters as invoice_list."""
    import csv
    from django.db.models import Q
    from django.http import HttpResponse

    qs = Invoice.objects.select_related("customer", "room").order_by("-created_at")

    # Same filters as invoice_list
    status = (request.GET.get("status") or "").strip()
    if status:
        qs = qs.filter(status=status)

    method = (request.GET.get("method") or "").strip()
    if method:
        qs = qs.filter(payment_method=method)

    customer_q = (request.GET.get("customer") or "").strip()
    if customer_q:
        qs = qs.filter(
            Q(customer__full_name__icontains=customer_q)
            | Q(customer__phone__icontains=customer_q)
        )

    date_from = (request.GET.get("date_from") or "").strip()
    date_to = (request.GET.get("date_to") or "").strip()
    if date_from:
        qs = qs.filter(created_at__date__gte=date_from)
    if date_to:
        qs = qs.filter(created_at__date__lte=date_to)

    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="spacio-invoices.csv"'
    writer = csv.writer(response)
    writer.writerow(["Number", "Customer", "Phone", "Room", "Check-in", "Check-out",
                     "Minutes", "Total (EGP)", "Paid", "Status", "Method"])
    for inv in qs:
        writer.writerow([
            inv.number,
            inv.customer.full_name,
            inv.customer.phone,
            inv.room.name,
            inv.check_in.isoformat(),
            inv.check_out.isoformat(),
            inv.duration_minutes,
            inv.total_amount,
            inv.paid_amount,
            inv.get_status_display(),
            inv.get_payment_method_display() if inv.payment_method else "",
        ])
    return response
