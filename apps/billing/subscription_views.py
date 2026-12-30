from decimal import Decimal
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required, user_passes_test
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone as tz
from django.utils.translation import gettext_lazy as _

from apps.customers.models import Customer
from .models import CustomerSubscription, SubscriptionPackage
from apps.accounts.decorators import admin_required, staff_required


def _staff(user):
    return user.is_authenticated and (user.is_staff or user.is_superuser)


# ---------- Package CRUD ----------

@login_required
@user_passes_test(_staff)
def package_list(request):
    packages = SubscriptionPackage.objects.order_by("hours")
    return render(request, "billing/package_list.html", {"packages": packages})


@login_required
@admin_required
@user_passes_test(_staff)
def package_create(request):
    if request.method == "POST":
        try:
            SubscriptionPackage.objects.create(
                name=request.POST.get("name", "").strip(),
                hours=request.POST.get("hours", "0"),
                price=request.POST.get("price", "0"),
                description=request.POST.get("description", "").strip(),
                is_active=request.POST.get("is_active") == "on",
            )
            messages.success(request, _("Package created."))
            return redirect("billing:packages")
        except Exception as e:
            messages.error(request, str(e))
    return render(request, "billing/package_form.html", {"package": None})


@login_required
@admin_required
@user_passes_test(_staff)
def package_edit(request, pk):
    package = get_object_or_404(SubscriptionPackage, pk=pk)
    if request.method == "POST":
        package.name = request.POST.get("name", package.name).strip()
        try:
            package.hours = request.POST.get("hours", package.hours)
            package.price = request.POST.get("price", package.price)
        except Exception:
            pass
        package.description = request.POST.get("description", "").strip()
        package.is_active = request.POST.get("is_active") == "on"
        package.save()
        messages.success(request, _("Package updated."))
        return redirect("billing:packages")
    return render(request, "billing/package_form.html", {"package": package})


@login_required
@admin_required
@user_passes_test(_staff)
def package_toggle(request, pk):
    package = get_object_or_404(SubscriptionPackage, pk=pk)
    if request.method == "POST":
        package.is_active = not package.is_active
        package.save(update_fields=["is_active", "updated_at"])
        messages.success(request, _("Package status updated."))
    return redirect("billing:packages")


# ---------- Customer subscriptions ----------

@login_required
@user_passes_test(_staff)
def subscription_list(request):
    subs = CustomerSubscription.objects.select_related("customer", "package")
    return render(request, "billing/subscription_list.html", {"subscriptions": subs})


@login_required
@staff_required
@user_passes_test(_staff)
def subscription_create_for_customer(request, customer_id):
    customer = get_object_or_404(Customer, pk=customer_id)
    if request.method == "POST":
        package_id = request.POST.get("package_id")
        try:
            package = SubscriptionPackage.objects.get(pk=package_id, is_active=True)
        except SubscriptionPackage.DoesNotExist:
            messages.error(request, _("Invalid package."))
            return redirect("billing:subscription_create", customer_id=customer.pk)

        start = tz.localdate()
        end = start + timedelta(days=30)

        with transaction.atomic():
            # Mark any existing active subscriptions for this customer as cancelled.
            CustomerSubscription.objects.filter(
                customer=customer,
                status=CustomerSubscription.Status.ACTIVE,
            ).update(status=CustomerSubscription.Status.CANCELLED)

            sub = CustomerSubscription.objects.create(
                customer=customer,
                package=package,
                hours_total=package.hours,
                minutes_total=int(package.hours * 60),
                minutes_used=0,
                price_paid=package.price,
                start_date=start,
                end_date=end,
                status=CustomerSubscription.Status.ACTIVE,
            )
        messages.success(
            request,
            _("Subscription created: %(pkg)s · %(h)s hours · %(p)s EGP (until %(d)s)") % {
                "pkg": package.name,
                "h": package.hours,
                "p": package.price,
                "d": end,
            },
        )
        return redirect("customers:detail", pk=customer.pk)

    packages = SubscriptionPackage.objects.filter(is_active=True).order_by("hours")
    return render(request, "billing/subscription_form.html", {
        "customer": customer,
        "packages": packages,
    })


@login_required
@staff_required
@user_passes_test(_staff)
def subscription_cancel(request, pk):
    sub = get_object_or_404(CustomerSubscription, pk=pk)
    if request.method == "POST":
        sub.status = CustomerSubscription.Status.CANCELLED
        sub.save(update_fields=["status", "updated_at"])
        messages.success(request, _("Subscription cancelled."))
    return redirect("customers:detail", pk=sub.customer.pk)

@login_required
@staff_required
@user_passes_test(_staff)
def subscription_create(request):
    """
    Create a new subscription for any customer.
    Provides a customer picker + package picker on one page.
    """
    from datetime import timedelta

    if request.method == "POST":
        customer_id = request.POST.get("customer_id")
        package_id = request.POST.get("package_id")

        try:
            customer = Customer.objects.get(pk=customer_id)
            package = SubscriptionPackage.objects.get(pk=package_id, is_active=True)
        except (Customer.DoesNotExist, SubscriptionPackage.DoesNotExist, ValueError, TypeError):
            messages.error(request, _("Invalid customer or package."))
            return render(request, "billing/subscription_form.html", {
                "customers": Customer.objects.order_by("full_name"),
                "packages": SubscriptionPackage.objects.filter(is_active=True).order_by("hours"),
                "selected_customer_id": customer_id,
                "selected_package_id": package_id,
            })

        start = tz.localdate()
        end = start + timedelta(days=30)

        with transaction.atomic():
            # Cancel any active subscription for this customer first.
            CustomerSubscription.objects.filter(
                customer=customer,
                status=CustomerSubscription.Status.ACTIVE,
            ).update(status=CustomerSubscription.Status.CANCELLED)

            sub = CustomerSubscription.objects.create(
                customer=customer,
                package=package,
                hours_total=package.hours,
                minutes_total=int(package.hours * 60),
                hours_used=Decimal("0"),
                minutes_used=0,
                price_paid=package.price,
                start_date=start,
                end_date=end,
                status=CustomerSubscription.Status.ACTIVE,
            )

        messages.success(
            request,
            _("Subscription created for %(name)s: %(pkg)s · %(h)s hours · %(p)s EGP (until %(d)s)") % {
                "name": customer.full_name,
                "pkg": package.name,
                "h": package.hours,
                "p": package.price,
                "d": end,
            },
        )
        return redirect("customers:detail", pk=customer.pk)

    return render(request, "billing/subscription_form.html", {
        "customers": Customer.objects.order_by("full_name"),
        "packages": SubscriptionPackage.objects.filter(is_active=True).order_by("hours"),
        "selected_customer_id": request.GET.get("customer"),
        "selected_package_id": request.GET.get("package"),
    })
