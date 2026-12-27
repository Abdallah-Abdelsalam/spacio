"""
Admin-only views for managing staff workers (receptionists).

Workers can:
  - Log in
  - Use the check-in, active sessions, room requests, market orders, invoices pages
  - Not see admin-only pages (rooms CRUD, products, packages, subscriptions, etc.)

The admin creates worker accounts here, can deactivate them, and reset passwords.
"""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.crypto import get_random_string
from django.utils.translation import gettext_lazy as _

from .models import User


def _admin_required(request):
    """Raise PermissionDenied if the user is not an admin."""
    u = request.user
    if not u.is_authenticated or not (u.is_superuser or u.role in {"admin", "manager"}):
        raise PermissionDenied("Admin access required.")


@login_required
def worker_list(request):
    _admin_required(request)
    workers = User.objects.filter(role=User.Role.RECEPTIONIST).order_by("username")
    return render(request, "accounts/worker_list.html", {"workers": workers})


@login_required
def worker_create(request):
    _admin_required(request)

    if request.method == "POST":
        username = (request.POST.get("username") or "").strip()
        email = (request.POST.get("email") or "").strip()
        first_name = (request.POST.get("first_name") or "").strip()
        last_name = (request.POST.get("last_name") or "").strip()
        password = (request.POST.get("password") or "").strip()

        if not username:
            messages.error(request, _("Username is required."))
            return render(request, "accounts/worker_form.html", {"worker": None})

        if User.objects.filter(username=username).exists():
            messages.error(request, _("A user with that username already exists."))
            return render(request, "accounts/worker_form.html", {"worker": None})

        # Auto-generate password if not provided
        if not password:
            password = get_random_string(10)

        with transaction.atomic():
            worker = User.objects.create_user(
                username=username,
                email=email,
                password=password,
                first_name=first_name,
                last_name=last_name,
                role=User.Role.RECEPTIONIST,
                is_staff=True,
            )

        messages.success(
            request,
            _("Worker created. Username: %(u)s · Password: %(p)s — share now, this password will not be shown again.") % {
                "u": username,
                "p": password,
            },
        )
        return redirect("accounts:workers")

    return render(request, "accounts/worker_form.html", {"worker": None})


@login_required
def worker_edit(request, pk):
    _admin_required(request)
    worker = get_object_or_404(User, pk=pk, role=User.Role.RECEPTIONIST)

    if request.method == "POST":
        worker.email = (request.POST.get("email") or "").strip()
        worker.first_name = (request.POST.get("first_name") or "").strip()
        worker.last_name = (request.POST.get("last_name") or "").strip()
        worker.is_active = request.POST.get("is_active") == "on"

        # Optional password change
        new_password = (request.POST.get("password") or "").strip()
        if new_password:
            worker.set_password(new_password)

        worker.save()
        messages.success(request, _("Worker updated."))
        if new_password:
            messages.success(
                request,
                _("New password for %(u)s: %(p)s — share now.") % {"u": worker.username, "p": new_password},
            )
        return redirect("accounts:workers")

    return render(request, "accounts/worker_form.html", {"worker": worker})


@login_required
def worker_toggle(request, pk):
    _admin_required(request)
    worker = get_object_or_404(User, pk=pk, role=User.Role.RECEPTIONIST)
    if request.method == "POST":
        worker.is_active = not worker.is_active
        worker.save(update_fields=["is_active"])
        messages.success(
            request,
            _("Worker %(u)s is now %(status)s.") % {
                "u": worker.username,
                "status": _("active") if worker.is_active else _("inactive"),
            },
        )
    return redirect("accounts:workers")


@login_required
def worker_reset_password(request, pk):
    _admin_required(request)
    worker = get_object_or_404(User, pk=pk, role=User.Role.RECEPTIONIST)
    if request.method == "POST":
        new_password = get_random_string(10)
        worker.set_password(new_password)
        worker.save()
        messages.success(
            request,
            _("New password for %(u)s: %(p)s — share now.") % {"u": worker.username, "p": new_password},
        )
    return redirect("accounts:workers")

@login_required
def worker_export_csv(request):
    _admin_required(request)
    import csv
    from django.http import HttpResponse
    from .models import User

    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="spacio-workers.csv"'
    writer = csv.writer(response)
    writer.writerow(["Username", "First name", "Last name", "Email", "Status", "Last login"])

    for w in User.objects.filter(role=User.Role.RECEPTIONIST).order_by("username"):
        writer.writerow([
            w.username, w.first_name, w.last_name, w.email,
            "active" if w.is_active else "inactive",
            w.last_login.strftime("%Y-%m-%d %H:%M") if w.last_login else "",
        ])

    return response
