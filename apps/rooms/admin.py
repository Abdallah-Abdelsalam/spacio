from django.contrib import admin
from .models import Room


@admin.register(Room)
class RoomAdmin(admin.ModelAdmin):
    list_display = ("name", "capacity", "first_hour_price", "additional_hour_price", "is_active", "is_occupied")
    list_filter = ("is_active", "is_occupied")
