from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models

from products.models import Product


class BillSequence(models.Model):
    """Per-day sequence counter for concurrency-safe unique bill numbers."""

    date_key = models.CharField(max_length=8, unique=True)  # YYYYMMDD
    last_number = models.PositiveIntegerField(default=0)

    def __str__(self) -> str:
        return f"{self.date_key}: {self.last_number}"


class Bill(models.Model):
    """Completed, cancelled, or refunded customer bill."""

    class OrderType(models.TextChoices):
        DINE_IN = "dine_in", "Dine-in"
        TAKEAWAY = "takeaway", "Takeaway"

    class TaxType(models.TextChoices):
        INTRASTATE = "intrastate", "Intrastate (CGST + SGST)"
        INTERSTATE = "interstate", "Interstate (IGST)"
        NONE = "none", "No GST"

    class PaymentMethod(models.TextChoices):
        CASH = "cash", "Cash"
        UPI = "upi", "UPI"
        CARD = "card", "Card"
        BANK_TRANSFER = "bank_transfer", "Bank Transfer"

    class Status(models.TextChoices):
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"
        PARTIAL_REFUND = "partial_refund", "Partially Refunded"
        REFUNDED = "refunded", "Refunded"

    class DiscountType(models.TextChoices):
        NONE = "none", "None"
        AMOUNT = "amount", "Flat Amount"
        PERCENT = "percent", "Percentage"

    bill_number = models.CharField(max_length=32, unique=True, db_index=True)
    cashier = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="bills",
    )
    order_type = models.CharField(
        max_length=20,
        choices=OrderType.choices,
        default=OrderType.DINE_IN,
        db_index=True,
    )
    table_number = models.CharField(max_length=20, blank=True, default="")
    tax_type = models.CharField(
        max_length=20,
        choices=TaxType.choices,
        default=TaxType.INTRASTATE,
    )
    customer_state = models.CharField(max_length=60, blank=True, default="")

    gross_subtotal = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    discount_type = models.CharField(
        max_length=15,
        choices=DiscountType.choices,
        default=DiscountType.NONE,
    )
    discount_value = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))
    discount_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    taxable_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))

    cgst_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    sgst_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    igst_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    total_gst = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    grand_total = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))

    payment_method = models.CharField(
        max_length=20,
        choices=PaymentMethod.choices,
        default=PaymentMethod.CASH,
        db_index=True,
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.COMPLETED,
        db_index=True,
    )
    idempotency_key = models.CharField(max_length=64, unique=True, null=True, blank=True)
    notes = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["created_at", "status"]),
            models.Index(fields=["cashier", "created_at"]),
            models.Index(fields=["payment_method", "created_at"]),
        ]

    @property
    def total_refunded(self) -> Decimal:
        agg = self.refunds.aggregate(total=models.Sum("amount"))
        return agg["total"] or Decimal("0.00")

    @property
    def refundable_balance(self) -> Decimal:
        if self.status == self.Status.CANCELLED:
            return Decimal("0.00")
        return max(Decimal("0.00"), self.grand_total - self.total_refunded)

    def __str__(self) -> str:
        return f"{self.bill_number} - {self.grand_total}"


class BillItem(models.Model):
    """Immutable snapshot of a product line item on a saved bill."""

    bill = models.ForeignKey(Bill, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey(
        Product,
        on_delete=models.PROTECT,
        related_name="bill_items",
    )
    product_name = models.CharField(max_length=160)
    category_name = models.CharField(max_length=120)
    original_unit_price = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))
    discount_type = models.CharField(max_length=15, default="none")
    discount_value = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))
    discount_per_unit = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))
    discounted_unit_price = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))
    unit_price = models.DecimalField(max_digits=10, decimal_places=2)
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    gst_percentage = models.DecimalField(max_digits=5, decimal_places=2)
    gst_inclusive = models.BooleanField(default=False)

    line_subtotal = models.DecimalField(max_digits=12, decimal_places=2)
    discount_allocated = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    taxable_value = models.DecimalField(max_digits=12, decimal_places=2)
    cgst_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    sgst_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    igst_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    gst_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    line_total = models.DecimalField(max_digits=12, decimal_places=2)

    class Meta:
        ordering = ["id"]

    def __str__(self) -> str:
        return f"{self.product_name} x{self.quantity}"


class Payment(models.Model):
    """Payment transaction recorded against a bill."""

    class Status(models.TextChoices):
        CONFIRMED = "confirmed", "Confirmed"
        REFUNDED = "refunded", "Refunded"
        CANCELLED = "cancelled", "Cancelled"

    bill = models.ForeignKey(Bill, on_delete=models.CASCADE, related_name="payments")
    method = models.CharField(max_length=20, choices=Bill.PaymentMethod.choices)
    amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.CONFIRMED,
    )
    reference_number = models.CharField(max_length=80, blank=True, default="")
    received_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="received_payments",
    )
    paid_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-paid_at"]

    def __str__(self) -> str:
        return f"{self.bill.bill_number} - {self.get_method_display()} ({self.amount})"


class BillCancellation(models.Model):
    """Audit record when a bill is cancelled by an admin."""

    bill = models.OneToOneField(Bill, on_delete=models.CASCADE, related_name="cancellation")
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="cancelled_bills",
    )
    reason = models.TextField()
    cancelled_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return f"Cancelled {self.bill.bill_number}"


class Refund(models.Model):
    """Partial or full refund processed against a completed bill."""

    bill = models.ForeignKey(Bill, on_delete=models.CASCADE, related_name="refunds")
    amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    reason = models.TextField()
    refund_method = models.CharField(
        max_length=20,
        choices=Bill.PaymentMethod.choices,
        default=Bill.PaymentMethod.CASH,
    )
    processed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="processed_refunds",
    )
    refunded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-refunded_at"]

    def __str__(self) -> str:
        return f"Refund {self.amount} for {self.bill.bill_number}"


class KOTSequence(models.Model):
    """Per-day sequence counter for concurrency-safe unique KOT numbers."""

    date_key = models.CharField(max_length=8, unique=True)  # YYYYMMDD
    last_number = models.PositiveIntegerField(default=0)

    def __str__(self) -> str:
        return f"KOT {self.date_key}: {self.last_number}"


class KOT(models.Model):
    """Kitchen Order Ticket automatically generated 1-to-1 with a completed Bill."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        PREPARING = "preparing", "Preparing"
        READY = "ready", "Ready"
        SERVED = "served", "Served"
        CANCELLED = "cancelled", "Cancelled"

    class PrintStatus(models.TextChoices):
        PENDING = "pending", "Pending"
        PRINTED = "printed", "Printed"
        FAILED = "failed", "Failed"

    kot_number = models.CharField(max_length=32, unique=True, db_index=True)
    bill = models.OneToOneField(
        Bill,
        on_delete=models.CASCADE,
        related_name="kot",
    )
    cashier = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="kots",
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )
    print_status = models.CharField(
        max_length=20,
        choices=PrintStatus.choices,
        default=PrintStatus.PENDING,
        db_index=True,
    )
    printed_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "KOT"
        verbose_name_plural = "KOTs"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["created_at", "status"]),
            models.Index(fields=["cashier", "created_at"]),
            models.Index(fields=["print_status", "created_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.kot_number} ({self.bill.bill_number})"


class KOTItem(models.Model):
    """Immutable kitchen item snapshot (product name and quantity only, no pricing)."""

    kot = models.ForeignKey(KOT, on_delete=models.CASCADE, related_name="items")
    bill_item = models.ForeignKey(
        BillItem,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="kot_items",
    )
    product_name = models.CharField(max_length=160)
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    notes = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        ordering = ["id"]

    def __str__(self) -> str:
        return f"{self.product_name} x{self.quantity}"


class PrintJob(models.Model):
    """Print queue record for combined KOT + Customer Receipt print jobs."""

    class JobType(models.TextChoices):
        COMBINED = "COMBINED", "KOT + Customer Receipt"
        CUSTOMER_RECEIPT = "CUSTOMER_RECEIPT", "Customer Receipt"
        KOT = "KOT", "Kitchen Order Ticket"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        PROCESSING = "processing", "Processing"
        PRINTED = "printed", "Printed"
        FAILED = "failed", "Failed"

    job_type = models.CharField(max_length=24, choices=JobType.choices, db_index=True)
    bill = models.ForeignKey(
        Bill,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="print_jobs",
    )
    kot = models.ForeignKey(
        KOT,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="print_jobs",
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )
    attempts = models.PositiveIntegerField(default=0)
    error_message = models.TextField(blank=True, default="")
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="print_jobs",
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    printed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        ref = self.kot.kot_number if self.kot else (self.bill.bill_number if self.bill else self.pk)
        return f"{self.job_type} - {ref} ({self.status})"
