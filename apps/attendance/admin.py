from django.contrib import admin
from .models import AttendanceSession


@admin.register(AttendanceSession)
class AttendanceSessionAdmin(admin.ModelAdmin):
    list_display = ("reference", "customer", "room", "check_in", "check_out", "status", "total_amount")
    list_filter = ("status",)
