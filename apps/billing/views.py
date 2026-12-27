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
    qs = Invoice.objects.select_related("customer", "room").all()
    status = request.GET.get("status")
    if status:
        qs = qs.filter(status=status)
    return render(request, "billing/list.html", {"invoices": qs})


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
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="spacio-invoices.csv"'
    writer = csv.writer(response)
    writer.writerow(["Number", "Customer", "Room", "Check-in", "Check-out",
                     "Minutes", "Total (EGP)", "Paid", "Status", "Method"])
    for inv in Invoice.objects.select_related("customer", "room"):
        writer.writerow([inv.number, inv.customer.full_name, inv.room.name,
                         inv.check_in.isoformat(), inv.check_out.isoformat(),
                         inv.duration_minutes, inv.total_amount, inv.paid_amount,
                         inv.get_status_display(), inv.payment_method])
    return response
