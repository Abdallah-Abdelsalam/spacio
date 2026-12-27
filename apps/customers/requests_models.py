from django.db import models
from django.utils import timezone
from apps.rooms.models import Room


class RecurringBooking(models.Model):
    """
    A group of RoomRequests that repeats on a schedule.

    Each occurrence is a separate RoomRequest (so the admin can approve
    day-by-day if needed). This model stores the pattern and links the group.
    """
    class Pattern(models.TextChoices):
        DAILY = "daily", "Every day"
        WEEKDAYS = "weekdays", "Weekdays only (Sun–Thu)"
        WEEKLY = "weekly", "Weekly on selected days"

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        CANCELLED = "cancelled", "Cancelled"

    customer = models.ForeignKey(
        "customers.Customer",
        on_delete=models.CASCADE,
        related_name="recurring_bookings",
    )
    room = models.ForeignKey(
        Room,
        on_delete=models.PROTECT,
        related_name="recurring_bookings",
    )
    pattern = models.CharField(
        max_length=10,
        choices=Pattern.choices,
        default=Pattern.DAILY,
    )
    weekdays = models.CharField(
        max_length=20,
        blank=True,
        help_text="Comma-separated weekday numbers 0-6 (Mon=0). Used for WEEKLY.",
    )

    time_of_day = models.TimeField()
    duration_minutes = models.PositiveIntegerField(default=60)

    # Custom pricing for this recurring group — overrides the room's default
    # first-hour and additional-hour prices when sessions are created.
    first_hour_price = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True,
        help_text="Overrides the room's first-hour price for this recurring group.",
    )
    additional_hour_price = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True,
        help_text="Overrides the room's additional-hour price for this recurring group.",
    )

    start_date = models.DateField()
    end_date = models.DateField()

    skip_fridays = models.BooleanField(default=True)
    skip_weekends = models.BooleanField(default=False)

    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.ACTIVE,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.customer} · {self.room} · {self.pattern} @ {self.time_of_day}"


class RoomRequest(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending approval"
        APPROVED = "approved", "Approved – checked in"
        REJECTED = "rejected", "Rejected"
        CANCELLED = "cancelled", "Cancelled by customer"

    customer = models.ForeignKey(
        "customers.Customer",
        on_delete=models.CASCADE,
        related_name="room_requests",
    )
    room = models.ForeignKey(
        Room,
        on_delete=models.PROTECT,
        related_name="room_requests",
    )
    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.PENDING,
    )
    note = models.CharField(max_length=200, blank=True)

    # Slot booking — the exact time the customer wants to occupy the room.
    requested_start = models.DateTimeField(null=True, blank=True)
    duration_minutes = models.PositiveIntegerField(default=60)

    admin_note = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    session = models.OneToOneField(
        "attendance.AttendanceSession",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="room_request",
    )
    recurring = models.ForeignKey(
        RecurringBooking,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="occurrences",
    )

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            # A customer can only have one pending *single-slot* request at a time.
            # Recurring bookings (rows with `recurring` set) are exempt — they
            # generate many pending rows in one go.
            models.UniqueConstraint(
                fields=["customer"],
                condition=models.Q(status="pending", recurring__isnull=True),
                name="uniq_pending_single_request_per_customer",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.customer} → {self.room} [{self.status}]"

    def approve(self, actor=None):
        """
        Approve the request and check the customer in.

        - If `requested_start` is set, the session's check_in is anchored at that slot.
        - If this request belongs to a RecurringBooking with custom prices, those
          prices are snapshotted into the session (and thus the invoice).
        """
        from django.db import transaction
        from django.utils import timezone as tz
        from apps.attendance.services import check_in_customer

        with transaction.atomic():
            self.refresh_from_db()
            if self.status != self.Status.PENDING:
                raise ValueError("Request is not pending.")

            start = self.requested_start or tz.now()

            # Custom pricing from the parent recurring group (if any)
            fh_rate = None
            ah_rate = None
            if self.recurring_id:
                rec = self.recurring
                fh_rate = rec.first_hour_price
                ah_rate = rec.additional_hour_price

            from apps.attendance.services import schedule_session_for_request
            session = schedule_session_for_request(
                self.customer,
                self.room_id,
                start_at=start,
                first_hour_rate=fh_rate,
                additional_hour_rate=ah_rate,
                duration_minutes=self.duration_minutes or 60,
            )

            self.status = self.Status.APPROVED
            self.session = session
            self.resolved_at = tz.now()
            self.save(update_fields=["status", "session", "resolved_at"])
            return session

    def reject(self, reason: str = ""):
        if self.status != self.Status.PENDING:
            raise ValueError("Request is not pending.")
        self.status = self.Status.REJECTED
        self.admin_note = reason[:200]
        self.resolved_at = timezone.now()
        self.save(update_fields=["status", "admin_note", "resolved_at"])
