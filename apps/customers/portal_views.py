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

    return render(request, "portal/home.html", {
        "customer": customer,
        "active": active,
        "pending_request": pending,
        "history": history,
    })


# ---------- Room requests ----------

@login_required
def portal_rooms(request):
    from apps.rooms.hours import open_hour_for, close_hour_for
    from apps.attendance.services import slot_is_available
    from django.utils import timezone as tz
    from datetime import datetime, timedelta

    customer = _require_customer(request)
    if not customer:
        return redirect("portal:login")

    if customer.active_session() or customer.room_requests.filter(
        status=RoomRequest.Status.PENDING
    ).exists():
        messages.info(request, _("You already have an active or pending room."))
        return redirect("portal:home")

    rooms = Room.objects.filter(is_active=True, is_occupied=False).order_by("name")

    # For each room, build a list of 30-minute slots for today + tomorrow,
    # filtered by working hours and by what's already booked.
    now = tz.now()
    today = now.date()
    candidate_days = [today, today + timedelta(days=1)]

    slots_by_room = {}
    for room in rooms:
        available = []
        for day in candidate_days:
            open_hour = open_hour_for(day)
            close_hour = close_hour_for(day)
            open_dt = tz.make_aware(
                datetime.combine(day, datetime.min.time())
            ) + timedelta(hours=open_hour)
            close_dt = tz.make_aware(
                datetime.combine(day, datetime.min.time())
            ) + timedelta(hours=close_hour)

            cursor = open_dt
            while cursor + timedelta(minutes=30) <= close_dt:
                if cursor >= now and slot_is_available(room.pk, cursor, 30):
                    available.append({
                        "iso": cursor.isoformat(),
                        "label": cursor.strftime("%a %H:%M"),
                    })
                cursor += timedelta(minutes=30)
        slots_by_room[room.pk] = available

    return render(request, "portal/rooms.html", {
        "rooms": rooms,
        "slots_by_room": slots_by_room,
    })


@login_required
def portal_request_room(request, room_id):
    from apps.rooms.hours import slot_fits_working_hours
    from apps.attendance.services import slot_is_available
    from datetime import datetime
    from django.utils import timezone as tz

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

    # Parse the requested slot: start ISO datetime + duration minutes
    from django.utils import timezone as tz
    start_raw = request.POST.get("requested_start", "").strip()
    if start_raw:
        try:
            start_dt = datetime.fromisoformat(start_raw)
            if tz.is_naive(start_dt):
                start_dt = tz.make_aware(start_dt)
        except (ValueError, TypeError):
            messages.error(request, _("Please pick a valid start time."))
            return redirect("portal:rooms")
    else:
        start_dt = tz.now()

    try:
        duration = int(request.POST.get("duration_minutes", "60"))
        if duration < 30 or duration > 12 * 60:
            raise ValueError
    except (ValueError, TypeError):
        messages.error(request, _("Please pick a valid duration."))
        return redirect("portal:rooms")

    # Working hours check
    if not slot_fits_working_hours(start_dt, duration):
        messages.error(request, _("That time is outside our working hours."))
        return redirect("portal:rooms")

    # Overlap check
    if not slot_is_available(room.pk, start_dt, duration):
        messages.error(request, _("That time slot is already booked. Please pick another."))
        return redirect("portal:rooms")

    RoomRequest.objects.create(
        customer=customer,
        room=room,
        requested_start=start_dt,
        duration_minutes=duration,
    )
    messages.success(
        request,
        _("Slot request sent. The admin will confirm it shortly."),
    )
    return redirect("portal:home")

    if customer.room_requests.filter(status=RoomRequest.Status.PENDING).exists():
        messages.error(request, _("You already have a pending request."))
        return redirect("portal:home")

    RoomRequest.objects.create(customer=customer, room=room)
    messages.success(
        request,
        _("Request sent to the admin. Wait for approval — the timer will start once approved."),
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

