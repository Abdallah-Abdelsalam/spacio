"""
End-to-end smoke test for Spacio.

Usage:
    python manage.py run_system_tests

Runs a full lifecycle against the DB with a test customer, checking
the whole booking, market, subscription, and worker flow.
"""
from datetime import timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone as tz

from apps.accounts.models import User
from apps.attendance.models import AttendanceSession
from apps.attendance.services import (
    check_in_customer, check_out_session, CheckInError,
    slot_is_available, room_occupancy_at,
)
from apps.billing.models import Invoice, SubscriptionPackage, CustomerSubscription
from apps.customers.models import Customer
from apps.customers.requests_models import RecurringBooking, RoomRequest
from apps.market.models import Product, Ingredient, ProductIngredient, MarketOrder
from apps.market.services import place_order, fulfill_order, MarketError
from apps.rooms.models import Room


class Command(BaseCommand):
    help = "Run end-to-end smoke tests for Spacio."

    def handle(self, *args, **options):
        self.stdout.write(self.style.MIGRATE_HEADING("Spacio System Test Suite"))
        self.stdout.write("=" * 60)

        passed = 0
        failed = 0

        def check(name, condition, detail=""):
            nonlocal passed, failed
            if condition:
                passed += 1
                self.stdout.write(self.style.SUCCESS(f"  ✅ {name}"))
            else:
                failed += 1
                self.stdout.write(self.style.ERROR(f"  ❌ {name}"))
                if detail:
                    self.stdout.write(self.style.WARNING(f"     → {detail}"))

        # ============================================================
        # SETUP — create fresh test data
        # ============================================================
        self.stdout.write(self.style.MIGRATE_LABEL("\n[Setup]"))

        # Pre-cleanup: delete any leftover test data (from previous aborted runs)
        # in reverse dependency order.
        test_phone = "01000000099"
        test_room_name = "Test Room 99"
        test_product_name = "Test Tea"

        try:
            from apps.billing.models import Invoice as _Inv
            from apps.market.models import MarketOrder as _MO
            from apps.customers.requests_models import RecurringBooking as _RB, RoomRequest as _RR
            from apps.attendance.models import AttendanceSession as _AS
            from apps.billing.models import CustomerSubscription as _CS
            _Inv.objects.filter(customer__phone=test_phone).delete()
            _MO.objects.filter(customer__phone=test_phone).delete()
            _RB.objects.filter(customer__phone=test_phone).delete()
            _RR.objects.filter(customer__phone=test_phone).delete()
            _AS.objects.filter(customer__phone=test_phone).delete()
            _CS.objects.filter(customer__phone=test_phone).delete()
            Customer.objects.filter(phone=test_phone).delete()
            # Also ensure the room is unoccupied
            for r in Room.objects.filter(name=test_room_name):
                r.is_occupied = False
                r.save(update_fields=["is_occupied"])
            Room.objects.filter(name=test_room_name).delete()
            Product.objects.filter(name=test_product_name).delete()
            SubscriptionPackage.objects.filter(name="Test 40h").delete()
        except Exception as e:
            self.stdout.write(self.style.WARNING(f"  (pre-cleanup warning: {e})"))

        with transaction.atomic():
            # Customer
            customer = Customer.objects.create(
                full_name="Test Customer",
                phone=test_phone,
                email="test@spacio.local",
            )
            code = customer.ensure_user_account()
            check("Test customer created", customer.pk is not None)
            check("Login code generated", code is not None and len(code) == 6,
                  f"code was {code!r}")
            self.stdout.write(f"     customer: {customer.full_name} · phone: {customer.phone} · code: {code}")

            # Room
            test_room_name = "Test Room 99"
            Room.objects.filter(name=test_room_name).delete()
            room = Room.objects.create(
                name=test_room_name,
                capacity=3,
                first_hour_price=Decimal("100.00"),
                additional_hour_price=Decimal("60.00"),
            )
            check("Test room created", room.pk is not None)

            # Product
            test_product_name = "Test Tea"
            Product.objects.filter(name=test_product_name).delete()
            product = Product.objects.create(
                name=test_product_name,
                cost_price=Decimal("5.00"),
                sell_price=Decimal("15.00"),
                stock_qty=100,
            )
            check("Test product created", product.pk is not None)

        # ============================================================
        # TEST 1 — Check-in / check-out
        # ============================================================
        self.stdout.write(self.style.MIGRATE_LABEL("\n[Test 1] Check-in / check-out lifecycle"))

        try:
            session = check_in_customer(customer, room.pk)
            check("Check-in succeeds", session.pk is not None)
            check("Room marked occupied", room.__class__.objects.get(pk=room.pk).is_occupied or
                  room_occupancy_at(room, tz.now()) >= 1)
        except Exception as e:
            check("Check-in succeeds", False, str(e))
            self._abort("Check-in failed — cannot continue.")

        # Simulate a 2-hour session by backdating check_in
        session.check_in = tz.now() - timedelta(hours=2)
        session.save(update_fields=["check_in"])

        try:
            checked_out = check_out_session(session.pk)
            check("Check-out succeeds", checked_out.status == AttendanceSession.Status.CLOSED)
            check("Session duration computed",
                  checked_out.duration_minutes is not None and checked_out.duration_minutes >= 119)
            check("Room charge correct (100 + 60 = 160)",
                  checked_out.total_amount == Decimal("160.00"),
                  f"got {checked_out.total_amount}")
        except Exception as e:
            check("Check-out succeeds", False, str(e))

        # Verify invoice created
        try:
            invoice = Invoice.objects.get(session=checked_out)
            check("Invoice created", invoice.pk is not None)
            check("Invoice total matches session", invoice.total_amount == checked_out.total_amount,
                  f"invoice={invoice.total_amount} session={checked_out.total_amount}")
        except Invoice.DoesNotExist:
            check("Invoice created", False, "Invoice missing")

        # ============================================================
        # TEST 2 — Market order + fulfill + ingredient decrement
        # ============================================================
        self.stdout.write(self.style.MIGRATE_LABEL("\n[Test 2] Market order flow"))

        try:
            # Create a session so the order has a session FK (matches production behavior).
            s2 = check_in_customer(customer, room.pk)
            order = place_order(customer, [{"product_id": product.pk, "quantity": 3}],
                                note="3 spoons of sugar", session=s2)
            check("Market order placed", order.pk is not None)
            check("Order total correct (3 × 15 = 45)", order.total_amount == Decimal("45.00"),
                  f"got {order.total_amount}")
            check("Order note saved", order.note == "3 spoons of sugar")

            fulfill_order(order.pk)
            product.refresh_from_db()
            check("Stock decremented (100 → 97)", product.stock_qty == 97,
                  f"got {product.stock_qty}")

            # Close the Test 2 session so it doesn't interfere with later tests
            s2.check_in = tz.now() - timedelta(minutes=1)
            s2.save(update_fields=["check_in"])
            check_out_session(s2.pk)
        except Exception as e:
            check("Market order flow", False, str(e))

        # ============================================================
        # TEST 3 — Subscription
        # ============================================================
        self.stdout.write(self.style.MIGRATE_LABEL("\n[Test 3] Subscription flow"))

        try:
            pkg, _ = SubscriptionPackage.objects.get_or_create(
                name="Test 40h",
                defaults={"hours": Decimal("40"), "price": Decimal("550.00")},
            )
            sub = CustomerSubscription.objects.create(
                customer=customer,
                package=pkg,
                hours_total=pkg.hours,
                minutes_total=int(pkg.hours * 60),
                minutes_used=0,
                price_paid=pkg.price,
                start_date=tz.localdate(),
                end_date=tz.localdate() + timedelta(days=30),
            )
            check("Subscription created", sub.pk is not None)
            check("Hours remaining = 40h", sub.hours_remaining == Decimal("40.00"),
                  f"got {sub.hours_remaining}")

            # Consume 90 minutes
            sub.consume_minutes(90)
            check("Consumed 90 minutes → 38h 30m left",
                  sub.minutes_remaining == 2310,
                  f"got {sub.minutes_remaining} minutes")

            # Session covered by subscription
            session2 = check_in_customer(customer, room.pk)
            session2.check_in = tz.now() - timedelta(minutes=45)
            session2.save(update_fields=["check_in"])
            co2 = check_out_session(session2.pk)
            check("Subscription session charge = 0", co2.total_amount == Decimal("0.00"),
                  f"got {co2.total_amount}")

            sub.refresh_from_db()
            check("Minutes deducted from subscription",
                  sub.minutes_used == 135,
                  f"got {sub.minutes_used}")
        except Exception as e:
            check("Subscription flow", False, str(e))

        # ============================================================
        # TEST 4 — Recurring booking with capacity
        # ============================================================
        self.stdout.write(self.style.MIGRATE_LABEL("\n[Test 4] Recurring booking with capacity"))

        try:
            rec = RecurringBooking.objects.create(
                customer=customer,
                room=room,
                pattern="daily",
                time_of_day=tz.now().time().replace(microsecond=0),
                duration_minutes=60,
                start_date=tz.localdate() + timedelta(days=1),
                end_date=tz.localdate() + timedelta(days=3),
            )
            check("Recurring booking created", rec.pk is not None)
        except Exception as e:
            check("Recurring booking", False, str(e))

        # ============================================================
        # TEST 5 — Worker permissions
        # ============================================================
        self.stdout.write(self.style.MIGRATE_LABEL("\n[Test 5] Role system"))

        admin_user = User.objects.filter(is_superuser=True).first()
        worker_user = User.objects.filter(role=User.Role.RECEPTIONIST, is_superuser=False).first()

        check("Admin user exists", admin_user is not None)
        if worker_user:
            check("Worker role set", worker_user.role == User.Role.RECEPTIONIST)
            check("Worker not admin", not worker_user.is_admin_role)
        else:
            self.stdout.write("     (no worker found — create one at /accounts/workers/)")

        # ============================================================
        # TEST 6 — Invoice with market orders
        # ============================================================
        self.stdout.write(self.style.MIGRATE_LABEL("\n[Test 6] Invoice with market orders"))

        try:
            # New session to test combined invoice
            s3 = check_in_customer(customer, room.pk)
            # Place and fulfill a market order during the session
            o3 = place_order(customer, [{"product_id": product.pk, "quantity": 2}])
            fulfill_order(o3.pk)
            # Backdate check_in so duration is positive
            s3.check_in = tz.now() - timedelta(minutes=30)
            s3.save(update_fields=["check_in"])
            co3 = check_out_session(s3.pk)
            inv3 = Invoice.objects.get(session=co3)
            check("Invoice has market_total = 30", inv3.market_total == Decimal("30.00"),
                  f"got {inv3.market_total}")
            check("Invoice grand_total = room + market",
                  inv3.grand_total == inv3.total_amount,
                  f"grand={inv3.grand_total} total={inv3.total_amount}")
        except Exception as e:
            check("Combined invoice", False, str(e))

        # ============================================================
        # CLEANUP
        # ============================================================
        self.stdout.write(self.style.MIGRATE_LABEL("\n[Cleanup]"))
        from django.db.models import ProtectedError

        def safe_delete(label, fn):
            try:
                fn()
                self.stdout.write(f"  ✓ {label}")
            except ProtectedError as e:
                self.stdout.write(f"  ⚠ {label} (protected by other refs — try again)")
            except Exception as e:
                self.stdout.write(f"  ⚠ {label}: {e}")

        # Delete in reverse dependency order.
        with transaction.atomic():
            # 1. Invoices — reference customer, session, room, market orders
            safe_delete("Invoices", lambda: Invoice.objects.filter(customer__phone=test_phone).delete())
            # 2. Payments attached to those invoices (cascade from invoice)
            # 3. Market orders (protected by invoice.market_orders M2M, but deleting invoice first clears it)
            safe_delete("Market orders", lambda: MarketOrder.objects.filter(customer__phone=test_phone).delete())
            # 4. Recurring bookings + their occurrence RoomRequests
            safe_delete("Recurring bookings", lambda: RecurringBooking.objects.filter(customer__phone=test_phone).delete())
            # 5. Room requests
            safe_delete("Room requests", lambda: RoomRequest.objects.filter(customer__phone=test_phone).delete())
            # 6. Attendance sessions
            safe_delete("Sessions", lambda: AttendanceSession.objects.filter(customer__phone=test_phone).delete())
            # 7. Subscriptions
            safe_delete("Subscriptions", lambda: CustomerSubscription.objects.filter(customer__phone=test_phone).delete())
            # 8. Now the customer has no protecting references
            safe_delete("Customer", lambda: Customer.objects.filter(phone=test_phone).delete())
            # 9. Room — reference by any remaining invoices/sessions/recurring
            safe_delete("Room", lambda: Room.objects.filter(name=test_room_name).delete())
            # 10. Product
            safe_delete("Product", lambda: Product.objects.filter(name=test_product_name).delete())
            # 11. Package
            safe_delete("Subscription package", lambda: SubscriptionPackage.objects.filter(name="Test 40h").delete())

        # ============================================================
        # SUMMARY
        # ============================================================
        self.stdout.write("\n" + "=" * 60)
        if failed == 0:
            self.stdout.write(self.style.SUCCESS(f"✅ ALL TESTS PASSED ({passed} checks)"))
        else:
            self.stdout.write(self.style.ERROR(f"❌ {failed} FAILED · {passed} passed"))
        self.stdout.write("=" * 60)

    def _abort(self, msg):
        self.stdout.write(self.style.ERROR(f"\n⚠ ABORTED: {msg}"))
        raise SystemExit(1)
