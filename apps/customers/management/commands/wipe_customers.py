"""
Delete ALL customers and their linked non-staff users.
Keeps staff/superusers and their sessions.

Usage:
    python manage.py wipe_customers
    python manage.py wipe_customers --yes     # skip confirmation
"""
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.customers.models import Customer
from apps.accounts.models import User


class Command(BaseCommand):
    help = "Delete all Customer rows and their linked non-staff Users."

    def add_arguments(self, parser):
        parser.add_argument("--yes", action="store_true", help="Skip confirmation prompt.")

    def handle(self, *args, **options):
        customer_count = Customer.objects.count()
        customer_user_ids = list(
            Customer.objects.exclude(user__isnull=True).values_list("user_id", flat=True)
        )

        if not options["yes"]:
            self.stdout.write(self.style.WARNING(
                f"This will delete {customer_count} customer(s) "
                f"and {len(customer_user_ids)} non-staff user(s)."
            ))
            confirm = input("Type 'yes' to continue: ")
            if confirm != "yes":
                raise CommandError("Aborted.")

        with transaction.atomic():
            # 1. Break the FK link first (Customer.user is SET_NULL — this just
            #    makes the subsequent delete predictable).
            Customer.objects.all().update(user=None)

            # 2. Delete the customers (cascades to sessions, invoices, etc.)
            Customer.objects.all().delete()

            # 3. Delete the non-staff users.
            User.objects.filter(id__in=customer_user_ids, is_staff=False, is_superuser=False).delete()

        self.stdout.write(self.style.SUCCESS(
            f"Deleted {customer_count} customer(s) and {len(customer_user_ids)} user account(s)."
        ))
