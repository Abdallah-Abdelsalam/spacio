from django.contrib.auth.decorators import login_required
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.utils.translation import gettext_lazy as _
from .models import Room
from .forms import RoomForm
from apps.accounts.decorators import admin_required


@login_required
def room_list(request):
    rooms = Room.objects.all()
    return render(request, "rooms/list.html", {"rooms": rooms})


@login_required
def room_create(request):
    form = RoomForm(request.POST or None)
    if form.is_valid():
        form.save()
        messages.success(request, "Room created.")
        return redirect("rooms:list")
    return render(request, "rooms/form.html", {"form": form, "title": "New room"})


@login_required
@admin_required
def room_edit(request, pk):
    room = get_object_or_404(Room, pk=pk)
    form = RoomForm(request.POST or None, instance=room)
    if form.is_valid():
        form.save()
        messages.success(request, "Room updated.")
        return redirect("rooms:list")
    return render(request, "rooms/form.html", {"form": form, "title": f"Edit {room.name}"})


@login_required
@admin_required
def room_delete(request, pk):
    from django.db.models import ProtectedError
    from apps.customers.requests_models import RecurringBooking
    from apps.reservations.models import Reservation
    from apps.attendance.models import AttendanceSession

    room = get_object_or_404(Room, pk=pk)

    # Collect references that would block a hard delete.
    active_sessions = AttendanceSession.objects.filter(
        room=room, status=AttendanceSession.Status.ACTIVE
    ).count()
    pending_reservations = Reservation.objects.filter(
        room=room, status=Reservation.Status.PENDING
    ).count()
    active_recurring = RecurringBooking.objects.filter(
        room=room, status=RecurringBooking.Status.ACTIVE
    ).count()

    has_active_references = active_sessions or pending_reservations or active_recurring

    if request.method == "POST":
        action = request.POST.get("action", "delete")

        if action == "archive":
            room.is_active = False
            room.save(update_fields=["is_active", "updated_at"])
            messages.success(
                request,
                _("Room archived. Existing bookings and invoices are preserved."),
            )
            return redirect("rooms:list")

        if action == "delete":
            if room.is_occupied:
                messages.error(request, _("Cannot delete an occupied room. Check out the customer first."))
                return redirect("rooms:delete", pk=pk)
            if has_active_references:
                messages.error(
                    request,
                    _("This room still has active bookings. Archive it instead, or resolve the bookings first."),
                )
                return redirect("rooms:delete", pk=pk)

            try:
                room.delete()
                messages.success(request, _("Room deleted."))
            except ProtectedError:
                messages.error(
                    request,
                    _("This room is referenced by past invoices or sessions. It can't be deleted. Archive it instead."),
                )
            return redirect("rooms:list")

    # GET: show confirmation page with context about what blocks deletion.
    context = {
        "room": room,
        "active_sessions": active_sessions,
        "pending_reservations": pending_reservations,
        "active_recurring": active_recurring,
        "has_active_references": has_active_references,
    }
    return render(request, "rooms/confirm_delete.html", context)

@login_required
@admin_required
def room_toggle_active(request, pk):
    """Toggle a room's is_active flag (Archive / Restore)."""
    room = get_object_or_404(Room, pk=pk)
    if request.method == "POST":
        if room.is_active:
            if room.is_occupied:
                messages.error(request, _("Cannot archive an occupied room. Check out the customer first."))
                return redirect("rooms:list")
            room.is_active = False
            messages.success(request, _("Room archived."))
        else:
            room.is_active = True
            messages.success(request, _("Room restored."))
        room.save(update_fields=["is_active", "updated_at"])
    return redirect("rooms:list")
