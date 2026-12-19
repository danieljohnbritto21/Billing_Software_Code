from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from accounts.models import User
from billing.models import Bill, Payment
from billing.services import create_bill_from_payload
from categories.models import Category
from products.models import Product
from shop_settings.models import ShopSettings

TESTDATA_TAG = "[TESTDATA]"

CATALOG_SPEC = {
    "Groceries": [
        ("Basmati Rice", "140.00", "5.00", "percent", "5.00"),
        ("Wheat Flour", "65.00", "0.00", "none", "0.00"),
        ("Sugar", "48.00", "5.00", "none", "0.00"),
        ("Toor Dal", "155.00", "0.00", "amount", "5.00"),
        ("Sunflower Oil", "175.00", "5.00", "percent", "5.00"),
    ],
    "Beverages": [
        ("Mineral Water", "20.00", "18.00", "none", "0.00"),
        ("Cola Drink", "40.00", "28.00", "none", "0.00"),
        ("Orange Juice", "95.00", "12.00", "percent", "10.00"),
        ("Mango Juice", "90.00", "12.00", "amount", "5.00"),
        ("Green Tea", "160.00", "5.00", "none", "0.00"),
    ],
    "Snacks": [
        ("Potato Chips", "30.00", "12.00", "none", "0.00"),
        ("Biscuits", "35.00", "18.00", "none", "0.00"),
        ("Chocolate Bar", "55.00", "18.00", "percent", "5.00"),
        ("Mixture", "70.00", "12.00", "none", "0.00"),
        ("Salted Peanuts", "45.00", "12.00", "amount", "5.00"),
    ],
    "Dairy Products": [
        ("Milk", "54.00", "0.00", "none", "0.00"),
        ("Curd", "42.00", "0.00", "none", "0.00"),
        ("Butter", "110.00", "12.00", "none", "0.00"),
        ("Cheese", "145.00", "12.00", "percent", "5.00"),
        ("Paneer", "95.00", "5.00", "none", "0.00"),
    ],
    "Bakery": [
        ("White Bread", "45.00", "0.00", "none", "0.00"),
        ("Brown Bread", "55.00", "0.00", "none", "0.00"),
        ("Bun", "25.00", "5.00", "none", "0.00"),
        ("Croissant", "85.00", "5.00", "percent", "10.00"),
        ("Chocolate Cake", "350.00", "18.00", "amount", "25.00"),
    ],
    "Personal Care": [
        ("Bath Soap", "48.00", "18.00", "none", "0.00"),
        ("Shampoo", "185.00", "18.00", "percent", "10.00"),
        ("Toothpaste", "95.00", "18.00", "none", "0.00"),
        ("Toothbrush", "40.00", "18.00", "none", "0.00"),
        ("Hair Oil", "130.00", "18.00", "amount", "10.00"),
    ],
    "Household Items": [
        ("Dishwash Liquid", "120.00", "18.00", "none", "0.00"),
        ("Floor Cleaner", "150.00", "18.00", "percent", "5.00"),
        ("Detergent Powder", "190.00", "18.00", "amount", "15.00"),
        ("Toilet Cleaner", "115.00", "18.00", "none", "0.00"),
        ("Garbage Bags", "85.00", "18.00", "none", "0.00"),
    ],
    "Fruits": [
        ("Apple", "180.00", "0.00", "none", "0.00"),
        ("Banana", "60.00", "0.00", "none", "0.00"),
        ("Orange", "110.00", "0.00", "percent", "5.00"),
        ("Grapes", "130.00", "0.00", "none", "0.00"),
        ("Pomegranate", "195.00", "0.00", "amount", "10.00"),
    ],
    "Vegetables": [
        ("Tomato", "40.00", "0.00", "none", "0.00"),
        ("Potato", "38.00", "0.00", "none", "0.00"),
        ("Onion", "45.00", "0.00", "none", "0.00"),
        ("Carrot", "55.00", "0.00", "none", "0.00"),
        ("Cucumber", "35.00", "0.00", "none", "0.00"),
    ],
    "Stationery": [
        ("Notebook", "75.00", "12.00", "none", "0.00"),
        ("Ball Pen", "15.00", "18.00", "none", "0.00"),
        ("Pencil", "10.00", "12.00", "none", "0.00"),
        ("Eraser", "8.00", "12.00", "none", "0.00"),
        ("Marker", "35.00", "18.00", "percent", "5.00"),
    ],
}


class Command(BaseCommand):
    help = "Safely seed 10 categories, 50 products, and 50 completed bills for POS testing."

    def add_arguments(self, parser):
        parser.add_argument(
            "--confirm-seed",
            action="store_true",
            help="Explicit confirmation required to seed test data.",
        )

    def handle(self, *args, **options):
        if not options["confirm_seed"]:
            raise CommandError(
                "Refusing to run without --confirm-seed. Pass --confirm-seed to populate test data."
            )

        if not settings.DEBUG or settings.VERCEL or settings.RENDER if hasattr(settings, "VERCEL") else False:
            pass

        import os

        if not settings.DEBUG or os.getenv("VERCEL") or os.getenv("RENDER"):
            raise CommandError(
                "Refusing to seed test data in production mode (DEBUG=False or cloud deployment detected)."
            )

        cashiers = list(
            User.objects.filter(role=User.Role.CASHIER, is_active=True).order_by("id")
        )
        if not cashiers:
            raise CommandError("No active cashier accounts found. Create at least one cashier first.")

        shop_settings = ShopSettings.get_settings()
        enabled_payments = [code for code, _ in shop_settings.get_enabled_payment_methods()]
        if not enabled_payments:
            raise CommandError("No payment methods enabled in ShopSettings.")

        created_categories = 0
        created_products = 0
        seeded_products = []

        with transaction.atomic():
            for cat_name, items in CATALOG_SPEC.items():
                category, cat_created = Category.objects.get_or_create(
                    name=cat_name,
                    defaults={
                        "description": f"{TESTDATA_TAG} {cat_name} test category",
                        "is_active": True,
                    },
                )
                if cat_created:
                    created_categories += 1

                for prod_name, price, gst, disc_type, disc_val in items:
                    product, prod_created = Product.objects.get_or_create(
                        category=category,
                        name=prod_name,
                        defaults={
                            "description": f"{TESTDATA_TAG} {prod_name}",
                            "selling_price": Decimal(price),
                            "gst_percentage": Decimal(gst),
                            "discount_type": disc_type,
                            "discount_value": Decimal(disc_val),
                            "gst_inclusive": False,
                            "is_active": True,
                        },
                    )
                    if prod_created:
                        created_products += 1
                    seeded_products.append(product)

        # Generate 50 completed bills using existing create_bill_from_payload business logic
        created_bills = 0
        now = timezone.now()
        n_products = len(seeded_products)

        for i in range(1, 51):
            idem_key = f"TESTDATA-BILL-{i:03d}"
            cashier = cashiers[(i - 1) % len(cashiers)]
            payment_method = enabled_payments[(i - 1) % len(enabled_payments)]
            order_type = Bill.OrderType.DINE_IN if i % 2 == 1 else Bill.OrderType.TAKEAWAY
            table_number = str(((i - 1) % 10) + 1) if order_type == Bill.OrderType.DINE_IN else ""

            # Pick 2 to 4 distinct products across different categories
            item_count = 2 + (i % 3)
            items_payload = []
            for j in range(item_count):
                prod = seeded_products[(i * 7 + j * 11) % n_products]
                qty = 1 + ((i + j) % 3)
                items_payload.append({"product_id": prod.id, "quantity": qty})

            bill, bill_created = create_bill_from_payload(
                user=cashier,
                items_payload=items_payload,
                order_type=order_type,
                table_number=table_number,
                payment_method=payment_method,
                payment_reference=f"REF-TD-{i:03d}" if payment_method != "cash" else "",
                customer_state="Maharashtra" if i % 10 == 0 else "",
                notes=f"{TESTDATA_TAG} Seeded order #{i}",
                idempotency_key=idem_key,
            )

            if bill_created:
                created_bills += 1
                # Spread timestamps realistically across the last 14 days
                target_dt = now - timedelta(days=(i % 14), hours=(i % 9), minutes=(i * 7) % 60)
                Bill.objects.filter(pk=bill.pk).update(created_at=target_dt)
                Payment.objects.filter(bill=bill).update(paid_at=target_dt)

        self.stdout.write(
            self.style.SUCCESS(
                f"Seed complete: {created_categories} categories created, "
                f"{created_products} products created, {created_bills} bills created."
            )
        )
