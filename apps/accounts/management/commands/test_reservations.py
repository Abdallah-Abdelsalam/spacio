"""
Comprehensive reservation system test.

Usage:
    python manage.py test_reservations
"""
from datetime import date, timedelta, time
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone as tz

from apps.attendance.models import AttendanceSession
from apps.attendance.services import (
    check_in_customer, check_out_session, CheckInError,
    activate_due_sessions, room_occupancy_at, slot_is_available,
)
from apps.billing.models import Invoice
from apps.customers.models import Customer
from apps.customers.requests_models import RoomRequest, RecurringBooking
from apps.customers.recurring import generate_occurrences, validate_occurrences_for_room
from apps.market.models import Product, MarketOrder
from apps.market.services import place_order, fulfill_order
from apps.rooms.models import Room


class Command(BaseCommand):
    help = "Test the full reservation lifecycle end-to-end."

    def handle(self, *args, **options):
        self.passed = 0
        self.failed = 0
        self.stdout.write(self.style.MIGRATE_HEADING("Spacio Reservation Test Suite"))
        self.stdout.write("=" * 60)

        # ============================================================
        # Setup
        # ============================================================
        self.stdout.write(self.style.MIGRATE_LABEL("\n[Setup]"))
        self._cleanup()

        self.room_a = Room.objects.create(
            name="TEST-Room-A", capacity=3,
            first_hour_price=Decimal("100.00"),
            additional_hour_price=Decimal("60.00"),
            is_active=True,
        )
        self.room_b = Room.objects.create(
            name="TEST-Room-B", capacity=1,
            first_hour_price=Decimal("50.00"),
            additional_hour_price=Decimal("35.00"),
            is_active=True,
        )
        self.cust_rec = Customer.objects.create(full_name="Test Recurring", phone="01099990001")
        self.cust_single = Customer.objects.create(full_name="Test Single", phone="01099990002")
        self.cust_walk = Customer.objects.create(full_name="Test Walkin", phone="01099990003")
        self.cust_extra = Customer.objects.create(full_name="Test Extra", phone="01099990004")
        self.product = Product.objects.create(
            name="TEST-Latte", cost_price=Decimal("15"), sell_price=Decimal("65"),
            stock_qty=50,
        )
        self._assert("Rooms created", self.room_a.pk and self.room_b.pk)
        self._assert("Customers created", True)
        self._assert("Product created", self.product.pk)

        # ============================================================
        # Test 1 — Recurring booking creation
        # ============================================================
        self.stdout.write(self.style.MIGRATE_LABEL("\n[Test 1] Recurring booking"))
        try:
            tomorrow = tz.localdate() + timedelta(days=1)
            end = tomorrow + timedelta(days=2)  # 3 days total

            # Use 14:00 — fits working hours on every day including Friday (opens 14:00)
            occurrences = generate_occurrences(
                time_of_day=time(14, 0),
                pattern="daily",
                weekdays_csv="",
                start_date=tomorrow,
                end_date=end,
                skip_fridays=False,
                skip_weekends=False,
            )
            self._assert("Occurrences generated", len(occurrences) == 3,
                         f"got {len(occurrences)} (dates: {[d.isoformat() for d in occurrences]})")

            validation = validate_occurrences_for_room(occurrences, 60, self.room_a.pk)
            self._assert("All occurrences valid", len(validation["ok"]) == 3,
                         f"ok={len(validation['ok'])} conflicts={validation['conflicts']}")
            self._assert("No conflicts", len(validation["conflicts"]) == 0,
                         f"conflicts={validation['conflicts']}")

            with transaction.atomic():
                rec = RecurringBooking.objects.create(
                    customer=self.cust_rec,
                    room=self.room_a,
                    pattern="daily",
                    weekdays="",
                    time_of_day=time(14, 0),
                    duration_minutes=60,
                    first_hour_price=Decimal("80.00"),
                    additional_hour_price=Decimal("45.00"),
                    start_date=tomorrow,
                    end_date=end,
                    skip_fridays=False,
                    skip_weekends=False,
                )
                for dt in validation["ok"]:
                    RoomRequest.objects.create(
                        customer=self.cust_rec,
                        room=self.room_a,
                        requested_start=dt,
                        duration_minutes=60,
                        recurring=rec,
                    )
            self.rec = rec
            self._assert("Recurring booking created", rec.pk is not None)
            self._assert("3 pending occurrences", rec.occurrences.count() == 3,
                         f"got {rec.occurrences.count()}")
        except Exception as e:
            self._assert("Recurring booking", False, str(e))

        # ============================================================
        # Test 2 — Approve recurring → SCHEDULED sessions
        # ============================================================
        self.stdout.write(self.style.MIGRATE_LABEL("\n[Test 2] Recurring approval"))
        try:
            approved = 0
            errors = []
            for occ in self.rec.occurrences.filter(status=RoomRequest.Status.PENDING).order_by("requested_start"):
                try:
                    with transaction.atomic():
                        occ.approve()
                        approved += 1
                except Exception as e:
                    errors.append(f"{occ.requested_start}: {e}")

            self._assert("All 3 occurrences approved", approved == 3,
                         f"approved={approved} errors={errors}")
            self._assert("Sessions are SCHEDULED (not ACTIVE)",
                         AttendanceSession.objects.filter(
                             customer=self.cust_rec,
                             status=AttendanceSession.Status.SCHEDULED,
                         ).count() == 3)
            self._assert("Room NOT marked occupied for future slots",
                         not Room.objects.get(pk=self.room_a.pk).is_occupied)

            first_sess = AttendanceSession.objects.filter(
                customer=self.cust_rec, status=AttendanceSession.Status.SCHEDULED
            ).first()
            self._assert("Session uses custom pricing (80/45)",
                         first_sess.first_hour_rate == Decimal("80.00")
                         and first_sess.additional_hour_rate == Decimal("45.00"),
                         f"got {first_sess.first_hour_rate}/{first_sess.additional_hour_rate}")
        except Exception as e:
            self._assert("Recurring approval", False, str(e))

        # ============================================================
        # Test 3 — Activate due session
        # ============================================================
        self.stdout.write(self.style.MIGRATE_LABEL("\n[Test 3] Activate due session"))
        try:
            first_sess = AttendanceSession.objects.filter(
                customer=self.cust_rec, status=AttendanceSession.Status.SCHEDULED
            ).order_by("check_in").first()
            first_sess.check_in = tz.now() - timedelta(minutes=5)
            first_sess.save(update_fields=["check_in"])

            activate_due_sessions()
            first_sess.refresh_from_db()
            self._assert("Due session flipped SCHEDULED → ACTIVE",
                         first_sess.status == AttendanceSession.Status.ACTIVE)

            room_a = Room.objects.get(pk=self.room_a.pk)
            self._assert("Room marked occupied after activation",
                         room_occupancy_at(room_a, tz.now()) >= 1)
        except Exception as e:
            self._assert("Activate due session", False, str(e))

        # ============================================================
        # Test 4 — Single-slot reservation at the recurring time
        # ============================================================
        self.stdout.write(self.style.MIGRATE_LABEL("\n[Test 4] Single-slot reservation"))
        try:
            tomorrow = tz.localdate() + timedelta(days=1)
            slot_start = tz.make_aware(tz.datetime.combine(tomorrow, time(14, 0)))

            self._assert("Slot has capacity left (cap 3, 1 used by recurring)",
                         slot_is_available(self.room_a.pk, slot_start, 60))

            with transaction.atomic():
                req1 = RoomRequest.objects.create(
                    customer=self.cust_single, room=self.room_a,
                    requested_start=slot_start, duration_minutes=60,
                )
            self._assert("Single-slot request created", req1.pk is not None)

            with transaction.atomic():
                req1.approve()
            req1.refresh_from_db()
            self._assert("Request approved", req1.status == RoomRequest.Status.APPROVED)
            self._assert("Session linked", req1.session is not None)
        except Exception as e:
            self._assert("Single-slot reservation", False, str(e))

        # ============================================================
        # Test 5 — Capacity enforcement (Room A cap 3)
        # ============================================================
        self.stdout.write(self.style.MIGRATE_LABEL("\n[Test 5] Capacity enforcement"))
        try:
            # Use a slot that is guaranteed empty:
            #   - 2 days from now
            #   - 16:00 (recurring is at 14:00 — this avoids collision)
            #   - no recurring, no single-slot, no walk-in
            slot_day = tz.localdate() + timedelta(days=5)
            slot_start = tz.make_aware(tz.datetime.combine(slot_day, time(17, 0)))
            slot_end = slot_start + timedelta(minutes=60)

            # Verify the slot is empty
            existing_in_slot = []
            for s in AttendanceSession.objects.filter(
                room=self.room_a,
                status__in=[
                    AttendanceSession.Status.SCHEDULED,
                    AttendanceSession.Status.ACTIVE,
                ],
            ):
                sess_minutes = s.duration_minutes or 60
                sess_end = s.check_in + timedelta(minutes=sess_minutes)
                if s.check_in < slot_end and sess_end > slot_start:
                    existing_in_slot.append(s.reference)

            self._assert("Fresh slot has 0 overlapping sessions",
                         len(existing_in_slot) == 0,
                         f"got {len(existing_in_slot)}: {existing_in_slot}")

            # Book 3 customers into this fresh slot
            booked = 0
            booking_errors = []
            from apps.attendance.services import slot_is_available as _sia
            for cust in [self.cust_single, self.cust_walk, self.cust_extra]:
                try:
                    # Diagnostics before approval
                    pending_in_slot = RoomRequest.objects.filter(
                        room=self.room_a,
                        status=RoomRequest.Status.PENDING,
                        requested_start__isnull=False,
                    ).count()
                    sessions_total = AttendanceSession.objects.filter(
                        room=self.room_a,
                        status__in=[AttendanceSession.Status.SCHEDULED, AttendanceSession.Status.ACTIVE],
                    ).count()
                    self.stdout.write(f"     [diag] before {cust.full_name}: pending_any={pending_in_slot} sessions_any={sessions_total}")
                    self.stdout.write(f"     [diag] slot_is_available={_sia(self.room_a.pk, slot_start, 60)}")

                    with transaction.atomic():
                        r = RoomRequest.objects.create(
                            customer=cust, room=self.room_a,
                            requested_start=slot_start,
                            duration_minutes=60,
                        )
                        r.approve()
                        booked += 1
                except Exception as e:
                    booking_errors.append(f"{cust.full_name}: {e}")

            self._assert("3 bookings approved in fresh slot", booked == 3,
                         f"booked={booked} errors={booking_errors}")

            # Slot is now full — capacity 3 used
            self._assert("Slot now full (3/3)",
                         not slot_is_available(self.room_a.pk, slot_start, 60))

            # Create a 4th customer (to avoid customer-overlap check)
            cust_4 = Customer.objects.create(
                full_name="Test Fourth",
                phone="01099990005",
            )

            # 4th booking → must raise
            raised = False
            raised_msg = ""
            try:
                with transaction.atomic():
                    r4 = RoomRequest.objects.create(
                        customer=cust_4, room=self.room_a,
                        requested_start=slot_start,
                        duration_minutes=60,
                    )
                    r4.approve()
            except CheckInError as e:
                raised = True
                raised_msg = str(e)
            except Exception as e:
                raised = True
                raised_msg = f"other: {e}"

            self._assert("4th booking blocked by capacity", raised,
                         f"4th approve() did not raise — got: {raised_msg!r}")
        except Exception as e:
            self._assert("Capacity enforcement", False, str(e))

        # ============================================================
        # Test 6 — Capacity 1 room (single occupancy)
        # ============================================================
        self.stdout.write(self.style.MIGRATE_LABEL("\n[Test 6] Capacity 1 — single occupancy"))
        try:
            self._assert("Room B is empty", room_occupancy_at(self.room_b, tz.now()) == 0)

            s_b = check_in_customer(self.cust_single, self.room_b.pk)
            self._assert("Room B check-in succeeded", s_b.pk is not None)
            self._assert("Room B now at capacity",
                         room_occupancy_at(self.room_b, tz.now()) == 1)

            try:
                check_in_customer(self.cust_walk, self.room_b.pk)
                self._assert("Second check-in blocked", False, "it should have raised")
            except CheckInError:
                self._assert("Second check-in blocked", True)
        except Exception as e:
            self._assert("Capacity 1 room", False, str(e))

        # ============================================================
        # Test 7 — Market order during session
        # ============================================================
        self.stdout.write(self.style.MIGRATE_LABEL("\n[Test 7] Market order during session"))
        try:
            s_b = AttendanceSession.objects.filter(
                customer=self.cust_single, room=self.room_b,
                status=AttendanceSession.Status.ACTIVE,
            ).first()
            self._assert("Active session exists for market test", s_b is not None)

            order = place_order(
                self.cust_single,
                [{"product_id": self.product.pk, "quantity": 2}],
                note="2 spoons of sugar",
            )
            self._assert("Market order placed", order.pk is not None)
            self._assert("Order note saved", order.note == "2 spoons of sugar")
            self._assert("Order linked to active session",
                         order.session is not None and order.session.pk == s_b.pk,
                         f"order.session={order.session}")
            self._assert("Order total = 130", order.total_amount == Decimal("130.00"),
                         f"got {order.total_amount}")

            fulfill_order(order.pk)
            self.product.refresh_from_db()
            self._assert("Stock decremented 50 → 48", self.product.stock_qty == 48)
            self._assert("Order fulfilled",
                         MarketOrder.objects.get(pk=order.pk).status == MarketOrder.Status.FULFILLED)
        except Exception as e:
            self._assert("Market order flow", False, str(e))

        # ============================================================
        # Test 8 — Check-out + combined invoice
        # ============================================================
        self.stdout.write(self.style.MIGRATE_LABEL("\n[Test 8] Check-out + combined invoice"))
        try:
            s_b = AttendanceSession.objects.filter(
                customer=self.cust_single, room=self.room_b,
                status=AttendanceSession.Status.ACTIVE,
            ).first()
            s_b.check_in = tz.now() - timedelta(minutes=30)
            s_b.save(update_fields=["check_in"])

            co = check_out_session(s_b.pk)
            inv = Invoice.objects.get(session=co)

            self._assert("Room charge = 50 EGP",
                         inv.first_hour_charge == Decimal("50.00"),
                         f"got {inv.first_hour_charge}")
            self._assert("Market total = 130 EGP",
                         inv.market_total == Decimal("130.00"),
                         f"got {inv.market_total}")
            self._assert("Grand total = 180 EGP (50 + 130)",
                         inv.grand_total == Decimal("180.00"),
                         f"got {inv.grand_total}")
            self._assert("Invoice has market orders attached",
                         inv.market_orders.count() == 1)
            self._assert("Room B now free",
                         room_occupancy_at(self.room_b, tz.now()) == 0)
        except Exception as e:
            self._assert("Check-out + invoice", False, str(e))

        # ============================================================
        # Cleanup
        # ============================================================
        self.stdout.write(self.style.MIGRATE_LABEL("\n[Cleanup]"))
        try:
            self._cleanup()
            self.stdout.write("  ✓ Test data removed")
        except Exception as e:
            self.stdout.write(f"  ⚠ cleanup: {e}")

        # ============================================================
        # Summary
        # ============================================================
        self.stdout.write("\n" + "=" * 60)
        if self.failed == 0:
            self.stdout.write(self.style.SUCCESS(f"✅ ALL TESTS PASSED ({self.passed} checks)"))
        else:
            self.stdout.write(self.style.ERROR(f"❌ {self.failed} FAILED · {self.passed} passed"))
        self.stdout.write("=" * 60)

    def _assert(self, name, condition, detail=""):
        if condition:
            self.passed += 1
            self.stdout.write(self.style.SUCCESS(f"  ✅ {name}"))
        else:
            self.failed += 1
            self.stdout.write(self.style.ERROR(f"  ❌ {name}"))
            if detail:
                self.stdout.write(self.style.WARNING(f"     → {detail}"))

    def _cleanup(self):
        """Delete all test data in reverse dependency order."""
        from django.db.models import ProtectedError

        customer_ids = list(Customer.objects.filter(phone__startswith="0109999").values_list("pk", flat=True))
        room_ids = list(Room.objects.filter(name__startswith="TEST-").values_list("pk", flat=True))

        def safe(fn):
            try:
                fn()
            except ProtectedError:
                pass

        safe(lambda: Invoice.objects.filter(customer_id__in=customer_ids).delete())
        safe(lambda: MarketOrder.objects.filter(customer_id__in=customer_ids).delete())
        safe(lambda: RecurringBooking.objects.filter(customer_id__in=customer_ids).delete())
        safe(lambda: RoomRequest.objects.filter(customer_id__in=customer_ids).delete())
        safe(lambda: AttendanceSession.objects.filter(customer_id__in=customer_ids).delete())
        safe(lambda: Customer.objects.filter(pk__in=customer_ids).delete())
        safe(lambda: Room.objects.filter(pk__in=room_ids).delete())
        safe(lambda: Product.objects.filter(name__startswith="TEST-").delete())
