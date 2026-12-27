from decimal import Decimal
from django.core.validators import MinValueValidator
from django.db import models


class Room(models.Model):
    name = models.CharField(max_length=80, unique=True)
    description = models.TextField(blank=True)
    capacity = models.PositiveIntegerField(default=1, validators=[MinValueValidator(1)])
    is_active = models.BooleanField(default=True)
    is_occupied = models.BooleanField(default=False)
    first_hour_price = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("100.00"))
    additional_hour_price = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("60.00"))
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        indexes = [models.Index(fields=["is_active", "is_occupied"])]

    def __str__(self) -> str:
        return self.name
