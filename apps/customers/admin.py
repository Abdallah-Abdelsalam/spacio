from django.contrib import admin

from .models import Customer
from .requests_models import RecurringBooking, RoomRequest


@admin.register(Customer)
class CustomerAdmin(admin.ModelAdmin):
    list_display = ("full_name", "phone", "email", "is_walk_in", "user", "created_at")
    search_fields = ("full_name", "phone")
    list_filter = ("is_walk_in",)


class RoomRequestInline(admin.TabularInline):
    """Show the individual RoomRequest occurrences of a RecurringBooking inline."""
    model = RoomRequest
    fk_name = "recurring"
    extra = 0
    fields = ("requested_start", "duration_minutes", "status", "session")
    readonly_fields = ("requested_start", "duration_minutes", "status", "session")
    show_change_link = True
    can_delete = False
    max_num = 0

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(RoomRequest)
class RoomRequestAdmin(admin.ModelAdmin):
    list_display = (
        "customer", "room", "status",
        "requested_start", "duration_minutes",
        "recurring", "created_at",
    )
    list_filter = ("status", "room")
    search_fields = ("customer__full_name", "customer__phone")
    date_hierarchy = "requested_start"
    fieldsets = (
        ("Request", {
            "fields": ("customer", "room", "status", "note"),
        }),
        ("Time slot", {
            "fields": ("requested_start", "duration_minutes", "recurring"),
        }),
        ("Resolution", {
            "fields": ("admin_note", "session", "resolved_at", "created_at"),
        }),
    )
    readonly_fields = ("created_at", "resolved_at")


@admin.register(RecurringBooking)
class RecurringBookingAdmin(admin.ModelAdmin):
    list_display = (
        "customer", "room", "pattern", "time_of_day",
        "duration_minutes", "start_date", "end_date",
        "first_hour_price", "additional_hour_price",
        "status", "occurrence_count", "created_at",
    )
    list_filter = ("status", "pattern", "room")
    search_fields = ("customer__full_name", "customer__phone", "room__name")
    date_hierarchy = "start_date"
    readonly_fields = ("created_at",)
    inlines = [RoomRequestInline]

    fieldsets = (
        ("Customer & Room", {
            "fields": ("customer", "room"),
        }),
        ("Schedule", {
            "fields": (
                "pattern", "weekdays", "time_of_day", "duration_minutes",
                "start_date", "end_date", "skip_fridays", "skip_weekends",
            ),
        }),
        ("Custom pricing (optional)", {
            "fields": ("first_hour_price", "additional_hour_price"),
        }),
        ("Status", {
            "fields": ("status", "created_at"),
        }),
    )

    @admin.display(description="Occurrences")
    def occurrence_count(self, obj):
        total = obj.occurrences.count()
        pending = obj.occurrences.filter(status="pending").count()
        approved = obj.occurrences.filter(status="approved").count()
        return f"{total} ({pending} pending, {approved} approved)"
