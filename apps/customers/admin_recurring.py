"""
Admin-only recurring booking creation.

Admins pick a customer, room, pattern, date range, and custom prices.
Occurrences are created as pending RoomRequests that the admin can then
approve individually or all at once from the existing admin page.
"""
from datetime import datetime, time as dtime

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required, user_passes_test
from django.db import transaction
from django.shortcuts import render, redirect
from django.utils.translation import gettext_lazy as _

from apps.rooms.models import Room

from .models import Customer
from .requests_models import RecurringBooking, RoomRequest
from .recurring_forms import RecurringBookingForm
from .recurring import generate_occurrences, validate_occurrences_for_room


def _staff(user):
    return user.is_authenticated and (user.is_staff or user.is_superuser)


class AdminRecurringForm(RecurringBookingForm):
    customer = forms.ModelChoiceField(
        queryset=Customer.objects.order_by("full_name"),
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    room = forms.ModelChoiceField(
        queryset=Room.objects.filter(is_active=True).order_by("name"),
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    first_hour_price = forms.DecimalField(
        label=_("First-hour price override"),
        max_digits=10, decimal_places=2, required=False,
        widget=forms.NumberInput(attrs={"class": "form-control", "step": "0.01"}),
    )
    additional_hour_price = forms.DecimalField(
        label=_("Additional-hour price override"),
        max_digits=10, decimal_places=2, required=False,
        widget=forms.NumberInput(attrs={"class": "form-control", "step": "0.01"}),
    )


@login_required
@user_passes_test(_staff)
def admin_recurring_new(request):
    form = AdminRecurringForm(request.POST or None)

    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        customer = data["customer"]
        room = data["room"]
        weekdays_csv = ",".join(data.get("weekdays") or [])

        occurrences = generate_occurrences(
            time_of_day=data["time_of_day"],
            pattern=data["pattern"],
            weekdays_csv=weekdays_csv,
            start_date=data["start_date"],
            end_date=data["end_date"],
            skip_fridays=data["skip_fridays"],
            skip_weekends=data["skip_weekends"],
        )

        if not occurrences:
            form.add_error(None, _("The schedule generated zero occurrences."))
        else:
            result = validate_occurrences_for_room(
                occurrences, int(data["duration_minutes"]), room.pk
            )

            if result["conflicts"]:
                for c in result["conflicts"][:20]:
                    form.add_error(None, _(
                        "Conflict on %(when)s — %(reason)s"
                    ) % {"when": c["when"].strftime("%Y-%m-%d %H:%M"), "reason": c["reason"]})
            else:
                with transaction.atomic():
                    rec = RecurringBooking.objects.create(
                        customer=customer,
                        room=room,
                        pattern=data["pattern"],
                        weekdays=weekdays_csv,
                        time_of_day=data["time_of_day"],
                        duration_minutes=int(data["duration_minutes"]),
                        first_hour_price=data["first_hour_price"],
                        additional_hour_price=data["additional_hour_price"],
                        start_date=data["start_date"],
                        end_date=data["end_date"],
                        skip_fridays=data["skip_fridays"],
                        skip_weekends=data["skip_weekends"],
                    )
                    for dt in result["ok"]:
                        RoomRequest.objects.create(
                            customer=customer,
                            room=room,
                            requested_start=dt,
                            duration_minutes=rec.duration_minutes,
                            recurring=rec,
                        )
                messages.success(
                    request,
                    _("Created recurring booking with %(n)s occurrences for %(c)s.") % {
                        "n": len(result["ok"]), "c": customer.full_name,
                    },
                )
                return redirect("customers:requests")

    return render(request, "customers/recurring_new.html", {"form": form})
