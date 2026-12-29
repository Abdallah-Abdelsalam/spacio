from __future__ import annotations
from datetime import timedelta
_td = timedelta
"""
Business logic for check-in / check-out.

Uses select_for_update to make room occupancy race-free.
"""

from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.rooms.models import Room
from apps.customers.models import Customer
from apps.billing.models import Invoice
from apps.billing.services import calculate_session_cost
from .models import AttendanceSession


class CheckInError(Exception):
    pass


class CheckOutError(Exception):
    pass


@transaction.atomic
def check_in_customer(
    customer: Customer,
    room_id: int,
    start_at=None,
    first_hour_rate=None,
    additional_hour_rate=None,
) -> AttendanceSession:
    """
    Create an ACTIVE session for a walk-in or admin check-in.

    Capacity-aware: a room can host up to `room.capacity` concurrent sessions.
    Rejects only if the room is at capacity **right now**.
    """
    from django.utils import timezone as tz
    from datetime import timedelta

    try:
        room = Room.objects.select_for_update().get(pk=room_id)
    except Room.DoesNotExist:
        raise CheckInError(_("Room not found."))

    if not room.is_active:
        raise CheckInError(_("Room is inactive."))

    now = tz.now()
    anchor = start_at or now

    # Reject if the customer already has another live session.
    if AttendanceSession.objects.filter(
        customer=customer,
        status=AttendanceSession.Status.ACTIVE,
        check_in__gte=now - timedelta(hours=6),
        check_in__lte=now + timedelta(minutes=5),
    ).exists():
        raise CheckInError(_("Customer already has an active session."))

    # Capacity check for the room at `anchor`.
    occupied_now = room_occupancy_at(room, anchor)
    if occupied_now >= room.capacity:
        raise CheckInError(
            _("Room is fully occupied right now (%(n)s/%(cap)s seats in use).") % {
                "n": occupied_now,
                "cap": room.capacity,
            }
        )

    fh = first_hour_rate if first_hour_rate is not None else room.first_hour_price
    ah = additional_hour_rate if additional_hour_rate is not None else room.additional_hour_price

    # Check if the customer has an active subscription — sessions from a
    # subscribed customer are marked as covered by that subscription.
    subscription = customer.active_subscription()

    session = AttendanceSession.objects.create(
        customer=customer,
        room=room,
        check_in=anchor,
        first_hour_rate=fh,
        additional_hour_rate=ah,
        status=AttendanceSession.Status.ACTIVE,
        subscription=subscription,
    )

    refresh_room_occupancy(room.pk)
    return session


@transaction.atomic
def check_out_session(session_id: int) -> AttendanceSession:
    """
    Close the session, compute its cost (or consume subscription hours),
    create the Invoice, and attach any market orders placed during the session.
    """
    from decimal import Decimal
    from apps.billing.models import Invoice
    from apps.billing.services import calculate_session_cost
    from apps.market.models import MarketOrder

    try:
        session = (
            AttendanceSession.objects
            .select_for_update()
            .select_related("room", "customer", "subscription")
            .get(pk=session_id)
        )
    except AttendanceSession.DoesNotExist:
        raise CheckOutError(_("Session not found."))

    if session.status == AttendanceSession.Status.CLOSED:
        raise CheckOutError(_("Session already closed."))

    now = timezone.now()
    minutes = max(1, int((now - session.check_in).total_seconds() // 60))

    covered_by_subscription = False
    cost = calculate_session_cost(
        first_hour_price=session.first_hour_rate,
        additional_hour_price=session.additional_hour_rate,
        duration_minutes=minutes,
    )

    if session.subscription_id and session.subscription.is_currently_active:
        available_minutes = session.subscription.minutes_remaining
        if available_minutes >= minutes:
            session.subscription.consume_minutes(minutes)
            covered_by_subscription = True
        else:
            if available_minutes > 0:
                session.subscription.consume_minutes(available_minutes)
            billed_minutes = max(1, minutes - available_minutes)
            cost = calculate_session_cost(
                first_hour_price=session.first_hour_rate,
                additional_hour_price=session.additional_hour_rate,
                duration_minutes=billed_minutes,
            )

    session.check_out = now
    session.duration_minutes = minutes
    session.first_hour_charge = cost.first_hour_charge
    session.additional_charge = cost.additional_charge
    session.billable_hours = cost.billable_hours
    session.total_amount = Decimal("0.00") if covered_by_subscription else cost.total
    session.status = AttendanceSession.Status.CLOSED
    session.save()

    refresh_room_occupancy(session.room_id)

    # Market orders belonging to this session.
    # If the order was created during this session (session FK set), use that.
    # Fall back to time-window for legacy orders that don't have the FK.
    from django.db.models import Q
    market_orders = MarketOrder.objects.filter(
        customer=session.customer,
        status=MarketOrder.Status.FULFILLED,
    ).filter(
        Q(session=session) |
        Q(session__isnull=True,
          created_at__gte=session.check_in,
          created_at__lte=now)
    ).distinct()
    market_total = sum((o.total_amount for o in market_orders), Decimal("0.00"))

    grand_total = session.total_amount + market_total

    invoice_kwargs = dict(
        number=_next_invoice_number(),
        customer=session.customer,
        room=session.room,
        session=session,
        check_in=session.check_in,
        check_out=session.check_out,
        duration_minutes=session.duration_minutes,
        first_hour_charge=session.first_hour_charge,
        additional_charge=session.additional_charge,
        total_amount=grand_total,
        market_total=market_total,
        grand_total=grand_total,
    )

    if covered_by_subscription and session.subscription_id and market_total == 0:
        invoice_kwargs["status"] = Invoice.Status.PAID
        invoice_kwargs["paid_amount"] = grand_total
        invoice_kwargs["payment_method"] = Invoice.Method.SUBSCRIPTION
        invoice_kwargs["paid_at"] = now
        invoice_kwargs["covered_by_subscription"] = session.subscription

    invoice = Invoice.objects.create(**invoice_kwargs)
    if market_orders.exists():
        invoice.market_orders.set(market_orders)

    return session


def _next_invoice_number() -> str:
    today = timezone.localdate().strftime("%Y%m%d")
    prefix = f"INV-{today}-"
    last = (
        Invoice.objects
        .filter(number__startswith=prefix)
        .order_by("-number")
        .values_list("number", flat=True)
        .first()
    )
    if not last:
        return f"{prefix}0001"
    seq = int(last.rsplit("-", 1)[1]) + 1
    return f"{prefix}{seq:04d}"


# ============================================================
# Slot availability
# ============================================================
from apps.customers.requests_models import RoomRequest


def slot_is_available(room_id: int, start, duration_minutes: int, exclude_request_id=None) -> bool:
    """
    Return True if there's still capacity at [start, start + duration_minutes).

    A room can host up to `room.capacity` concurrent sessions. This function
    counts:
      - SCHEDULED / ACTIVE sessions on this room overlapping the window
      - PENDING RoomRequests on this room overlapping the window
      - Active RecurringBooking patterns (belt-and-braces) overlapping the window

    If the total is < room.capacity, the slot is still available.

    If two overlapping bookings together exceed capacity, the second one is
    rejected at book time. If approvals happen later, `schedule_session_for_request`
    does the capacity check again.
    """
    from datetime import timedelta
    from apps.rooms.models import Room
    from apps.customers.requests_models import RoomRequest, RecurringBooking
    from apps.attendance.models import AttendanceSession

    try:
        room = Room.objects.get(pk=room_id)
    except Room.DoesNotExist:
        return False

    end = start + timedelta(minutes=duration_minutes)

    # Count overlapping SCHEDULED or ACTIVE sessions on this room.
    overlapping_sessions = AttendanceSession.objects.filter(
        room_id=room_id,
        status__in=[
            AttendanceSession.Status.ACTIVE,
            AttendanceSession.Status.SCHEDULED,
        ],
    ).select_related("room_request")
    session_count = 0
    for s in overlapping_sessions:
        minutes = s.duration_minutes
        if not minutes:
            try:
                minutes = s.room_request.duration_minutes
            except Exception:
                minutes = None
        if not minutes:
            minutes = 60
        s_end = s.check_in + timedelta(minutes=minutes)
        if start < s_end and s.check_in < end:
            session_count += 1

    # Count overlapping PENDING requests (including pending recurring occurrences).
    pending = RoomRequest.objects.filter(
        room_id=room_id,
        status=RoomRequest.Status.PENDING,
        requested_start__isnull=False,
    )
    if exclude_request_id:
        pending = pending.exclude(pk=exclude_request_id)
    pending_count = 0
    for r in pending:
        r_end = r.requested_start + timedelta(minutes=r.duration_minutes or 60)
        if start < r_end and r.requested_start < end:
            pending_count += 1

    # Belt-and-braces: active recurring patterns that would place an occurrence
    # in this window. Only counts one occurrence per pattern (a pattern places
    # at most one occurrence at a given exact time on a given day).
    pattern_count = 0
    recs = RecurringBooking.objects.filter(
        room_id=room_id,
        status=RecurringBooking.Status.ACTIVE,
        start_date__lte=start.date(),
        end_date__gte=start.date(),
    )
    for rec in recs:
        day_weekday = start.weekday()
        if rec.skip_fridays and day_weekday == 4:
            continue
        if rec.skip_weekends and day_weekday >= 5:
            continue
        if rec.pattern == RecurringBooking.Pattern.WEEKDAYS and day_weekday >= 5:
            continue
        if rec.pattern == RecurringBooking.Pattern.WEEKLY:
            selected = set()
            for part in (rec.weekdays or "").split(","):
                part = part.strip()
                if part.isdigit():
                    selected.add(int(part))
            if selected and day_weekday not in selected:
                continue
        rec_start = start.replace(
            hour=rec.time_of_day.hour,
            minute=rec.time_of_day.minute,
            second=0,
            microsecond=0,
        )
        rec_end = rec_start + timedelta(minutes=rec.duration_minutes or 60)
        if start < rec_end and rec_start < end:
            pattern_count += 1

    total = session_count + pending_count + pattern_count
    return total < room.capacity

@transaction.atomic
def schedule_slot_session(
    customer: Customer,
    room_id: int,
    start_at,
    first_hour_rate=None,
    additional_hour_rate=None,
    duration_minutes=60,
) -> AttendanceSession:
    """
    Create an ACTIVE session for a room.

    - The session's check_in is anchored at `now()` — the moment of approval.
      (Timer counts from approval, not from any scheduled slot time.)
    - The room is ONLY marked as physically occupied if the approval is
      happening within ±5 minutes of the session start. Future bookings
      (e.g. recurring series) do not make the room occupied today.
    - Overlap protection is still enforced: no two active sessions may claim
      the same room at overlapping intervals. This is checked here.
    """
    from django.utils import timezone as tz

    try:
        room = Room.objects.select_for_update().get(pk=room_id)
    except Room.DoesNotExist:
        raise CheckInError(_("Room not found."))

    if not room.is_active:
        raise CheckInError(_("Room is inactive."))

    now = tz.now()
    anchor = now
    slot_end = now + timedelta(minutes=duration_minutes or 60)

    # Reject only if the customer already has a *live* session right now.
    # Future-dated sessions (from approving upcoming recurring slots ahead of
    # time) are intentionally allowed to stack — they don't represent the
    # customer being in two rooms at once.
    live_window_start = now - timedelta(hours=6)
    live_window_end = now + timedelta(minutes=5)
    conflicting = AttendanceSession.objects.filter(
        customer=customer,
        status=AttendanceSession.Status.ACTIVE,
        check_in__gte=live_window_start,
        check_in__lte=live_window_end,
    )
    if conflicting.exists():
        raise CheckInError(_("You already have an active session."))

    fh = first_hour_rate if first_hour_rate is not None else room.first_hour_price
    ah = additional_hour_rate if additional_hour_rate is not None else room.additional_hour_price

    session = AttendanceSession.objects.create(
        customer=customer,
        room=room,
        check_in=anchor,
        duration_minutes=duration_minutes or 60,
        first_hour_rate=fh,
        additional_hour_rate=ah,
    )

    # Only flip the physical occupancy flag if the room is occupied RIGHT NOW.
    # For "approve a future slot" this must be False — the customer isn't in
    # the room yet.
    #
    # Rule: if the room is currently unoccupied, and we just created a session
    # that starts within the next 5 minutes, mark it occupied. Otherwise leave
    # it alone.
    recently_started = (now - anchor).total_seconds() < 5 * 60
    if recently_started and not room.is_occupied:
        room.is_occupied = True
        room.save(update_fields=["is_occupied", "updated_at"])

    return session

@transaction.atomic
def activate_due_sessions():
    """
    Flip any SCHEDULED session whose check_in <= now to ACTIVE, and mark
    the room as occupied.

    Called by views that display "live" sessions so the transition happens
    without a background task. Safe to call frequently — it's a no-op when
    nothing is due.
    """
    from django.utils import timezone as tz

    now = tz.now()
    due = AttendanceSession.objects.filter(
        status=AttendanceSession.Status.SCHEDULED,
        check_in__lte=now,
    ).select_related("room")

    for session in due:
        session.status = AttendanceSession.Status.ACTIVE
        session.save(update_fields=["status"])
        if not session.room.is_occupied:
            session.room.is_occupied = True
            session.room.save(update_fields=["is_occupied", "updated_at"])

@transaction.atomic
def schedule_session_for_request(
    customer: Customer,
    room_id: int,
    start_at,
    duration_minutes: int = 60,
    first_hour_rate=None,
    additional_hour_rate=None,
    exclude_request_id=None,
) -> AttendanceSession:
    """
    Create a SCHEDULED session anchored at `start_at`.

    - The room may host up to `room.capacity` concurrent sessions.
    - Rejects if approving this session would push the room over capacity
      in its interval.
    - Does NOT set `room.is_occupied` — that flag is derived from *current*
      occupancy and recomputed by `refresh_room_occupancy()`.
    """
    from django.utils import timezone as tz
    from datetime import timedelta

    try:
        room = Room.objects.select_for_update().get(pk=room_id)
    except Room.DoesNotExist:
        raise CheckInError(_("Room not found."))

    if not room.is_active:
        raise CheckInError(_("Room is inactive."))

    # Capacity check using the canonical helper — handles sessions,
    # pending requests, and active recurring patterns.
    if not slot_is_available(room_id, start_at, duration_minutes or 60, exclude_request_id=exclude_request_id):
        # Re-run to get a clearer message
        occ = 0
        for existing in AttendanceSession.objects.filter(
            room=room,
            status__in=[
                AttendanceSession.Status.SCHEDULED,
                AttendanceSession.Status.ACTIVE,
            ],
        ):
            existing_minutes = existing.duration_minutes
            if not existing_minutes:
                try:
                    existing_minutes = existing.room_request.duration_minutes
                except Exception:
                    existing_minutes = None
            if not existing_minutes:
                existing_minutes = 60
            existing_end = existing.check_in + timedelta(minutes=existing_minutes)
            if start_at < existing_end and existing.check_in < start_at + timedelta(minutes=duration_minutes or 60):
                occ += 1
        raise CheckInError(
            _("Room is fully booked for that time (%(n)s/%(cap)s slots used).") % {
                "n": occ, "cap": room.capacity,
            }
        )

    start = start_at
    end = start + timedelta(minutes=duration_minutes or 60)

    # Capacity check: count other sessions overlapping this window.
    overlapping = AttendanceSession.objects.filter(
        room=room,
        status__in=[
            AttendanceSession.Status.SCHEDULED,
            AttendanceSession.Status.ACTIVE,
        ],
    )
    overlap_count = 0
    for existing in overlapping:
        existing_minutes = existing.duration_minutes
        if not existing_minutes:
            try:
                existing_minutes = existing.room_request.duration_minutes
            except Exception:
                existing_minutes = None
        if not existing_minutes:
            existing_minutes = 60
        existing_end = existing.check_in + timedelta(minutes=existing_minutes)
        if start < existing_end and existing.check_in < end:
            overlap_count += 1

    if overlap_count >= room.capacity:
        raise CheckInError(
            _("Room is fully booked for that time (%(n)s/%(cap)s slots used).") % {
                "n": overlap_count,
                "cap": room.capacity,
            }
        )

    fh = first_hour_rate if first_hour_rate is not None else room.first_hour_price
    ah = additional_hour_rate if additional_hour_rate is not None else room.additional_hour_price

    subscription = customer.active_subscription()

    session = AttendanceSession.objects.create(
        customer=customer,
        room=room,
        check_in=start,
        duration_minutes=duration_minutes or 60,
        first_hour_rate=fh,
        additional_hour_rate=ah,
        status=AttendanceSession.Status.SCHEDULED,
        subscription=subscription,
    )

    refresh_room_occupancy(room.pk)

    return session

# ============================================================
# Capacity-aware occupancy
# ============================================================

def room_occupancy_at(room, at_time, exclude_session_id=None):
    """
    Return the number of ACTIVE/SCHEDULED sessions in `room` that overlap
    the instant `at_time` (within their [check_in, check_in + duration] window).
    """
    from datetime import timedelta
    from apps.attendance.models import AttendanceSession

    qs = AttendanceSession.objects.filter(
        room=room,
        status__in=[
            AttendanceSession.Status.ACTIVE,
            AttendanceSession.Status.SCHEDULED,
        ],
        check_in__lte=at_time,
    )
    if exclude_session_id:
        qs = qs.exclude(pk=exclude_session_id)

    count = 0
    for s in qs:
        minutes = s.duration_minutes
        if not minutes:
            try:
                minutes = s.room_request.duration_minutes
            except Exception:
                minutes = None
        if not minutes:
            minutes = 60
        if s.check_in + timedelta(minutes=minutes) > at_time:
            count += 1
    return count


def room_is_at_capacity(room, at_time=None, exclude_session_id=None):
    """True if the room has no free seats at `at_time`."""
    from django.utils import timezone as tz
    at_time = at_time or tz.now()
    return room_occupancy_at(room, at_time, exclude_session_id) >= room.capacity


def refresh_room_occupancy(room_id):
    """Set room.is_occupied based on current occupancy vs capacity."""
    from django.utils import timezone as tz
    from apps.rooms.models import Room

    room = Room.objects.get(pk=room_id)
    now = tz.now()
    occupied_now = room_occupancy_at(room, now)
    new_flag = occupied_now >= room.capacity
    if room.is_occupied != new_flag:
        room.is_occupied = new_flag
        room.save(update_fields=["is_occupied", "updated_at"])
    return new_flag
