"""
Create sample rooms, customers, closed sessions, products and fulfilled orders
so the dashboard charts have data to plot.

Usage:
    python manage.py seed_demo
"""
from datetime import timedelta
from decimal import Decimal
import random

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.rooms.models import Room
from apps.customers.models import Customer
from apps.attendance.models import AttendanceSession
from apps.billing.models import Invoice
from apps.market.models import Product, MarketOrder, OrderLine


class Command(BaseCommand):
    help = "Seed demo data so the dashboard shows real chart values."

    def handle(self, *args, **options):
        self.stdout.write("Seeding demo data…")

        # --- Rooms ---
        rooms_data = [
            ("Meeting Room A", Decimal("100"), Decimal("60"), 6),
            ("Meeting Room B", Decimal("150"), Decimal("90"), 8),
            ("Focus Booth 1", Decimal("50"), Decimal("35"), 1),
            ("Focus Booth 2", Decimal("50"), Decimal("35"), 1),
            ("Team Studio", Decimal("180"), Decimal("110"), 12),
        ]
        rooms = []
        for name, first, additional, capacity in rooms_data:
            room, _ = Room.objects.get_or_create(
                name=name,
                defaults={"first_hour_price": first, "additional_hour_price": additional, "capacity": capacity},
            )
            rooms.append(room)

        # --- Customers ---
        customers_data = [
            ("Nadia Mansour", "01004128890"),
            ("Omar El-Din", "01112045512"),
            ("Youssef Tarek", "01222234455"),
            ("Laila Nabil", "01003334455"),
            ("Karim El-Sayed", "01115556677"),
        ]
        customers = []
        for name, phone in customers_data:
            cust, _ = Customer.objects.get_or_create(phone=phone, defaults={"full_name": name})
            customers.append(cust)

        # --- Closed sessions across the last 14 days ---
        now = timezone.now()
        created_sessions = 0
        for day_offset in range(14):
            # 2-4 sessions per day
            for _ in range(random.randint(2, 4)):
                room = random.choice(rooms)
                customer = random.choice(customers)
                minutes = random.choice([35, 60, 80, 95, 120, 145])
                hours = max(1, (minutes + 59) // 60)
                first_charge = room.first_hour_price
                additional_charge = room.additional_hour_price * (hours - 1)
                total = first_charge + additional_charge

                check_in = now - timedelta(days=day_offset, hours=random.randint(1, 6), minutes=random.randint(0, 59))
                check_out = check_in + timedelta(minutes=minutes)

                session = AttendanceSession.objects.create(
                    customer=customer,
                    room=room,
                    status=AttendanceSession.Status.CLOSED,
                    check_in=check_in,
                    check_out=check_out,
                    duration_minutes=minutes,
                    first_hour_rate=room.first_hour_price,
                    additional_hour_rate=room.additional_hour_price,
                    first_hour_charge=first_charge,
                    additional_charge=additional_charge,
                    total_amount=total,
                    billable_hours=hours,
                )
                Invoice.objects.create(
                    number=f"INV-SEED-{session.id}",
                    customer=customer,
                    room=room,
                    session=session,
                    check_in=check_in,
                    check_out=check_out,
                    duration_minutes=minutes,
                    first_hour_charge=first_charge,
                    additional_charge=additional_charge,
                    total_amount=total,
                )
                created_sessions += 1

        # --- Products ---
        products_data = [
            ("Espresso", Decimal("10.00"), Decimal("25.00"), 50),
            ("Latte", Decimal("15.00"), Decimal("35.00"), 40),
            ("Croissant", Decimal("8.00"), Decimal("20.00"), 30),
            ("Sandwich", Decimal("20.00"), Decimal("45.00"), 20),
            ("Bottled Water", Decimal("3.00"), Decimal("10.00"), 100),
        ]
        products = []
        for name, cost, sell, stock in products_data:
            prod, _ = Product.objects.get_or_create(
                name=name,
                defaults={"cost_price": cost, "sell_price": sell, "stock_qty": stock},
            )
            products.append(prod)

        # --- Fulfilled market orders across the last 14 days ---
        created_orders = 0
        for day_offset in range(14):
            for _ in range(random.randint(1, 3)):
                customer = random.choice(customers)
                fulfilled_at = now - timedelta(days=day_offset, hours=random.randint(1, 5))

                order = MarketOrder.objects.create(
                    customer=customer,
                    status=MarketOrder.Status.FULFILLED,
                    resolved_at=fulfilled_at,
                )
                # 1-2 lines per order
                chosen = random.sample(products, k=random.randint(1, 2))
                total_amount = Decimal("0.00")
                total_cost = Decimal("0.00")
                for prod in chosen:
                    qty = random.randint(1, 3)
                    OrderLine.objects.create(
                        order=order,
                        product=prod,
                        quantity=qty,
                        unit_price=prod.sell_price,
                        unit_cost=prod.cost_price,
                    )
                    total_amount += prod.sell_price * qty
                    total_cost += prod.cost_price * qty
                order.total_amount = total_amount
                order.total_cost = total_cost
                order.save(update_fields=["total_amount", "total_cost"])
                created_orders += 1

        self.stdout.write(self.style.SUCCESS(
            f"Done. Created {created_sessions} sessions, "
            f"{len(products)} products, {created_orders} market orders."
        ))
