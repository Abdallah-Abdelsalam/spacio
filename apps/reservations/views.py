from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from .models import Reservation
from .forms import ReservationForm
from django.utils.translation import gettext_lazy as _
from apps.accounts.decorators import admin_required


@login_required
def reservation_list(request):
    qs = Reservation.objects.select_related("customer", "room")
    return render(request, "reservations/list.html", {"reservations": qs})


@login_required
@admin_required
def reservation_create(request):
    form = ReservationForm(request.POST or None)
    if form.is_valid():
        try:
            form.save()
            messages.success(request, "Reservation created.")
            return redirect("reservations:list")
        except ValidationError as e:
            form.add_error(None, e)
    return render(request, "reservations/form.html", {"form": form, "title": "New reservation"})


@login_required
@admin_required
def reservation_edit(request, pk):
    r = get_object_or_404(Reservation, pk=pk)
    form = ReservationForm(request.POST or None, instance=r)
    if form.is_valid():
        try:
            form.save()
            messages.success(request, "Reservation updated.")
            return redirect("reservations:list")
        except ValidationError as e:
            form.add_error(None, e)
    return render(request, "reservations/form.html", {"form": form, "title": "Edit reservation"})


@login_required
@admin_required
def reservation_cancel(request, pk):
    r = get_object_or_404(Reservation, pk=pk)
    if request.method == "POST":
        r.status = Reservation.Status.CANCELLED
        r.save(update_fields=["status"])
        messages.success(request, "Reservation cancelled.")
        return redirect("reservations:list")
    return render(request, "reservations/confirm_cancel.html", {"reservation": r})


@login_required
def reservation_check_in(request, pk):
    r = get_object_or_404(Reservation, pk=pk)
    from apps.attendance.services import check_in_customer, CheckInError, room_occupancy_at
    from django.utils import timezone as tz

    if r.status != Reservation.Status.PENDING:
        messages.error(request, _("Reservation is not pending."))
        return redirect("reservations:list")

    # Pre-check capacity so the admin gets a clear message.
    occupancy = room_occupancy_at(r.room, tz.now())
    if occupancy >= r.room.capacity:
        messages.error(
            request,
            _("Room is fully occupied right now (%(n)s/%(cap)s seats in use).") % {
                "n": occupancy, "cap": r.room.capacity,
            },
        )
        return redirect("reservations:list")

    try:
        session = check_in_customer(r.customer, r.room_id)
    except CheckInError as e:
        messages.error(request, str(e))
        return redirect("reservations:list")

    r.status = Reservation.Status.CONVERTED
    r.save(update_fields=["status"])
    messages.success(
        request,
        _("Reservation converted to session %(ref)s.") % {"ref": session.reference},
    )
    return redirect("attendance:active")
