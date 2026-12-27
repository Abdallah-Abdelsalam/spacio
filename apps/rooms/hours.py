"""
Working-hours rules for Spacio.

Regular days (Sat–Thu): 09:00 → 01:00 next day
Friday:                 14:00 → 01:00 next day

Internally we use "hour 0-25" notation where hours > 24 mean "next day".
So Friday 14:00 → Saturday 01:00 becomes "14 → 25".
"""
from __future__ import annotations
from datetime import datetime, date, time, timedelta, timezone as dt_timezone

from django.conf import settings


def open_hour_for(d: date) -> int:
    """Friday opens later (14:00); every other day opens at 09:00."""
    return (
        settings.SPACIO_FRIDAY_OPEN_HOUR
        if d.weekday() == 4  # Monday=0 ... Friday=4
        else settings.SPACIO_OPEN_HOUR
    )


def close_hour_for(d: date) -> int:
    """Always closes at hour 25 = 01:00 next day."""
    return settings.SPACIO_CLOSE_HOUR


def slot_span_bounds(start: datetime, duration_minutes: int) -> tuple[datetime, datetime]:
    return start, start + timedelta(minutes=duration_minutes)


def slot_fits_working_hours(start: datetime, duration_minutes: int) -> bool:
    """
    Return True if [start, start + duration] fits inside the working-hours
    window of the day `start` belongs to. The window may wrap past midnight.
    """
    d = start.date()
    open_hour = open_hour_for(d)
    close_hour = close_hour_for(d)

    # Build local datetimes representing the open and close boundaries.
    tz = start.tzinfo
    open_dt = datetime.combine(d, time(0, 0), tzinfo=tz) + timedelta(hours=open_hour)
    close_dt = datetime.combine(d, time(0, 0), tzinfo=tz) + timedelta(hours=close_hour)

    end = start + timedelta(minutes=duration_minutes)
    return start >= open_dt and end <= close_dt


def overlaps(a_start: datetime, a_duration_min: int,
             b_start: datetime, b_duration_min: int) -> bool:
    """Return True if the two [start, end) ranges overlap."""
    a_end = a_start + timedelta(minutes=a_duration_min)
    b_end = b_start + timedelta(minutes=b_duration_min)
    return a_start < b_end and b_start < a_end
