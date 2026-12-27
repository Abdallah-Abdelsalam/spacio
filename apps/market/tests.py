from decimal import Decimal
from django.test import TestCase

from apps.customers.models import Customer
from .models import Product, MarketOrder
from .services import place_order, fulfill_order, reject_order, MarketError


class MarketFlowTests(TestCase):
    def setUp(self):
        self.customer = Customer.objects.create(full_name="Jane", phone="100")
        self.product = Product.objects.create(
            name="Coffee", cost_price=Decimal("10.00"),
            sell_price=Decimal("25.00"), stock_qty=10,
        )

    def test_place_order_snapshots_prices(self):
        order = place_order(self.customer, [{"product_id": self.product.id, "quantity": 2}])
        self.assertEqual(order.total_amount, Decimal("50.00"))
        self.assertEqual(order.total_cost, Decimal("20.00"))
        # Change product prices; existing order snapshot must not change.
        self.product.sell_price = Decimal("99.00")
        self.product.cost_price = Decimal("50.00")
        self.product.save()
        order.refresh_from_db()
        self.assertEqual(order.total_amount, Decimal("50.00"))

    def test_fulfill_decrements_stock(self):
        order = place_order(self.customer, [{"product_id": self.product.id, "quantity": 3}])
        fulfill_order(order.id)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock_qty, 7)
        order.refresh_from_db()
        self.assertEqual(order.status, MarketOrder.Status.FULFILLED)

    def test_fulfill_blocked_when_stock_short(self):
        order = place_order(self.customer, [{"product_id": self.product.id, "quantity": 5}])
        # Another order drains the stock.
        other = place_order(self.customer, [{"product_id": self.product.id, "quantity": 8}])
        fulfill_order(order.id)
        with self.assertRaises(MarketError):
            fulfill_order(other.id)

    def test_reject_does_not_touch_stock(self):
        order = place_order(self.customer, [{"product_id": self.product.id, "quantity": 4}])
        reject_order(order.id, "out of stock")
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock_qty, 10)
        order.refresh_from_db()
        self.assertEqual(order.status, MarketOrder.Status.REJECTED)

    def test_place_order_rejects_missing_stock(self):
        with self.assertRaises(MarketError):
            place_order(self.customer, [{"product_id": self.product.id, "quantity": 50}])
