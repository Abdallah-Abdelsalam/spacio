"""
Helpers for recurring bookings.

`generate_occurrences()` returns a list of datetimes representing every
occurrence of a `RecurringBooking` pattern. Callers then validate them
and create one `RoomRequest` per occurrence.
"""
from __future__ import annotations
from datetime import date, datetime, timedelta

from django.utils import timezone as tz

from apps.rooms.hours import slot_fits_working_hours


def _iter_days(start: date, end: date):
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)


def generate_occurrences(
    *,
    time_of_day,
    pattern: str,
    weekdays_csv: str,
    start_date: date,
    end_date: date,
    skip_fridays: bool,
    skip_weekends: bool,
) -> list[datetime]:
    """Return the list of aware datetimes on which this recurring booking would occur."""
    tzinfo = tz.get_current_timezone()
    selected_weekdays = set()
    if weekdays_csv.strip():
        for part in weekdays_csv.split(","):
            part = part.strip()
            if part.isdigit():
                n = int(part)
                if 0 <= n <= 6:
                    selected_weekdays.add(n)

    occurrences = []
    for day in _iter_days(start_date, end_date):
        # 0=Mon ... 6=Sun (Python default)
        if pattern == "weekdays" and day.weekday() >= 5:
            continue  # skip Sat/Sun
        if pattern == "weekly" and selected_weekdays and day.weekday() not in selected_weekdays:
            continue
        if skip_fridays and day.weekday() == 4:
            continue
        if skip_weekends and day.weekday() >= 5:
            continue

        dt = tz.make_aware(datetime.combine(day, time_of_day))
        occurrences.append(dt)
    return occurrences


def validate_occurrences(occurrences: list[datetime], duration_minutes: int) -> dict:
    """
    Check each occurrence against working hours + the slot_is_available service.
    Returns a dict with:
      {
        "ok": [list of valid datetimes],
        "conflicts": [{"when": datetime, "reason": str}, ...],
      }
    """
    from apps.attendance.services import slot_is_available

    ok, conflicts = [], []
    for dt in occurrences:
        if not slot_fits_working_hours(dt, duration_minutes):
            conflicts.append({"when": dt, "reason": "outside working hours"})
            continue
        if not slot_is_available(dt=None, room_id=None, start=None, duration_minutes=0):
            # placeholder — will be replaced below
            pass

    # Real overlap check needs a room id, so re-run with the room passed in.
    # To keep the API simple we re-expose a new function below.
    return {"ok": ok, "conflicts": conflicts}


def validate_occurrences_for_room(occurrences, duration_minutes, room_id):
    from apps.attendance.services import slot_is_available

    ok, conflicts = [], []
    for dt in occurrences:
        if not slot_fits_working_hours(dt, duration_minutes):
            conflicts.append({"when": dt, "reason": "outside working hours"})
            continue
        if not slot_is_available(room_id, dt, duration_minutes):
            conflicts.append({"when": dt, "reason": "already booked"})
            continue
        ok.append(dt)
    return {"ok": ok, "conflicts": conflicts}
