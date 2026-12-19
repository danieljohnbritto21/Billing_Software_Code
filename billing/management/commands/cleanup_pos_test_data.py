import os

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from billing.models import Bill
from categories.models import Category
from products.models import Product

TESTDATA_TAG = "[TESTDATA]"


class Command(BaseCommand):
    help = "Safely remove only records created by seed_pos_test_data."

    def add_arguments(self, parser):
        parser.add_argument(
            "--confirm-cleanup",
            action="store_true",
            help="Explicit confirmation required to delete TESTDATA records.",
        )

    def handle(self, *args, **options):
        if not options["confirm_cleanup"]:
            raise CommandError(
                "Refusing to run without --confirm-cleanup."
            )
        if not settings.DEBUG or os.getenv("VERCEL") or os.getenv("RENDER"):
            raise CommandError(
                "Refusing to clean up test data in production mode."
            )

        with transaction.atomic():
            bills_qs = Bill.objects.filter(idempotency_key__startswith="TESTDATA-BILL-")
            bills_deleted, _ = bills_qs.delete()

            # Delete only TESTDATA products not referenced by any remaining genuine bills
            prods_deleted = 0
            for p in Product.objects.filter(description__startswith=TESTDATA_TAG):
                if not p.bill_items.exists():
                    p.delete()
                    prods_deleted += 1

            # Delete only TESTDATA categories with no remaining products
            cats_deleted = 0
            for c in Category.objects.filter(description__startswith=TESTDATA_TAG):
                if not c.products.exists():
                    c.delete()
                    cats_deleted += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"Cleanup complete: removed {bills_deleted} bill/item/payment rows, "
                f"{prods_deleted} products, {cats_deleted} categories."
            )
        )
