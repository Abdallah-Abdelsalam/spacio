from datetime import timedelta
from decimal import Decimal
from django.test import TestCase
from django.utils import timezone
from django.core.exceptions import ValidationError
from apps.rooms.models import Room
from apps.customers.models import Customer
from apps.billing.services import calculate_session_cost
from apps.billing.models import Invoice
from .models import AttendanceSession
from .services import check_in_customer, check_out_session, CheckInError


class PricingTests(TestCase):
    def test_first_hour_only(self):
        c = calculate_session_cost(Decimal("100"), Decimal("60"), 30)
        self.assertEqual(c.total, Decimal("100.00"))
        self.assertEqual(c.billable_hours, 1)

    def test_exact_hour(self):
        self.assertEqual(calculate_session_cost(Decimal("100"), Decimal("60"), 60).total, Decimal("100.00"))

    def test_one_hour_twenty(self):
        self.assertEqual(calculate_session_cost(Decimal("100"), Decimal("60"), 80).total, Decimal("160.00"))

    def test_two_hours(self):
        self.assertEqual(calculate_session_cost(Decimal("100"), Decimal("60"), 120).total, Decimal("160.00"))

    def test_two_hours_fifteen(self):
        self.assertEqual(calculate_session_cost(Decimal("100"), Decimal("60"), 135).total, Decimal("220.00"))

    def test_three_hours(self):
        self.assertEqual(calculate_session_cost(Decimal("100"), Decimal("60"), 180).total, Decimal("220.00"))

    def test_long_session(self):
        self.assertEqual(calculate_session_cost(Decimal("150"), Decimal("90"), 61 * 6).total, Decimal("690.00"))


class SessionFlowTests(TestCase):
    def setUp(self):
        self.room = Room.objects.create(name="A", first_hour_price=Decimal("100"), additional_hour_price=Decimal("60"))
        self.cust = Customer.objects.create(full_name="Jane", phone="123")

    def test_check_in_and_out(self):
        session = check_in_customer(self.cust, self.room.pk)
        self.assertTrue(Room.objects.get(pk=self.room.pk).is_occupied)
        session.check_in = timezone.now() - timedelta(minutes=80)
        session.save(update_fields=["check_in"])
        check_out_session(session.pk)
        session.refresh_from_db()
        self.assertEqual(session.status, AttendanceSession.Status.CLOSED)
        self.assertEqual(session.total_amount, Decimal("160.00"))
        self.assertFalse(Room.objects.get(pk=self.room.pk).is_occupied)
        self.assertTrue(Invoice.objects.filter(session=session).exists())

    def test_duplicate_active_session_blocked(self):
        check_in_customer(self.cust, self.room.pk)
        with self.assertRaises(CheckInError):
            check_in_customer(self.cust, self.room.pk)

    def test_occupied_room_blocked(self):
        check_in_customer(self.cust, self.room.pk)
        other = Customer.objects.create(full_name="Bob", phone="456")
        with self.assertRaises(CheckInError):
            check_in_customer(other, self.room.pk)

    def test_pricing_change_does_not_affect_history(self):
        s = check_in_customer(self.cust, self.room.pk)
        s.check_in = timezone.now() - timedelta(minutes=60)
        s.save(update_fields=["check_in"])
        check_out_session(s.pk)
        s.refresh_from_db()
        original_total = s.total_amount
        self.room.first_hour_price = Decimal("999")
        self.room.additional_hour_price = Decimal("999")
        self.room.save()
        s.refresh_from_db()
        self.assertEqual(s.total_amount, original_total)


class ReservationTests(TestCase):
    def setUp(self):
        self.room = Room.objects.create(name="R1")
        self.c1 = Customer.objects.create(full_name="A", phone="1")
        self.c2 = Customer.objects.create(full_name="B", phone="2")

    def test_overlap_rejected(self):
        from apps.reservations.models import Reservation
        start = timezone.now() + timedelta(hours=1)
        Reservation.objects.create(customer=self.c1, room=self.room, reserved_for=start,
                                   expected_duration_minutes=60)
        overlap = Reservation(customer=self.c2, room=self.room,
                              reserved_for=start + timedelta(minutes=30),
                              expected_duration_minutes=60)
        with self.assertRaises(ValidationError):
            overlap.full_clean()
