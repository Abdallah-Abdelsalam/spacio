from decimal import Decimal
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone
from apps.customers.models import Customer
from apps.rooms.models import Room


class AttendanceSession(models.Model):
    class Status(models.TextChoices):
        SCHEDULED = "scheduled", "Scheduled (reserved, not started)"
        ACTIVE = "active", "Active"
        CLOSED = "closed", "Closed"

    reference = models.CharField(max_length=20, unique=True, editable=False)
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="sessions")
    room = models.ForeignKey(Room, on_delete=models.PROTECT, related_name="sessions")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)

    check_in = models.DateTimeField(default=timezone.now)
    check_out = models.DateTimeField(null=True, blank=True)
    duration_minutes = models.PositiveIntegerField(null=True, blank=True)

    first_hour_rate = models.DecimalField(max_digits=10, decimal_places=2)
    additional_hour_rate = models.DecimalField(max_digits=10, decimal_places=2)

    first_hour_charge = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))
    additional_charge = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))
    total_amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))
    billable_hours = models.PositiveIntegerField(default=0)

    # If this session is billed against a customer subscription, this links to
    # the subscription that covered it. Null = normal per-session billing.
    subscription = models.ForeignKey(
        "billing.CustomerSubscription",
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name="sessions",
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-check_in"]
        indexes = [
            models.Index(fields=["status", "room"]),
            models.Index(fields=["status", "customer"]),
        ]
        constraints = [
            # A customer can only have one *live* active session at a time —
            # i.e. one whose check_in is already in the past. Future-anchored
            # sessions (from scheduled slots) are allowed to stack up.
            # This is enforced in services.py, not as a DB constraint, because
            # SQLite/Postgres partial unique indexes can't compare to NOW().
        ]

    def __str__(self) -> str:
        return f"{self.reference} – {self.customer} in {self.room}"

    def save(self, *args, **kwargs):
        if not self.reference:
            self.reference = self._generate_reference()
        # Guard against accidental NULL check_in — fall back to now.
        if self.check_in is None:
            self.check_in = timezone.now()
        super().save(*args, **kwargs)

    @staticmethod
    def _generate_reference() -> str:
        from django.utils.crypto import get_random_string
        while True:
            ref = f"SES-{get_random_string(8).upper()}"
            if not AttendanceSession.objects.filter(reference=ref).exists():
                return ref

    def clean(self):
        if self.status == self.Status.ACTIVE:
            clash = AttendanceSession.objects.filter(
                room=self.room, status=self.Status.ACTIVE
            ).exclude(pk=self.pk).exists()
            if clash:
                raise ValidationError("This room already has an active session.")

    def elapsed_minutes(self) -> int:
        end = self.check_out or timezone.now()
        return max(0, int((end - self.check_in).total_seconds() // 60))
