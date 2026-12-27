from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.utils.translation import gettext_lazy as _

from .models import Customer
from .forms import CustomerForm
from apps.attendance.models import AttendanceSession
from apps.billing.models import Invoice
from apps.accounts.decorators import admin_required


@login_required
def customer_list(request):
    q = request.GET.get("q", "").strip()
    qs = Customer.objects.all()
    if q:
        qs = qs.filter(Q(full_name__icontains=q) | Q(phone__icontains=q))
    return render(request, "customers/list.html", {"customers": qs, "q": q})


@login_required
@admin_required
def customer_create(request):
    form = CustomerForm(request.POST or None)
    if form.is_valid():
        customer = form.save()
        pw = getattr(form, "generated_password", None)
        if pw:
            messages.success(
                request,
                _("Customer created. Portal login → username: %(u)s / password: %(p)s "
                  "(copy this now — it will not be shown again).") % {
                    "u": customer.user.username,
                    "p": pw,
                },
            )
        else:
            messages.success(request, _("Customer created."))
        return redirect("customers:list")
    return render(request, "customers/form.html", {
        "form": form,
        "title": _("New customer"),
    })


@login_required
@admin_required
def customer_edit(request, pk):
    c = get_object_or_404(Customer, pk=pk)
    form = CustomerForm(request.POST or None, instance=c)
    if form.is_valid():
        form.save()
        messages.success(request, _("Customer updated."))
        return redirect("customers:detail", pk=pk)
    return render(request, "customers/form.html", {
        "form": form,
        "title": _("Edit %(name)s") % {"name": c.full_name},
    })


@login_required
def customer_detail(request, pk):
    customer = get_object_or_404(Customer, pk=pk)
    sessions = AttendanceSession.objects.filter(customer=customer).order_by("-check_in")
    invoices = Invoice.objects.filter(customer=customer).order_by("-created_at")
    return render(request, "customers/detail.html", {
        "customer": customer,
        "sessions": sessions,
        "invoices": invoices,
    })

@login_required
@admin_required
def customer_reset_code(request, pk):
    """Generate a new login code for the customer and store it for admin visibility."""
    from .codes import generate_customer_code

    customer = get_object_or_404(Customer, pk=pk)
    if request.method != "POST":
        return redirect("customers:detail", pk=pk)

    new_code = generate_customer_code(6)
    if customer.user_id:
        customer.user.set_password(new_code)
        customer.user.save()
    else:
        # No linked user — create one with this code.
        customer.ensure_user_account(password=new_code)

    customer.login_code = new_code
    customer.save(update_fields=["login_code"])

    messages.success(
        request,
        _("New login code for %(name)s: %(code)s") % {
            "name": customer.full_name,
            "code": new_code,
        },
    )
    return redirect("customers:detail", pk=pk)

    if not customer.user:
        # Create the user if missing.
        code = customer.ensure_user_account()
    else:
        new_code = generate_customer_code(6)
        customer.user.set_password(new_code)
        customer.user.save()
        code = new_code

    messages.success(
        request,
        _("New login code for %(name)s: %(code)s — share it with them now (not shown again).") % {
            "name": customer.full_name,
            "code": code,
        },
    )
    return redirect("customers:detail", pk=pk)
