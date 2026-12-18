import json
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

from django.core.cache import cache
from django.db import connections
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse

from accounts.models import AuditLog, User
from billing.models import Bill, BillCancellation, Refund
from billing.services import BillingValidationError, create_bill_from_payload, generate_unique_bill_number
from categories.models import Category
from products.models import Product
from shop_settings.models import ShopSettings


class FoodShopBillingTestSuite(TestCase):
    def setUp(self):
        cache.clear()
        self.shop = ShopSettings.get_settings()
        self.shop.shop_name = "Test Kitchen"
        self.shop.gstin = "29ABCDE1234F1Z5"
        self.shop.shop_state = "Karnataka"
        self.shop.enable_gst = True
        self.shop.allow_cashier_discount = True
        self.shop.max_cashier_discount_percent = Decimal("20.00")
        self.shop.save()

        self.admin = User.objects.create_user(
            username="admin1",
            password="Password123!",
            role=User.Role.ADMIN,
            first_name="Alice",
            last_name="Admin",
        )
        self.cashier1 = User.objects.create_user(
            username="cashier1",
            password="Password123!",
            role=User.Role.CASHIER,
            first_name="Bob",
            last_name="Cashier",
        )
        self.cashier2 = User.objects.create_user(
            username="cashier2",
            password="Password123!",
            role=User.Role.CASHIER,
            first_name="Carol",
            last_name="Cashier",
        )

        self.cat_burgers = Category.objects.create(name="Burgers", is_active=True)
        self.cat_drinks = Category.objects.create(name="Beverages", is_active=True)
        self.cat_inactive = Category.objects.create(name="Seasonal", is_active=False)

        self.burger = Product.objects.create(
            name="Veg Burger",
            category=self.cat_burgers,
            selling_price=Decimal("100.00"),
            gst_percentage=Decimal("5.00"),
            is_active=True,
        )
        self.cola = Product.objects.create(
            name="Cola",
            category=self.cat_drinks,
            selling_price=Decimal("50.00"),
            gst_percentage=Decimal("12.00"),
            is_active=True,
        )
        self.inactive_item = Product.objects.create(
            name="Old Shake",
            category=self.cat_drinks,
            selling_price=Decimal("120.00"),
            gst_percentage=Decimal("18.00"),
            is_active=False,
        )

    # 1. Authentication & Rate Limiting
    def test_admin_login_redirect(self):
        client = Client()
        resp = client.post(reverse("accounts:login"), {"username": "admin1", "password": "Password123!"})
        self.assertRedirects(resp, reverse("accounts:admin_dashboard"))

    def test_cashier_login_redirect(self):
        client = Client()
        resp = client.post(reverse("accounts:login"), {"username": "cashier1", "password": "Password123!"})
        self.assertRedirects(resp, reverse("billing:pos"))

    def test_deactivated_cashier_cannot_login(self):
        self.cashier2.is_active = False
        self.cashier2.save()
        client = Client()
        resp = client.post(reverse("accounts:login"), {"username": "cashier2", "password": "Password123!"})
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(resp.wsgi_request.user.is_authenticated)

    def test_login_rate_limiting(self):
        client = Client()
        for _ in range(5):
            client.post(reverse("accounts:login"), {"username": "cashier1", "password": "wrong"})
        resp = client.post(reverse("accounts:login"), {"username": "cashier1", "password": "Password123!"})
        self.assertEqual(resp.status_code, 429)

    # 2. Role-Based Access Control
    def test_cashier_blocked_from_admin_pages(self):
        client = Client()
        client.force_login(self.cashier1)
        admin_urls = [
            reverse("accounts:admin_dashboard"),
            reverse("accounts:cashier_list"),
            reverse("categories:list"),
            reverse("products:list"),
            reverse("reports:sales"),
            reverse("reports:export_csv"),
            reverse("reports:audit_logs"),
            reverse("shop_settings:edit"),
        ]
        for url in admin_urls:
            resp = client.get(url)
            self.assertEqual(resp.status_code, 403, f"Expected 403 for {url}")

    # 3. Category & Product Management
    def test_admin_can_create_category_and_product(self):
        client = Client()
        client.force_login(self.admin)
        resp = client.post(reverse("categories:create"), {"name": "Desserts", "description": "Sweet", "is_active": True})
        self.assertRedirects(resp, reverse("categories:list"))
        cat = Category.objects.get(name="Desserts")

        resp2 = client.post(
            reverse("products:create"),
            {
                "name": "Brownie",
                "category": cat.id,
                "description": "Chocolate",
                "selling_price": "90.00",
                "gst_percentage": "5.00",
                "is_active": True,
            },
        )
        self.assertRedirects(resp2, reverse("products:list"))
        self.assertTrue(Product.objects.filter(name="Brownie", category=cat).exists())

    def test_inactive_product_cannot_be_billed(self):
        with self.assertRaises(BillingValidationError):
            create_bill_from_payload(
                user=self.cashier1,
                items_payload=[{"product_id": self.inactive_item.id, "quantity": 1}],
                order_type=Bill.OrderType.TAKEAWAY,
                payment_method=Bill.PaymentMethod.CASH,
            )

    # 4. GST & Discount Calculations
    def test_intrastate_gst_calculation(self):
        bill, created = create_bill_from_payload(
            user=self.cashier1,
            items_payload=[
                {"product_id": self.burger.id, "quantity": 2},  # 200 @ 5% = 10.00
                {"product_id": self.cola.id, "quantity": 1},    # 50 @ 12% = 6.00
            ],
            order_type=Bill.OrderType.DINE_IN,
            table_number="T4",
            payment_method=Bill.PaymentMethod.UPI,
        )
        self.assertTrue(created)
        self.assertEqual(bill.tax_type, Bill.TaxType.INTRASTATE)
        self.assertEqual(bill.gross_subtotal, Decimal("250.00"))
        self.assertEqual(bill.total_gst, Decimal("16.00"))
        self.assertEqual(bill.cgst_amount, Decimal("8.00"))
        self.assertEqual(bill.sgst_amount, Decimal("8.00"))
        self.assertEqual(bill.igst_amount, Decimal("0.00"))
        self.assertEqual(bill.grand_total, Decimal("266.00"))
        self.assertEqual(bill.table_number, "T4")

    def test_interstate_igst_calculation(self):
        bill, _ = create_bill_from_payload(
            user=self.cashier1,
            items_payload=[{"product_id": self.burger.id, "quantity": 1}],
            order_type=Bill.OrderType.TAKEAWAY,
            customer_state="Maharashtra",
            payment_method=Bill.PaymentMethod.CARD,
        )
        self.assertEqual(bill.tax_type, Bill.TaxType.INTERSTATE)
        self.assertEqual(bill.igst_amount, Decimal("5.00"))
        self.assertEqual(bill.cgst_amount, Decimal("0.00"))
        self.assertEqual(bill.sgst_amount, Decimal("0.00"))
        self.assertEqual(bill.grand_total, Decimal("105.00"))

    def test_discount_and_cashier_limit(self):
        # 10% discount on 100 = 10 -> taxable 90 -> 5% GST = 4.50 -> grand 94.50
        bill, _ = create_bill_from_payload(
            user=self.cashier1,
            items_payload=[{"product_id": self.burger.id, "quantity": 1}],
            order_type=Bill.OrderType.TAKEAWAY,
            discount_type=Bill.DiscountType.PERCENT,
            discount_value="10",
            payment_method=Bill.PaymentMethod.CASH,
        )
        self.assertEqual(bill.discount_amount, Decimal("10.00"))
        self.assertEqual(bill.taxable_amount, Decimal("90.00"))
        self.assertEqual(bill.total_gst, Decimal("4.50"))
        self.assertEqual(bill.grand_total, Decimal("94.50"))

        # Exceeds 20% cashier limit
        with self.assertRaises(BillingValidationError):
            create_bill_from_payload(
                user=self.cashier1,
                items_payload=[{"product_id": self.burger.id, "quantity": 1}],
                order_type=Bill.OrderType.TAKEAWAY,
                discount_type=Bill.DiscountType.PERCENT,
                discount_value="25",
                payment_method=Bill.PaymentMethod.CASH,
            )

    def test_historical_prices_preserved_on_bill(self):
        bill, _ = create_bill_from_payload(
            user=self.cashier1,
            items_payload=[{"product_id": self.burger.id, "quantity": 1}],
            order_type=Bill.OrderType.TAKEAWAY,
            payment_method=Bill.PaymentMethod.BANK_TRANSFER,
        )
        self.burger.selling_price = Decimal("200.00")
        self.burger.gst_percentage = Decimal("18.00")
        self.burger.save()

        bill.refresh_from_db()
        item = bill.items.first()
        self.assertEqual(item.unit_price, Decimal("100.00"))
        self.assertEqual(item.gst_percentage, Decimal("5.00"))
        self.assertEqual(bill.grand_total, Decimal("105.00"))

    # 5. Dine-in requires table number & Idempotency prevents duplicates
    def test_dine_in_requires_table_number(self):
        with self.assertRaises(BillingValidationError):
            create_bill_from_payload(
                user=self.cashier1,
                items_payload=[{"product_id": self.burger.id, "quantity": 1}],
                order_type=Bill.OrderType.DINE_IN,
                table_number="",
            )

    def test_idempotency_prevents_duplicate_bill(self):
        b1, c1 = create_bill_from_payload(
            user=self.cashier1,
            items_payload=[{"product_id": self.burger.id, "quantity": 1}],
            order_type=Bill.OrderType.TAKEAWAY,
            idempotency_key="unique-key-123",
        )
        b2, c2 = create_bill_from_payload(
            user=self.cashier1,
            items_payload=[{"product_id": self.burger.id, "quantity": 1}],
            order_type=Bill.OrderType.TAKEAWAY,
            idempotency_key="unique-key-123",
        )
        self.assertTrue(c1)
        self.assertFalse(c2)
        self.assertEqual(b1.id, b2.id)

    # 6. Cashier Bill Visibility & Receipt Rendering
    def test_cashier_can_only_view_own_bills_and_receipts(self):
        b1, _ = create_bill_from_payload(
            user=self.cashier1,
            items_payload=[{"product_id": self.burger.id, "quantity": 1}],
            order_type=Bill.OrderType.TAKEAWAY,
        )
        b2, _ = create_bill_from_payload(
            user=self.cashier2,
            items_payload=[{"product_id": self.cola.id, "quantity": 1}],
            order_type=Bill.OrderType.TAKEAWAY,
        )
        client = Client()
        client.force_login(self.cashier1)

        self.assertEqual(client.get(reverse("billing:detail", args=[b1.pk])).status_code, 200)
        receipt_resp = client.get(reverse("billing:receipt", args=[b1.pk]))
        self.assertEqual(receipt_resp.status_code, 200)
        self.assertContains(receipt_resp, b1.bill_number)
        self.assertContains(receipt_resp, "29ABCDE1234F1Z5")

        self.assertEqual(client.get(reverse("billing:detail", args=[b2.pk])).status_code, 403)
        self.assertEqual(client.get(reverse("billing:receipt", args=[b2.pk])).status_code, 403)

    # 7. Cancellation, Refunds & Reports
    def test_cancellation_refunds_and_reports(self):
        b1, _ = create_bill_from_payload(
            user=self.cashier1,
            items_payload=[{"product_id": self.burger.id, "quantity": 2}],  # 210.00
            order_type=Bill.OrderType.TAKEAWAY,
            payment_method=Bill.PaymentMethod.CASH,
        )
        b2, _ = create_bill_from_payload(
            user=self.cashier2,
            items_payload=[{"product_id": self.burger.id, "quantity": 1}],  # 105.00
            order_type=Bill.OrderType.TAKEAWAY,
            payment_method=Bill.PaymentMethod.UPI,
        )

        client = Client()
        client.force_login(self.admin)

        # Cancel b2
        resp_cancel = client.post(reverse("billing:cancel", args=[b2.pk]), {"reason": "Customer left"})
        self.assertRedirects(resp_cancel, reverse("billing:detail", args=[b2.pk]))
        b2.refresh_from_db()
        self.assertEqual(b2.status, Bill.Status.CANCELLED)
        self.assertTrue(BillCancellation.objects.filter(bill=b2).exists())

        # Partial refund on b1
        resp_ref = client.post(
            reverse("billing:refund", args=[b1.pk]),
            {"amount": "50.00", "refund_method": "cash", "reason": "Item missing"},
        )
        self.assertRedirects(resp_ref, reverse("billing:detail", args=[b1.pk]))
        b1.refresh_from_db()
        self.assertEqual(b1.status, Bill.Status.PARTIAL_REFUND)
        self.assertEqual(b1.total_refunded, Decimal("50.00"))
        self.assertEqual(b1.refundable_balance, Decimal("160.00"))

        # Reports should exclude b2 (cancelled) and subtract 50.00 refund from 210.00 -> 160.00 net
        report_resp = client.get(reverse("reports:sales"))
        self.assertEqual(report_resp.status_code, 200)
        self.assertContains(report_resp, "160.00")

        csv_resp = client.get(reverse("reports:export_csv"))
        self.assertEqual(csv_resp.status_code, 200)
        self.assertIn("text/csv", csv_resp["Content-Type"])
        self.assertTrue(AuditLog.objects.filter(action="BILL_CANCELLED").exists())
        self.assertTrue(AuditLog.objects.filter(action="BILL_REFUNDED").exists())


class ConcurrentBillNumberTest(TransactionTestCase):
    def test_concurrent_bill_number_generation_is_unique(self):
        def _worker(_):
            connections.close_all()
            return generate_unique_bill_number()

        with ThreadPoolExecutor(max_workers=6) as pool:
            numbers = list(pool.map(_worker, range(12)))

        self.assertEqual(len(numbers), 12)
        self.assertEqual(len(set(numbers)), 12)
