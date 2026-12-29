from decimal import Decimal
from django.db import models
from apps.customers.models import Customer
from apps.rooms.models import Room


class Invoice(models.Model):
    class Status(models.TextChoices):
        UNPAID = "unpaid", "Unpaid"
        PARTIAL = "partial", "Partially paid"
        PAID = "paid", "Paid"

    class Method(models.TextChoices):
        CASH = "cash", "Cash"
        CARD = "card", "Card"
        OTHER = "other", "Other"
        SUBSCRIPTION = "subscription", "Covered by subscription"

    number = models.CharField(max_length=30, unique=True)
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="invoices")
    room = models.ForeignKey(Room, on_delete=models.PROTECT)
    session = models.OneToOneField(
        "attendance.AttendanceSession", on_delete=models.CASCADE, related_name="invoice"
    )
    check_in = models.DateTimeField()
    check_out = models.DateTimeField()
    duration_minutes = models.PositiveIntegerField()
    first_hour_charge = models.DecimalField(max_digits=10, decimal_places=2)
    additional_charge = models.DecimalField(max_digits=10, decimal_places=2)
    total_amount = models.DecimalField(max_digits=10, decimal_places=2)
    paid_amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.UNPAID)
    payment_method = models.CharField(max_length=20, choices=Method.choices, blank=True)
    # Market products ordered during the session (aggregated into the invoice).
    market_total = models.DecimalField(
        max_digits=10, decimal_places=2, default=Decimal("0"),
        help_text="Total of market orders placed during this session.",
    )
    grand_total = models.DecimalField(
        max_digits=10, decimal_places=2, default=Decimal("0"),
        help_text="Room charge + market total.",
    )
    market_orders = models.ManyToManyField(
        "market.MarketOrder",
        blank=True,
        related_name="invoices",
        help_text="Market orders placed during this session.",
    )


    # If this invoice was settled by a customer subscription (0 EGP invoice),
    # this FK links back to the subscription that covered it.
    covered_by_subscription = models.ForeignKey(
        "billing.CustomerSubscription",
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name="covered_invoices",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    paid_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    @property
    def balance(self):
        return self.total_amount - self.paid_amount

    def refresh_status(self):
        if self.paid_amount >= self.total_amount:
            self.status = self.Status.PAID
        elif self.paid_amount > 0:
            self.status = self.Status.PARTIAL
        else:
            self.status = self.Status.UNPAID


class Payment(models.Model):
    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name="payments")
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    method = models.CharField(max_length=20, choices=Invoice.Method.choices)
    note = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

class SubscriptionPackage(models.Model):
    """
    A monthly shared-space package the admin offers.

    Example:
      "40 hours" — 550 EGP
      "60 hours" — 800 EGP

    Admin can create as many as needed. Customers pick one to subscribe to.
    """
    name = models.CharField(max_length=80, unique=True)
    hours = models.DecimalField(
        max_digits=6, decimal_places=2,
        help_text="How many hours the customer receives per month.",
    )
    price = models.DecimalField(
        max_digits=10, decimal_places=2,
        help_text="One-time monthly payment for this package (EGP).",
    )
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["hours"]

    def __str__(self):
        return f"{self.name} — {self.hours}h / {self.price} EGP"


class CustomerSubscription(models.Model):
    """
    A customer's purchased monthly subscription.

    - Starts on `start_date`.
    - Ends on `end_date` (typically start_date + 30 days).
    - `hours_total` = hours purchased (copied from package).
    - `hours_used` = cumulative hours consumed by check-ins.
    - `hours_remaining` = hours_total - hours_used (property).
    - `is_active` = True while today <= end_date and status = active.
    """
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        EXPIRED = "expired", "Expired"
        CANCELLED = "cancelled", "Cancelled"

    customer = models.ForeignKey(
        "customers.Customer", on_delete=models.CASCADE,
        related_name="subscriptions",
    )
    package = models.ForeignKey(
        SubscriptionPackage, on_delete=models.PROTECT,
        related_name="subscriptions",
    )
    hours_total = models.DecimalField(max_digits=8, decimal_places=4)
    hours_used = models.DecimalField(max_digits=8, decimal_places=4, default=Decimal("0"))

    minutes_total = models.PositiveIntegerField(default=0,
        help_text="Total subscription minutes (hours_total × 60).")
    minutes_used = models.PositiveIntegerField(default=0,
        help_text="Minutes consumed so far — exact, no rounding.")
    price_paid = models.DecimalField(max_digits=10, decimal_places=2)
    start_date = models.DateField()
    end_date = models.DateField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-start_date"]
        indexes = [
            models.Index(fields=["customer", "status"]),
            models.Index(fields=["customer", "end_date"]),
        ]

    def __str__(self):
        return f"{self.customer.full_name} · {self.package.name} ({self.start_date} → {self.end_date})"

    @property
    def hours_remaining(self):
        remaining = self.hours_total - self.hours_used
        return max(Decimal("0.00"), remaining)

    @property
    def is_currently_active(self):
        from django.utils import timezone as tz
        today = tz.localdate()
        return (
            self.status == self.Status.ACTIVE
            and self.start_date <= today <= self.end_date
            and self.hours_remaining > 0
        )


    def consume_minutes(self, minutes: int):
        """Consume `minutes` from this subscription. Raises if not enough."""
        if minutes <= 0:
            return
        remaining = self.minutes_remaining
        if minutes > remaining:
            raise ValueError(f"Only {remaining} minutes remaining.")
        self.minutes_used = self.minutes_used + minutes
        self.hours_used = (Decimal(self.minutes_used) / Decimal("60")).quantize(Decimal("0.0001"))
        self.save(update_fields=["minutes_used", "hours_used", "updated_at"])


    @property
    def remaining_display(self):
        """Human-readable remaining time: e.g. '39h 30m' or '0h 45m'."""
        mins = self.minutes_remaining
        h, m = divmod(mins, 60)
        if h and m:
            return f"{h}h {m}m"
        if h:
            return f"{h}h"
        return f"{m}m"

    @property
    def used_display(self):
        mins = self.minutes_used
        h, m = divmod(mins, 60)
        if h and m:
            return f"{h}h {m}m"
        if h:
            return f"{h}h"
        return f"{m}m"

    @property
    def minutes_remaining(self):
        return max(0, self.minutes_total - self.minutes_used)

    def consume_hours(self, hours: Decimal):
        """
        Deduct hours from this subscription. Raises ValueError if not enough
        hours remain.
        """
        if hours <= 0:
            return
        if hours > self.hours_remaining:
            raise ValueError("Not enough subscription hours remaining.")
        self.hours_used = self.hours_used + hours
        self.save(update_fields=["hours_used", "updated_at"])


class Expense(models.Model):
    """Operational expenses (rent, electricity, supplies, etc.)."""

    class Category(models.TextChoices):
        RENT = "rent", "Rent"
        ELECTRICITY = "electricity", "Electricity"
        WATER = "water", "Water"
        INTERNET = "internet", "Internet"
        SALARY = "salary", "Salary"
        SUPPLIES = "supplies", "Supplies"
        MAINTENANCE = "maintenance", "Maintenance"
        OTHER = "other", "Other"

    category = models.CharField(max_length=20, choices=Category.choices, default=Category.OTHER)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    description = models.TextField(blank=True)
    paid_on = models.DateField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-paid_on", "-created_at"]

    def __str__(self):
        return f"{self.get_category_display()} - {self.amount} EGP ({self.paid_on})"
