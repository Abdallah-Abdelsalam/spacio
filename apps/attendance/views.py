from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.utils.translation import gettext_lazy as _

from apps.customers.models import Customer
from apps.rooms.models import Room
from apps.billing.services import live_estimate
from .models import AttendanceSession
from .services import check_in_customer, check_out_session, CheckInError, CheckOutError


@login_required
def session_list(request):
    qs = AttendanceSession.objects.select_related("customer", "room").all()
    return render(request, "sessions/list.html", {"sessions": qs})


@login_required
def active_sessions(request):
    # Activate any SCHEDULED sessions whose start time has arrived.
    from .services import activate_due_sessions
    activate_due_sessions()

    sessions = (
        AttendanceSession.objects
        .filter(status=AttendanceSession.Status.ACTIVE)
        .select_related("customer", "room")
    )

    # ---- search: name / phone / room / reference ----
    q = (request.GET.get("q") or "").strip()
    if q:
        from django.db.models import Q
        sessions = sessions.filter(
            Q(customer__full_name__icontains=q)
            | Q(customer__phone__icontains=q)
            | Q(reference__icontains=q)
            | Q(room__name__icontains=q)
        )

    for s in sessions:
        est = live_estimate(s.first_hour_rate, s.additional_hour_rate, s.check_in)
        s.estimated_total = est.total
        s.elapsed_minutes = s.elapsed_minutes()
    return render(request, "sessions/active.html", {"sessions": sessions, "q": q})

@login_required
def check_in_view(request):
    """
    Walk-in / member check-in form.

    Rooms shown in the dropdown are only those with **free capacity right now**,
    and each option displays the current occupancy (`2/6 occupied`) so the
    admin can see at a glance how full the room is.
    """
    from django.utils import timezone as tz
    from .services import room_occupancy_at

    if request.method == "POST":
        customer_id = request.POST.get("customer_id")
        room_id = request.POST.get("room_id")
        try:
            customer = Customer.objects.get(pk=customer_id)
            session = check_in_customer(customer, int(room_id))
        except (Customer.DoesNotExist, ValueError, CheckInError) as e:
            messages.error(request, str(e))
        else:
            from .services import room_occupancy_at
            from django.utils import timezone as tz
            occ_after = room_occupancy_at(session.room, tz.now())
            messages.success(
                request,
                _("Checked in %(name)s → session %(ref)s. Room: %(occ)s/%(cap)s occupied.") % {
                    "name": customer.full_name,
                    "ref": session.reference,
                    "occ": occ_after,
                    "cap": session.room.capacity,
                },
            )
            return redirect("attendance:active")

    now = tz.now()
    rooms_qs = Room.objects.filter(is_active=True).order_by("name")
    rooms = []
    for room in rooms_qs:
        occupancy = room_occupancy_at(room, now)
        free = room.capacity - occupancy
        if free > 0:
            rooms.append({
                "id": room.pk,
                "name": room.name,
                "first_hour_price": room.first_hour_price,
                "additional_hour_price": room.additional_hour_price,
                "occupancy": occupancy,
                "capacity": room.capacity,
                "free": free,
            })

    return render(request, "sessions/check_in.html", {
        "customers": Customer.objects.order_by("full_name"),
        "rooms": rooms,
    })


@login_required
def check_out_view(request, session_id):
    if request.method == "POST":
        try:
            session = check_out_session(session_id)
        except CheckOutError as e:
            messages.error(request, str(e))
            return redirect("attendance:active")
        messages.success(request, _("Checked out. Invoice generated."))
        return redirect("billing:detail", pk=session.invoice.pk)

    session = get_object_or_404(AttendanceSession, pk=session_id)
    est = live_estimate(session.first_hour_rate, session.additional_hour_rate, session.check_in)
    return render(request, "sessions/check_out_confirm.html", {
        "session": session,
        "estimate": est,
    })


@login_required
def estimate_api(request, session_id):
    session = get_object_or_404(AttendanceSession, pk=session_id)
    if session.status != AttendanceSession.Status.ACTIVE:
        return JsonResponse({"error": "Session not active"}, status=400)
    est = live_estimate(session.first_hour_rate, session.additional_hour_rate, session.check_in)
    return JsonResponse({
        "minutes": session.elapsed_minutes(),
        "total": str(est.total),
        "billable_hours": est.billable_hours,
        "check_in": session.check_in.isoformat(),
    })
