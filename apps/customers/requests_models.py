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
    duration_minutes = models.PositiveIntegerField(default=60, null=True, blank=True)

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
    duration_minutes = models.PositiveIntegerField(default=60, null=True, blank=True)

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
        Approve the request and check the customer in as a SCHEDULED session
        anchored at the requested_start time.

        - If `requested_start` is set, the session's check_in is that timestamp
          (future-anchored). The room is only marked occupied when the slot
          actually begins (via `activate_due_sessions()`).
        - If `requested_start` is not set, the session is created for `now`
          (walk-in style — room is marked occupied immediately).
        - Custom pricing from the parent recurring group (if any) overrides
          the room's current prices.
        """
        from django.db import transaction
        from django.utils import timezone as tz
        from apps.attendance.services import (
            schedule_session_for_request,
            check_in_customer,
        )

        with transaction.atomic():
            self.refresh_from_db()
            if self.status != self.Status.PENDING:
                raise ValueError("Request is not pending.")

            # Custom pricing from the parent recurring group (if any)
            fh_rate = None
            ah_rate = None
            if self.recurring_id:
                rec = self.recurring
                fh_rate = rec.first_hour_price
                ah_rate = rec.additional_hour_price

            if self.requested_start:
                # Scheduled slot → SCHEDULED session at requested_start
                session = schedule_session_for_request(
                    self.customer,
                    self.room_id,
                    start_at=self.requested_start,
                    duration_minutes=self.duration_minutes or 60,
                    first_hour_rate=fh_rate,
                    additional_hour_rate=ah_rate,
                    exclude_request_id=self.pk,
                )
            else:
                # No requested time — treat as walk-in (active now)
                session = check_in_customer(
                    self.customer,
                    self.room_id,
                    start_at=tz.now(),
                    first_hour_rate=fh_rate,
                    additional_hour_rate=ah_rate,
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

    def approve_immediate(self):
        """Approve without scheduling — timer starts NOW at approval time.
        Billing still uses real elapsed minutes at checkout."""
        from apps.attendance.services import check_in_customer, CheckInError
        from django.db import transaction

        with transaction.atomic():
            if self.status != self.Status.PENDING:
                raise CheckInError("Request is not pending.")
            if not self.room_id:
                raise CheckInError("No room assigned.")

            session = check_in_customer(self.customer, self.room_id)

            # Try to link session → request; skip if the FK name differs
            if hasattr(self, "session"):
                self.session = session
                self.status = self.Status.APPROVED
                self.save(update_fields=["session", "status"])
            else:
                self.status = self.Status.APPROVED
                self.save(update_fields=["status"])
            return session
