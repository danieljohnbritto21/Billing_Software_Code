import threading
import time
from decimal import Decimal, ROUND_HALF_UP

from django.db import IntegrityError, OperationalError, transaction
from django.utils import timezone

from accounts.permissions import log_audit
from billing.models import (
    Bill,
    BillCancellation,
    BillItem,
    BillSequence,
    KOT,
    KOTItem,
    KOTSequence,
    Payment,
    PrintJob,
    Refund,
)
from products.models import Product
from shop_settings.models import ShopSettings

TWO_PLACES = Decimal("0.01")
_BILL_SEQ_LOCK = threading.Lock()
_KOT_SEQ_LOCK = threading.Lock()


class BillingValidationError(ValueError):
    """Raised when server-side billing validation fails."""


def q2(value: Decimal) -> Decimal:
    return value.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def generate_unique_bill_number() -> str:
    """Generate a concurrency-safe sequential bill number for today."""
    date_key = timezone.localdate().strftime("%Y%m%d")
    with _BILL_SEQ_LOCK:
        for attempt in range(10):
            try:
                with transaction.atomic():
                    seq, _ = BillSequence.objects.select_for_update().get_or_create(
                        date_key=date_key,
                        defaults={"last_number": 0},
                    )
                    seq.last_number += 1
                    seq.save(update_fields=["last_number"])
                    return f"INV-{date_key}-{seq.last_number:04d}"
            except (IntegrityError, OperationalError):
                time.sleep(0.02 * (attempt + 1))
                continue
    raise BillingValidationError("Unable to allocate unique bill number. Please retry.")


def generate_unique_kot_number() -> str:
    """Generate a concurrency-safe sequential KOT number for today."""
    date_key = timezone.localdate().strftime("%Y%m%d")
    with _KOT_SEQ_LOCK:
        for attempt in range(10):
            try:
                with transaction.atomic():
                    seq, _ = KOTSequence.objects.select_for_update().get_or_create(
                        date_key=date_key,
                        defaults={"last_number": 0},
                    )
                    seq.last_number += 1
                    seq.save(update_fields=["last_number"])
                    return f"KOT-{date_key}-{seq.last_number:04d}"
            except (IntegrityError, OperationalError):
                time.sleep(0.02 * (attempt + 1))
                continue
    raise BillingValidationError("Unable to allocate unique KOT number. Please retry.")


def create_bill_from_payload(
    *,
    user,
    items_payload: list[dict],
    order_type: str,
    table_number: str = "",
    payment_method: str = "",
    payment_reference: str = "",
    discount_type: str = Bill.DiscountType.NONE,
    discount_value: Decimal | str | int | float = Decimal("0.00"),
    customer_state: str = "",
    notes: str = "",
    idempotency_key: str | None = None,
    request=None,
) -> tuple[Bill, bool]:
    """
    Validate all inputs server-side, compute authoritative Decimal product discounts,
    GST (inclusive/exclusive, CGST+SGST/IGST), and persist Bill, BillItem, Payment atomically.
    """
    if idempotency_key:
        existing = Bill.objects.filter(idempotency_key=idempotency_key).first()
        if existing is not None:
            return existing, False

    if not items_payload:
        raise BillingValidationError("Cart cannot be empty.")

    if order_type not in Bill.OrderType.values:
        raise BillingValidationError("Invalid order type.")

    table_number = (table_number or "").strip()
    if order_type == Bill.OrderType.DINE_IN and not table_number:
        raise BillingValidationError("Table number is required for dine-in orders.")
    if order_type == Bill.OrderType.TAKEAWAY:
        table_number = ""

    shop_settings = ShopSettings.get_settings()
    enabled_methods = {code for code, _ in shop_settings.get_enabled_payment_methods()}
    if not payment_method:
        raise BillingValidationError("Please select a payment method.")
    if payment_method not in Bill.PaymentMethod.values:
        raise BillingValidationError("Invalid payment method.")
    if payment_method not in enabled_methods:
        raise BillingValidationError("Selected payment method is disabled by Admin settings.")

    if discount_type not in Bill.DiscountType.values:
        raise BillingValidationError("Invalid discount type.")

    try:
        bill_discount_val = Decimal(str(discount_value or "0"))
    except Exception as exc:
        raise BillingValidationError("Invalid discount value.") from exc

    if bill_discount_val < Decimal("0.00"):
        raise BillingValidationError("Discount cannot be negative.")

    # Aggregate quantities per product_id
    qty_by_product: dict[int, int] = {}
    for entry in items_payload:
        try:
            pid = int(entry.get("product_id"))
            qty = int(entry.get("quantity", 0))
        except (TypeError, ValueError) as exc:
            raise BillingValidationError("Invalid product or quantity in cart.") from exc
        if qty < 1:
            raise BillingValidationError("Item quantity must be at least 1.")
        qty_by_product[pid] = qty_by_product.get(pid, 0) + qty

    products = {
        p.id: p
        for p in Product.objects.select_related("category").filter(id__in=qty_by_product.keys())
    }
    if len(products) != len(qty_by_product):
        raise BillingValidationError("One or more selected products do not exist.")

    for product in products.values():
        if not product.is_active or not product.category.is_active:
            raise BillingValidationError(f"Product '{product.name}' is currently inactive and cannot be billed.")

    # Compute Admin-configured product pricing & product-level discounts
    line_drafts = []
    gross_subtotal = Decimal("0.00")
    product_discount_total = Decimal("0.00")
    after_product_discount_total = Decimal("0.00")

    for pid, qty in qty_by_product.items():
        product = products[pid]
        orig_unit = q2(product.selling_price)
        disc_per_unit = product.get_discount_amount_per_unit()
        disc_unit_price = q2(orig_unit - disc_per_unit)

        line_gross = q2(orig_unit * qty)
        line_prod_disc = q2(disc_per_unit * qty)
        line_after_prod_disc = q2(line_gross - line_prod_disc)

        gross_subtotal += line_gross
        product_discount_total += line_prod_disc
        after_product_discount_total += line_after_prod_disc

        line_drafts.append(
            {
                "product": product,
                "quantity": qty,
                "orig_unit": orig_unit,
                "disc_per_unit": disc_per_unit,
                "disc_unit_price": disc_unit_price,
                "line_gross": line_gross,
                "line_prod_disc": line_prod_disc,
                "line_after_prod_disc": line_after_prod_disc,
            }
        )

    # Optional bill-level discount (if enabled by Admin)
    extra_bill_discount = Decimal("0.00")
    if discount_type == Bill.DiscountType.PERCENT:
        if bill_discount_val > Decimal("100.00"):
            raise BillingValidationError("Discount percentage cannot exceed 100%.")
        extra_bill_discount = q2(after_product_discount_total * bill_discount_val / Decimal("100.00"))
    elif discount_type == Bill.DiscountType.AMOUNT:
        if bill_discount_val > after_product_discount_total:
            raise BillingValidationError("Discount amount cannot exceed subtotal after product discounts.")
        extra_bill_discount = q2(bill_discount_val)
    else:
        bill_discount_val = Decimal("0.00")

    if extra_bill_discount > Decimal("0.00") and not user.is_admin_role:
        if not shop_settings.allow_cashier_discount:
            raise BillingValidationError("Additional cashier bill discounts are disabled by admin settings.")
        if after_product_discount_total > Decimal("0.00"):
            effective_pct = (extra_bill_discount * Decimal("100.00")) / after_product_discount_total
            if effective_pct > shop_settings.max_cashier_discount_percent + Decimal("0.01"):
                raise BillingValidationError(
                    f"Discount exceeds maximum allowed cashier limit ({shop_settings.max_cashier_discount_percent}%)."
                )

    total_discount_amount = q2(product_discount_total + extra_bill_discount)

    # Determine GST applicability
    customer_state = (customer_state or "").strip()
    if not shop_settings.enable_gst:
        tax_type = Bill.TaxType.NONE
    elif customer_state and customer_state.lower() != (shop_settings.shop_state or "").strip().lower():
        tax_type = Bill.TaxType.INTERSTATE
    else:
        tax_type = Bill.TaxType.INTRASTATE

    total_taxable = Decimal("0.00")
    total_cgst = Decimal("0.00")
    total_sgst = Decimal("0.00")
    total_igst = Decimal("0.00")
    allocated_extra_so_far = Decimal("0.00")
    bill_items_to_create = []

    for idx, draft in enumerate(line_drafts):
        product = draft["product"]
        line_after_prod = draft["line_after_prod_disc"]

        if extra_bill_discount > Decimal("0.00") and after_product_discount_total > Decimal("0.00"):
            if idx == len(line_drafts) - 1:
                item_extra_disc = q2(extra_bill_discount - allocated_extra_so_far)
            else:
                item_extra_disc = q2((line_after_prod / after_product_discount_total) * extra_bill_discount)
                allocated_extra_so_far += item_extra_disc
        else:
            item_extra_disc = Decimal("0.00")

        total_item_disc = q2(draft["line_prod_disc"] + item_extra_disc)
        net_item_amount = q2(draft["line_gross"] - total_item_disc)

        gst_pct = product.gst_percentage if tax_type != Bill.TaxType.NONE else Decimal("0.00")
        if tax_type == Bill.TaxType.NONE or gst_pct == Decimal("0.00"):
            item_taxable = net_item_amount
            item_gst = Decimal("0.00")
        elif product.gst_inclusive:
            divisor = Decimal("1.00") + (gst_pct / Decimal("100.00"))
            item_taxable = q2(net_item_amount / divisor)
            item_gst = q2(net_item_amount - item_taxable)
        else:
            item_taxable = net_item_amount
            item_gst = q2(item_taxable * gst_pct / Decimal("100.00"))

        if tax_type == Bill.TaxType.INTRASTATE:
            item_cgst = q2(item_gst / Decimal("2"))
            item_sgst = q2(item_gst - item_cgst)
            item_igst = Decimal("0.00")
        elif tax_type == Bill.TaxType.INTERSTATE:
            item_cgst = Decimal("0.00")
            item_sgst = Decimal("0.00")
            item_igst = item_gst
        else:
            item_cgst = Decimal("0.00")
            item_sgst = Decimal("0.00")
            item_igst = Decimal("0.00")

        total_taxable += item_taxable
        total_cgst += item_cgst
        total_sgst += item_sgst
        total_igst += item_igst

        bill_items_to_create.append(
            BillItem(
                product=product,
                product_name=product.name,
                category_name=product.category.name,
                original_unit_price=draft["orig_unit"],
                discount_type=product.discount_type,
                discount_value=product.discount_value,
                discount_per_unit=draft["disc_per_unit"],
                discounted_unit_price=draft["disc_unit_price"],
                unit_price=draft["disc_unit_price"],
                quantity=draft["quantity"],
                gst_percentage=gst_pct,
                gst_inclusive=product.gst_inclusive,
                line_subtotal=draft["line_gross"],
                discount_allocated=total_item_disc,
                taxable_value=item_taxable,
                cgst_amount=item_cgst,
                sgst_amount=item_sgst,
                igst_amount=item_igst,
                gst_amount=item_gst,
                line_total=q2(item_taxable + item_gst),
            )
        )

    total_taxable = q2(total_taxable)
    total_gst = q2(total_cgst + total_sgst + total_igst)
    grand_total = q2(total_taxable + total_gst)

    with transaction.atomic():
        if idempotency_key:
            existing = Bill.objects.filter(idempotency_key=idempotency_key).first()
            if existing is not None:
                return existing, False

        bill_number = generate_unique_bill_number()
        bill = Bill.objects.create(
            bill_number=bill_number,
            cashier=user,
            order_type=order_type,
            table_number=table_number,
            tax_type=tax_type,
            customer_state=customer_state,
            gross_subtotal=q2(gross_subtotal),
            discount_type=discount_type,
            discount_value=bill_discount_val,
            discount_amount=total_discount_amount,
            taxable_amount=total_taxable,
            cgst_amount=total_cgst,
            sgst_amount=total_sgst,
            igst_amount=total_igst,
            total_gst=total_gst,
            grand_total=grand_total,
            payment_method=payment_method,
            status=Bill.Status.COMPLETED,
            idempotency_key=idempotency_key or None,
            notes=(notes or "").strip(),
        )
        for item in bill_items_to_create:
            item.bill = bill
        saved_items = BillItem.objects.bulk_create(bill_items_to_create)

        Payment.objects.create(
            bill=bill,
            method=payment_method,
            amount=grand_total,
            status=Payment.Status.CONFIRMED,
            reference_number=(payment_reference or "").strip(),
            received_by=user,
        )

        # Automatically generate exactly one KOT linked 1-to-1 with the completed Bill
        kot_number = generate_unique_kot_number()
        kot = KOT.objects.create(
            kot_number=kot_number,
            bill=bill,
            cashier=user,
            status=KOT.Status.PENDING,
            print_status=KOT.PrintStatus.PENDING,
            notes=bill.notes,
        )
        kot_items = [
            KOTItem(
                kot=kot,
                bill_item=bi,
                product_name=bi.product_name,
                quantity=bi.quantity,
            )
            for bi in saved_items
        ]
        KOTItem.objects.bulk_create(kot_items)

        # Enqueue one combined print job: KOT first, Customer Receipt immediately below
        PrintJob.objects.create(
            job_type=PrintJob.JobType.COMBINED,
            bill=bill,
            kot=kot,
            status=PrintJob.Status.PENDING,
            requested_by=user,
        )
        log_audit(
            user,
            "KOT_CREATED",
            "KOT",
            kot.kot_number,
            f"Auto-generated {kot.kot_number} for {bill.bill_number} ({len(kot_items)} item(s))",
            request=request,
        )

    return bill, True


def cancel_bill(*, bill: Bill, admin_user, reason: str, request=None) -> BillCancellation:
    if not admin_user.is_admin_role:
        raise BillingValidationError("Only admins can cancel bills.")
    reason = (reason or "").strip()
    if not reason:
        raise BillingValidationError("Cancellation reason is required.")
    if bill.status == Bill.Status.CANCELLED:
        raise BillingValidationError("Bill is already cancelled.")
    if bill.total_refunded > Decimal("0.00"):
        raise BillingValidationError("Cannot cancel a bill that already has refunds.")

    with transaction.atomic():
        bill.status = Bill.Status.CANCELLED
        bill.save(update_fields=["status", "updated_at"])
        bill.payments.update(status=Payment.Status.CANCELLED)
        if hasattr(bill, "kot") and bill.kot.status != KOT.Status.CANCELLED:
            bill.kot.status = KOT.Status.CANCELLED
            bill.kot.save(update_fields=["status", "updated_at"])
        cancellation = BillCancellation.objects.create(
            bill=bill,
            cancelled_by=admin_user,
            reason=reason,
        )
        log_audit(
            admin_user,
            "BILL_CANCELLED",
            "Bill",
            bill.bill_number,
            f"Cancelled {bill.bill_number}: {reason}",
            request=request,
        )
    return cancellation


def process_refund(
    *,
    bill: Bill,
    admin_user,
    amount: Decimal | str,
    refund_method: str,
    reason: str,
    request=None,
) -> Refund:
    if not admin_user.is_admin_role:
        raise BillingValidationError("Only admins can process refunds.")
    if bill.status == Bill.Status.CANCELLED:
        raise BillingValidationError("Cannot refund a cancelled bill.")
    reason = (reason or "").strip()
    if not reason:
        raise BillingValidationError("Refund reason is required.")
    if refund_method not in Bill.PaymentMethod.values:
        raise BillingValidationError("Invalid refund method.")

    try:
        refund_amount = q2(Decimal(str(amount)))
    except Exception as exc:
        raise BillingValidationError("Invalid refund amount.") from exc

    if refund_amount <= Decimal("0.00"):
        raise BillingValidationError("Refund amount must be greater than zero.")
    if refund_amount > bill.refundable_balance:
        raise BillingValidationError(
            f"Refund amount exceeds refundable balance ({bill.refundable_balance})."
        )

    with transaction.atomic():
        refund = Refund.objects.create(
            bill=bill,
            amount=refund_amount,
            reason=reason,
            refund_method=refund_method,
            processed_by=admin_user,
        )
        remaining = bill.refundable_balance
        bill.status = Bill.Status.REFUNDED if remaining == Decimal("0.00") else Bill.Status.PARTIAL_REFUND
        bill.save(update_fields=["status", "updated_at"])
        if remaining == Decimal("0.00"):
            bill.payments.update(status=Payment.Status.REFUNDED)
        log_audit(
            admin_user,
            "BILL_REFUNDED",
            "Bill",
            bill.bill_number,
            f"Refunded {refund_amount} via {refund_method}: {reason}",
            request=request,
        )
    return refund


def update_kot_status(*, kot: KOT, user, new_status: str, request=None) -> KOT:
    if not user.is_admin_role:
        raise BillingValidationError("Only admins can change KOT kitchen status.")
    if new_status not in KOT.Status.values:
        raise BillingValidationError("Invalid KOT status.")
    old_status = kot.status
    if old_status == new_status:
        return kot
    with transaction.atomic():
        kot.status = new_status
        kot.save(update_fields=["status", "updated_at"])
        log_audit(
            user,
            "KOT_STATUS_UPDATED",
            "KOT",
            kot.kot_number,
            f"{kot.kot_number} status changed from {old_status} to {new_status}",
            request=request,
        )
    return kot


def mark_kot_printed(*, kot: KOT, user, request=None) -> KOT:
    now = timezone.now()
    with transaction.atomic():
        kot.print_status = KOT.PrintStatus.PRINTED
        kot.printed_at = now
        kot.save(update_fields=["print_status", "printed_at", "updated_at"])
        job = kot.print_jobs.filter(job_type=PrintJob.JobType.KOT).order_by("-created_at").first()
        if job:
            job.status = PrintJob.Status.PRINTED
            job.attempts += 1
            job.printed_at = now
            job.error_message = ""
            job.save(update_fields=["status", "attempts", "printed_at", "error_message"])
        else:
            PrintJob.objects.create(
                job_type=PrintJob.JobType.KOT,
                bill=kot.bill,
                kot=kot,
                status=PrintJob.Status.PRINTED,
                attempts=1,
                printed_at=now,
                requested_by=user,
            )
    return kot


def mark_kot_print_failed(*, kot: KOT, error_message: str = "") -> KOT:
    with transaction.atomic():
        kot.print_status = KOT.PrintStatus.FAILED
        kot.save(update_fields=["print_status", "updated_at"])
        job = kot.print_jobs.filter(job_type=PrintJob.JobType.KOT).order_by("-created_at").first()
        if job:
            job.status = PrintJob.Status.FAILED
            job.attempts += 1
            job.error_message = (error_message or "Print failed")[:500]
            job.save(update_fields=["status", "attempts", "error_message"])
    return kot


def requeue_kot_print(*, kot: KOT, user, request=None) -> PrintJob:
    with transaction.atomic():
        kot.print_status = KOT.PrintStatus.PENDING
        kot.save(update_fields=["print_status", "updated_at"])
        job = PrintJob.objects.create(
            job_type=PrintJob.JobType.KOT,
            bill=kot.bill,
            kot=kot,
            status=PrintJob.Status.PENDING,
            requested_by=user,
        )
        log_audit(
            user,
            "KOT_REPRINT_QUEUED",
            "KOT",
            kot.kot_number,
            f"Queued reprint job #{job.pk} for {kot.kot_number}",
            request=request,
        )
    return job


def update_combined_print_status(
    *,
    bill: Bill,
    user,
    status: str,
    error_message: str = "",
    request=None,
) -> PrintJob:
    """Update the combined KOT + Customer Receipt PrintJob status safely without duplicating Bill or KOT."""
    if status not in PrintJob.Status.values:
        raise BillingValidationError("Invalid print job status.")
    now = timezone.now()
    kot = getattr(bill, "kot", None)
    with transaction.atomic():
        job = (
            bill.print_jobs.filter(job_type=PrintJob.JobType.COMBINED)
            .order_by("-created_at")
            .first()
        )
        if not job:
            job = PrintJob.objects.create(
                job_type=PrintJob.JobType.COMBINED,
                bill=bill,
                kot=kot,
                status=PrintJob.Status.PENDING,
                requested_by=user,
            )

        job.status = status
        if status == PrintJob.Status.PROCESSING:
            job.attempts += 1
            job.error_message = ""
        elif status == PrintJob.Status.PRINTED:
            if job.attempts == 0:
                job.attempts = 1
            job.printed_at = now
            job.error_message = ""
            if kot:
                kot.print_status = KOT.PrintStatus.PRINTED
                kot.printed_at = now
                kot.save(update_fields=["print_status", "printed_at", "updated_at"])
        elif status == PrintJob.Status.FAILED:
            if job.attempts == 0:
                job.attempts = 1
            job.error_message = (error_message or "Printing failed")[:500]
            if kot:
                kot.print_status = KOT.PrintStatus.FAILED
                kot.save(update_fields=["print_status", "updated_at"])
            log_audit(
                user,
                "PRINT_JOB_FAILED",
                "Bill",
                bill.bill_number,
                f"Combined print job #{job.pk} failed: {job.error_message}",
                request=request,
            )

        job.save(update_fields=["status", "attempts", "printed_at", "error_message"])
    return job
