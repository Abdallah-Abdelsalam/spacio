from decimal import Decimal
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from apps.accounts.decorators import admin_required
from .models import Expense


@login_required
@admin_required
def expense_list(request):
    expenses = Expense.objects.all()
    total = expenses.aggregate(total=Sum("amount"))["total"] or Decimal("0")
    return render(request, "billing/expense_list.html", {"expenses": expenses, "total": total})


@login_required
@admin_required
def expense_create(request):
    if request.method == "POST":
        try:
            amount = Decimal(request.POST.get("amount", "0"))
            if amount <= 0:
                raise ValueError("Amount must be positive.")
            Expense.objects.create(
                category=request.POST.get("category", Expense.Category.OTHER),
                amount=amount,
                description=(request.POST.get("description") or "").strip(),
                paid_on=request.POST.get("paid_on") or timezone.localdate().isoformat(),
            )
            messages.success(request, _("Expense added successfully."))
            return redirect("billing:expenses")
        except Exception as e:
            messages.error(request, str(e))
    return render(request, "billing/expense_form.html", {
        "expense": None,
        "categories": Expense.Category.choices,
        "today": timezone.localdate().isoformat(),
    })


@login_required
@admin_required
def expense_delete(request, pk):
    expense = get_object_or_404(Expense, pk=pk)
    if request.method == "POST":
        expense.delete()
        messages.success(request, _("Expense deleted."))
        return redirect("billing:expenses")
    return render(request, "billing/expense_confirm_delete.html", {"expense": expense})
