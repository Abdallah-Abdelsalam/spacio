"""
Central billing engine.

The single source of truth for pricing. Do not duplicate this logic anywhere.
"""
from __future__ import annotations
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from django.utils import timezone


@dataclass(frozen=True)
class SessionCost:
    billable_hours: int
    first_hour_charge: Decimal
    additional_charge: Decimal
    total: Decimal


def _ceil_hours(duration_minutes: int) -> int:
    """Bill in whole hours with a 20-minute grace period per started hour.

    Rules:
      - 0 to 80 minutes  -> 1 hour  (60 min + 20 min grace)
      - 81 to 140 minutes -> 2 hours
      - 141 to 200 minutes -> 3 hours
      - etc.
    """
    if duration_minutes <= 0:
        return 1
    if duration_minutes <= 80:
        return 1
    return 1 + ((duration_minutes - 80 + 59) // 60)


def calculate_session_cost(
    first_hour_price: Decimal,
    additional_hour_price: Decimal,
    duration_minutes: int,
) -> SessionCost:
    hours = _ceil_hours(duration_minutes)
    first = first_hour_price.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    additional = Decimal("0.00")
    if hours > 1:
        additional = (additional_hour_price * (hours - 1)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return SessionCost(
        billable_hours=hours,
        first_hour_charge=first,
        additional_charge=additional,
        total=(first + additional).quantize(Decimal("0.01")),
    )


def live_estimate(first_hour_price, additional_hour_price, check_in):
    minutes = max(0, int((timezone.now() - check_in).total_seconds() // 60))
    return calculate_session_cost(first_hour_price, additional_hour_price, minutes)
