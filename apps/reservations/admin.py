from django.contrib import admin
from .models import Reservation


@admin.register(Reservation)
class ReservationAdmin(admin.ModelAdmin):
    list_display = ("customer", "room", "reserved_for", "expected_duration_minutes", "status")
    list_filter = ("status",)
