from django.core.exceptions import ValidationError
from django.db import models
from apps.customers.models import Customer
from apps.rooms.models import Room


class Reservation(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        CONVERTED = "converted", "Converted to session"
        CANCELLED = "cancelled", "Cancelled"

    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="reservations")
    room = models.ForeignKey(Room, on_delete=models.PROTECT, related_name="reservations")
    reserved_for = models.DateTimeField()
    expected_duration_minutes = models.PositiveIntegerField(default=60)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["reserved_for"]

    def clean(self):
        if self.status != self.Status.PENDING:
            return
        from datetime import timedelta
        start = self.reserved_for
        end = start + timedelta(minutes=self.expected_duration_minutes)
        qs = Reservation.objects.filter(
            room=self.room, status=self.Status.PENDING,
            reserved_for__lt=end,
        ).exclude(pk=self.pk)
        for r in qs:
            if start < r.reserved_for + timedelta(minutes=r.expected_duration_minutes):
                raise ValidationError("Reservation overlaps an existing reservation for this room.")

    def __str__(self) -> str:
        return f"{self.customer} – {self.room} @ {self.reserved_for:%Y-%m-%d %H:%M}"
