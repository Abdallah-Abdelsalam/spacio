from decimal import Decimal
from io import BytesIO

from django.core.files.base import ContentFile
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone


class Product(models.Model):
    name = models.CharField(max_length=120, unique=True)
    description = models.TextField(blank=True)
    image = models.ImageField(upload_to="market/", blank=True, null=True)
    cost_price = models.DecimalField(
        max_digits=10, decimal_places=2,
        validators=[MinValueValidator(Decimal("0"))],
        help_text="What Spacio paid for one unit.",
    )
    sell_price = models.DecimalField(
        max_digits=10, decimal_places=2,
        validators=[MinValueValidator(Decimal("0"))],
        help_text="What the customer pays.",
    )
    stock_qty = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        indexes = [models.Index(fields=["is_active"])]

    def __str__(self) -> str:
        return self.name

    @property
    def margin(self) -> Decimal:
        return self.sell_price - self.cost_price

    @property
    def in_stock(self) -> bool:
        return self.is_active and self.stock_qty > 0

    @property
    def has_image(self) -> bool:
        """True if an image file is set and exists on disk."""
        if not self.image:
            return False
        try:
            return self.image.storage.exists(self.image.name)
        except Exception:
            return False

    def save(self, *args, **kwargs):
        # Avoid re-compressing on the recursive save triggered from _compress_image().
        if getattr(self, "_skip_compress", False):
            return super().save(*args, **kwargs)

        super().save(*args, **kwargs)

        # Only compress when there is an image whose file isn't already the
        # compressed version we produced.
        if self.image and not getattr(self, "_compressed_this_instance", False):
            try:
                self._compress_image()
            except Exception as exc:  # noqa: BLE001
                # Never let compression break the actual save.
                import logging
                logging.getLogger(__name__).warning("Image compression failed: %s", exc)

    def _compress_image(self, max_size=(800, 800), quality=80):
        """
        Resize + re-encode the uploaded image as a compressed JPEG.
        Safe to call multiple times — the flag prevents recursive loops.
        """
        try:
            from PIL import Image
        except ImportError:
            return

        old_name = self.image.name  # e.g. "market/Loac_AbC.jpg"

        try:
            img = Image.open(self.image.path)
        except (FileNotFoundError, ValueError):
            return

        # Convert to RGB on a white background for anything with alpha/palette.
        if img.mode in ("RGBA", "LA", "P"):
            bg = Image.new("RGB", img.size, (255, 255, 255))
            converted = img.convert("RGBA")
            bg.paste(converted, mask=converted.split()[-1])
            img = bg
        else:
            img = img.convert("RGB")

        # Resize only if larger than the box.
        if img.width > max_size[0] or img.height > max_size[1]:
            img.thumbnail(max_size, Image.Resampling.LANCZOS)

        buf = BytesIO()
        img.save(buf, format="JPEG", quality=quality, optimize=True)
        buf.seek(0)

        # IMPORTANT: pass only the BASENAME to self.image.save().
        # The storage will re-prepend upload_to ("market/") exactly once.
        import os
        basename = os.path.basename(old_name)
        root, _ext = os.path.splitext(basename)
        new_basename = root + ".jpg"

        # Guard against infinite recursion on the recursive save below.
        self._skip_compress = True
        self._compressed_this_instance = True
        try:
            # If the new basename equals the old one, avoid a pointless save.
            new_expected_name = os.path.join(os.path.dirname(old_name), new_basename)
            if new_expected_name == old_name:
                # Overwrite the existing file in place without re-preprending.
                self.image.storage.delete(old_name)
            self.image.save(new_basename, ContentFile(buf.read()), save=True)
        finally:
            self._skip_compress = False

        # Delete the old file if the new file ended up with a different name.
        try:
            if self.image.name and self.image.name != old_name:
                self.image.storage.delete(old_name)
        except Exception:
            pass


class MarketOrder(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        FULFILLED = "fulfilled", "Fulfilled"
        REJECTED = "rejected", "Rejected"
        CANCELLED = "cancelled", "Cancelled by customer"

    reference = models.CharField(max_length=20, unique=True, editable=False)
        # Link to the attendance session during which the order was placed (if any).
    session = models.ForeignKey(
        "attendance.AttendanceSession",
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name="market_orders",
        help_text="The session during which this order was placed.",
    )
        # Link to the attendance session during which the order was placed (if any).
    session = models.ForeignKey(
        "attendance.AttendanceSession",
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name="market_orders",
        help_text="The session during which this order was placed.",
    )
    customer = models.ForeignKey(
        "customers.Customer", on_delete=models.PROTECT, related_name="market_orders"
    )
    # Optional: link to the session during which the order was placed
    session = models.ForeignKey(
        "attendance.AttendanceSession",
        on_delete=models.SET_NULL, null=True, blank=True,
        related_name="market_orders",
    )
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    note = models.CharField(max_length=200, blank=True)
    admin_note = models.CharField(max_length=200, blank=True)

    total_amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))
    total_cost = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))

    created_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["status"]),
            models.Index(fields=["customer", "status"]),
        ]

    def __str__(self) -> str:
        return f"{self.reference} – {self.customer} [{self.status}]"

    @property
    def total_profit(self) -> Decimal:
        return self.total_amount - self.total_cost

    def save(self, *args, **kwargs):
        if not self.reference:
            self.reference = self._generate_reference()
        super().save(*args, **kwargs)

    @staticmethod
    def _generate_reference() -> str:
        from django.utils.crypto import get_random_string
        while True:
            ref = f"MKT-{get_random_string(8).upper()}"
            if not MarketOrder.objects.filter(reference=ref).exists():
                return ref

    def recalc_totals(self):
        amount = sum((l.line_total for l in self.lines.all()), Decimal("0"))
        cost = sum((l.line_cost for l in self.lines.all()), Decimal("0"))
        self.total_amount = amount.quantize(Decimal("0.01"))
        self.total_cost = cost.quantize(Decimal("0.01"))
        self.save(update_fields=["total_amount", "total_cost"])


class OrderLine(models.Model):
    order = models.ForeignKey(MarketOrder, on_delete=models.CASCADE, related_name="lines")
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])

    # Snapshot at order time (historical immutability)
    unit_price = models.DecimalField(max_digits=10, decimal_places=2)
    unit_cost = models.DecimalField(max_digits=10, decimal_places=2)

    @property
    def line_total(self) -> Decimal:
        return (self.unit_price * self.quantity).quantize(Decimal("0.01"))

    @property
    def line_cost(self) -> Decimal:
        return (self.unit_cost * self.quantity).quantize(Decimal("0.01"))

    def __str__(self) -> str:
        return f"{self.quantity} × {self.product.name}"

class Ingredient(models.Model):
    """
    A raw material used across product recipes (milk, espresso, sugar, cups, ...).

    Stock is tracked in `unit` (grams, ml, or units). When a market order is
    fulfilled, each product's recipe decrements the relevant ingredients by
    `quantity_per_unit × ordered_qty`.
    """
    class Unit(models.TextChoices):
        GRAM = "g", "grams"
        MILLILITER = "ml", "milliliters"
        PIECE = "pc", "pieces"

    name = models.CharField(max_length=120, unique=True)
    unit = models.CharField(max_length=4, choices=Unit.choices, default=Unit.GRAM)
    stock_quantity = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0"),
    )
    reorder_threshold = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0"),
        help_text="Warn in admin when stock falls below this.",
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return f"{self.name} ({self.stock_quantity} {self.unit})"

    @property
    def is_low(self) -> bool:
        return self.stock_quantity <= self.reorder_threshold


class ProductIngredient(models.Model):
    """A single line in a product's recipe: this product uses X of ingredient Y per unit."""
    product = models.ForeignKey(
        "market.Product", on_delete=models.CASCADE, related_name="ingredients",
    )
    ingredient = models.ForeignKey(
        "market.Ingredient", on_delete=models.PROTECT, related_name="product_usages",
    )
    quantity_per_unit = models.DecimalField(
        max_digits=10, decimal_places=2,
        help_text="How much of this ingredient one unit of the product consumes.",
    )

    class Meta:
        unique_together = [("product", "ingredient")]
        ordering = ["ingredient__name"]

    def __str__(self) -> str:
        return f"{self.product.name}: {self.quantity_per_unit} {self.ingredient.unit} {self.ingredient.name}"
