from django.conf import settings
from django.db import models
from django.utils.crypto import get_random_string


class Customer(models.Model):
    # Link to Django auth so the customer can log in to the portal.
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name="customer",
    )
    full_name = models.CharField(max_length=120)
    phone = models.CharField(max_length=30, db_index=True)
    email = models.EmailField(blank=True)
    notes = models.TextField(blank=True)
    is_walk_in = models.BooleanField(default=False)

    # Plaintext login code shared with the customer at sign-up. Kept here so
    # admins can re-display it if the customer loses it. This is intentionally
    # plaintext — the code is a 6-digit short secret, and the security model
    # is "physical front desk + rate-limited login", not high-stakes auth.
    login_code = models.CharField(max_length=12, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    
    # Tracks the last checkout invoice this customer has already seen
    # on the portal — used to show the invoice exactly once after checkout.

    code_shown = models.BooleanField(default=False, help_text="Whether the customer has dismissed their initial login code banner.")
    seen_checkout_invoice_id = models.BigIntegerField(null=True, blank=True)

    class Meta:
        ordering = ["full_name"]
        constraints = [models.UniqueConstraint(fields=["phone"], name="uniq_customer_phone")]

    def __str__(self) -> str:
        return f"{self.full_name} ({self.phone})"

    def total_hours(self) -> float:
        from apps.attendance.models import AttendanceSession
        total = AttendanceSession.objects.filter(
            customer=self, status=AttendanceSession.Status.CLOSED, duration_minutes__isnull=False
        ).aggregate(s=models.Sum("duration_minutes"))["s"] or 0
        return round(total / 60, 2)

    def total_spent(self):
        from apps.billing.models import Invoice
        return Invoice.objects.filter(customer=self).aggregate(s=models.Sum("total_amount"))["s"] or 0



    def active_subscription(self):
        """Return the customer's currently active subscription, or None."""
        from apps.billing.models import CustomerSubscription
        from django.utils import timezone as tz

        today = tz.localdate()
        return CustomerSubscription.objects.filter(
            customer=self,
            status=CustomerSubscription.Status.ACTIVE,
            start_date__lte=today,
            end_date__gte=today,
        ).order_by("-end_date").first()

    def active_session(self):
        """
        Return the customer's currently active session, OR their next scheduled
        session if it's happening soon (so the portal can display a countdown).
        """
        from apps.attendance.models import AttendanceSession
        from django.utils import timezone as tz
        from datetime import timedelta

        # Prefer an already-ACTIVE session.
        active = AttendanceSession.objects.filter(
            customer=self, status=AttendanceSession.Status.ACTIVE
        ).first()
        if active:
            return active

        # Otherwise, return a SCHEDULED session starting within the next 24h
        # (so the customer can see "starts at 14:00 — 2h 30m from now").
        now = tz.now()
        return AttendanceSession.objects.filter(
            customer=self,
            status=AttendanceSession.Status.SCHEDULED,
            check_in__gte=now,
            check_in__lte=now + timedelta(hours=24),
        ).order_by("check_in").first()

    def ensure_user_account(self, password: str | None = None):
        """
        Create or update the linked auth User for this customer.

        - Username = phone number.
        - Password = generated 6-digit code (or the provided `password`).
        - The plaintext code is stored on `self.login_code` so admins can
          display it from the customer detail page.
        """
        from apps.accounts.models import User
        from .codes import generate_customer_code

        phone = (self.phone or "").strip()
        if not phone:
            raise ValueError("Cannot create a portal account without a phone number.")

        # Existing linked user?
        if self.user_id:
            user = self.user
            if user.username != phone:
                user.username = phone
            if password:
                user.set_password(password)
                self.login_code = password
            user.save()
            self.save(update_fields=["user", "login_code"])
            return None

        code = password or generate_customer_code(6)

        # Reuse an existing user with the same phone (e.g. re-registration).
        existing = User.objects.filter(username=phone).first()
        if existing:
            user = existing
            user.set_password(code)
            user.save()
        else:
            user = User.objects.create_user(
                username=phone,
                password=code,
                email=self.email or "",
                first_name=self.full_name.split(" ")[0][:30],
            )

        self.user = user
        self.login_code = code
        self.save(update_fields=["user", "login_code"])
        return code

# Import the RoomRequest model so Django's app loader registers it.
from .requests_models import RoomRequest  # noqa: E402,F401
