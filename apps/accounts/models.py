from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    class Role(models.TextChoices):
        ADMIN = "admin", "Administrator"
        MANAGER = "manager", "Manager"
        RECEPTIONIST = "receptionist", "Receptionist"

    role = models.CharField(
        max_length=20,
        choices=Role.choices,
        default=Role.RECEPTIONIST,
    )

    @property
    def is_admin_role(self) -> bool:
        """True if this user is an administrator (or superuser)."""
        if self.is_superuser:
            return True
        return self.role in {self.Role.ADMIN, self.Role.MANAGER}

    @property
    def is_worker(self) -> bool:
        """True if this user is a receptionist (not admin)."""
        if self.is_superuser:
            return False
        return self.role == self.Role.RECEPTIONIST

    @property
    def can_manage_finance(self) -> bool:
        """True if this user can manage finance-related pages."""
        return self.is_admin_role
