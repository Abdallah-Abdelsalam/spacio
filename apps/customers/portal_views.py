from django.contrib.auth.decorators import login_required
from django.contrib.auth import login as auth_login, logout as auth_logout
from django.contrib import messages
from django.shortcuts import render, redirect, get_object_or_404
from django.db import transaction
from django.utils import timezone
tz = timezone  # compatibility alias
from django.utils.translation import gettext_lazy as _

from apps.accounts.forms import SpacioLoginForm, CustomerLoginForm
from apps.rooms.models import Room
from apps.billing.services import live_estimate
from apps.attendance.models import AttendanceSession
from .models import Customer, RoomRequest
from .portal_forms import CustomerRegistrationForm


def _require_customer(request):
    """Return the Customer linked to the logged-in user, or None."""
    return Customer.objects.filter(user=request.user).first()


# ---------- Auth ----------

def portal_login(request):
    if request.user.is_authenticated:
        return redirect("portal:home")

    form = CustomerLoginForm(request, data=request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.get_user()
        if not Customer.objects.filter(user=user).exists():
            messages.error(request, _("This account is not a customer account. Use the staff login."))
        else:
            auth_login(request, user)
            return redirect("portal:home")
    return render(request, "portal/login.html", {"form": form})


def portal_logout(request):
    auth_logout(request)
    return redirect("portal:login")


def portal_register(request):
    """
    Public customer self-registration.

    The customer provides full name + phone number. The system creates:
      - a Customer row
      - a linked User with username = phone number
      - a randomly generated 6-digit code as the password (shown once)

    After registration the customer is auto-logged in.
    """
    from django.db import transaction
    from django.contrib.auth import login as auth_login
    from .portal_forms import CustomerRegistrationForm
    from .models import Customer

    if request.user.is_authenticated:
        return redirect("portal:home")

    form = CustomerRegistrationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                customer = Customer.objects.create(
                    full_name=form.cleaned_data["full_name"].strip(),
                    phone=form.cleaned_data["phone"].strip(),
                    email=(form.cleaned_data.get("email") or "").strip(),
                )
                code = customer.ensure_user_account()
        except Exception as e:
            messages.error(request, _("Could not create your account: %(err)s") % {"err": e})
        else:
            auth_login(request, customer.user)
            messages.success(
                request,
                _("Welcome to Spacio! Your login code is %(code)s — save it to log in from other devices.") % {
                    "code": code,
                },
            )
            return redirect("portal:home")

    return render(request, "portal/register.html", {"form": form})


# ---------- Portal home ----------

@login_required
def portal_home(request):
    customer = _require_customer(request)
    if not customer:
        messages.error(request, _("No customer profile is linked to this account."))
        return redirect("portal:login")

    # Auto-activate any scheduled sessions that are now due.
    from apps.attendance.services import activate_due_sessions
    activate_due_sessions()

    active = customer.active_session()
    pending = customer.room_requests.filter(status=RoomRequest.Status.PENDING).first()
    history = (
        customer.room_requests
        .exclude(status=RoomRequest.Status.PENDING)
        .order_by("-created_at")[:10]
    )

    if active:
        est = live_estimate(active.first_hour_rate, active.additional_hour_rate, active.check_in)
        active.estimate_total = est.total
        active.elapsed = active.elapsed_minutes()

    # If there's an unseen checkout invoice for this customer, show it now.
    unseen = _unseen_checkout_invoice(customer)
    if unseen:
        return redirect("portal:checkout_invoice", pk=unseen.pk)


    show_code = (not customer.code_shown) and bool(getattr(customer, "login_code", None))
    return render(request, "portal/home.html", {
        "show_code": show_code,
        "customer": customer,
        "active": active,
        "pending_request": pending,
        "history": history,
    })


# ---------- Room requests ----------

@login_required
def portal_rooms(request):
    """Simplified room request page — no time picker.

    Customer just picks a room and clicks 'Request'. The admin approves,
    and the timer starts at approval time. Billing still uses real elapsed
    minutes at checkout.
    """
    customer = _require_customer(request)
    if not customer:
        return redirect("portal:login")

    # One active or pending request at a time per customer
    if customer.active_session() or customer.room_requests.filter(
        status=RoomRequest.Status.PENDING
    ).exists():
        messages.info(request, _("You already have an active or pending room."))
        return redirect("portal:home")

    # Newest rooms first (most recently created at the top)
    rooms = (
        Room.objects.filter(is_active=True, is_occupied=False)
        .order_by("-created_at")
    )

    return render(request, "portal/rooms.html", {"rooms": rooms})

@login_required
def portal_request_room(request, room_id):
    """Customer requests a room — no time or duration. Admin approves,
    and the timer starts. Admin checks out to end it."""
    customer = _require_customer(request)
    if not customer:
        return redirect("portal:login")

    if request.method != "POST":
        return redirect("portal:rooms")

    room = get_object_or_404(Room, pk=room_id)
    if room.is_occupied or not room.is_active:
        messages.error(request, _("Room is no longer available."))
        return redirect("portal:rooms")

    if customer.active_session():
        messages.error(request, _("You already have an active session."))
        return redirect("portal:home")

    if customer.room_requests.filter(status=RoomRequest.Status.PENDING).exists():
        messages.error(request, _("You already have a pending request."))
        return redirect("portal:home")

    RoomRequest.objects.create(customer=customer, room=room)
    messages.success(
        request,
        _("Request sent. The timer will start as soon as the admin approves."),
    )
    return redirect("portal:home")

@login_required
def portal_cancel_request(request, request_id):
    customer = _require_customer(request)
    if not customer:
        return redirect("portal:login")
    rr = get_object_or_404(
        RoomRequest, pk=request_id, customer=customer, status=RoomRequest.Status.PENDING
    )
    if request.method == "POST":
        rr.status = RoomRequest.Status.CANCELLED
        rr.resolved_at = timezone.now()
        rr.save(update_fields=["status", "resolved_at"])
        messages.success(request, _("Request cancelled."))
    return redirect("portal:home")

# ============================================================
# Recurring bookings
# ============================================================

# ============================================================
# Busy-times API — used by the room picker and the recurring form
# ============================================================

def _unseen_checkout_invoice(customer):
    """Return the most-recent invoice for this customer's *last closed session*
    if the customer hasn't seen it yet. Returns None otherwise.

    "Unseen" = invoice.pk != customer.seen_checkout_invoice_id.
    """
    from apps.billing.models import Invoice
    if not customer:
        return None

    # Latest invoice across all of this customer's closed sessions
    inv = (
        Invoice.objects
        .filter(customer=customer, session__status="closed")
        .order_by("-created_at")
        .first()
    )
    if not inv:
        return None
    if customer.seen_checkout_invoice_id == inv.pk:
        return None
    return inv

@login_required
def portal_checkout_invoice(request, pk):
    """One-time invoice view shown to the customer right after admin checkout.

    Renders the same detail.html template as the admin view, but:
      - hides the Mark-paid / Record-payment admin actions
      - adds a prominent 'Back to my session' button at the top
    Marks the invoice as seen when the customer clicks Back (or on any GET,
    so reloading the page does not lose the state).
    """
    from apps.billing.models import Invoice

    customer = _require_customer(request)
    if not customer:
        return redirect("portal:login")

    invoice = get_object_or_404(Invoice.objects.select_related("customer", "room", "session"), pk=pk)
    if invoice.customer_id != customer.pk:
        # Don't leak other customers' invoices
        return redirect("portal:home")

    # Mark as seen NOW so that a refresh doesn't loop the customer back here.
    if customer.seen_checkout_invoice_id != invoice.pk:
        customer.seen_checkout_invoice_id = invoice.pk
        customer.save(update_fields=["seen_checkout_invoice_id"])

    return render(request, "portal/checkout_invoice.html", {
        "invoice": invoice,
        "customer": customer,
    })

@login_required
def portal_dismiss_code(request):
    """Marks code_shown=True so the login-code banner stops appearing."""
    customer = _require_customer(request)
    if customer and not customer.code_shown:
        customer.code_shown = True
        customer.save(update_fields=["code_shown"])
    return redirect("portal:home")

