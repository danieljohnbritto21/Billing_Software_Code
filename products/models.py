import os
import uuid
from decimal import Decimal, ROUND_HALF_UP

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from categories.models import Category

TWO_PLACES = Decimal("0.01")


def _q2(val: Decimal) -> Decimal:
    return val.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def product_image_upload_to(instance, filename: str) -> str:
    """Generate a safe UUID filename under media/products/."""
    ext = os.path.splitext(filename or "")[1].lower()
    if ext not in {".jpg", ".jpeg", ".png", ".webp"}:
        ext = ".jpg"
    return f"products/{uuid.uuid4().hex}{ext}"


class Product(models.Model):
    """Menu item with Admin-controlled pricing, discount, GST, and optional image."""

    class DiscountType(models.TextChoices):
        NONE = "none", "No Discount"
        AMOUNT = "amount", "Fixed Amount"
        PERCENT = "percent", "Percentage (%)"

    name = models.CharField(max_length=160)
    category = models.ForeignKey(
        Category,
        on_delete=models.PROTECT,
        related_name="products",
    )
    description = models.TextField(blank=True, default="")
    image = models.ImageField(
        upload_to=product_image_upload_to,
        blank=True,
        null=True,
    )
    image_data = models.BinaryField(blank=True, null=True)
    image_content_type = models.CharField(max_length=50, blank=True, default="")
    selling_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    discount_type = models.CharField(
        max_length=15,
        choices=DiscountType.choices,
        default=DiscountType.NONE,
    )
    discount_value = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    gst_percentage = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("5.00"),
        validators=[
            MinValueValidator(Decimal("0.00")),
            MaxValueValidator(Decimal("100.00")),
        ],
    )
    gst_inclusive = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["category__name", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["category", "name"],
                name="unique_product_name_per_category",
            )
        ]
        indexes = [
            models.Index(fields=["is_active", "category"]),
            models.Index(fields=["name"]),
        ]

    def get_discount_amount_per_unit(self) -> Decimal:
        price = self.selling_price or Decimal("0.00")
        val = self.discount_value or Decimal("0.00")
        if self.discount_type == self.DiscountType.PERCENT:
            pct = min(max(val, Decimal("0.00")), Decimal("100.00"))
            return _q2(price * pct / Decimal("100.00"))
        if self.discount_type == self.DiscountType.AMOUNT:
            return _q2(min(max(val, Decimal("0.00")), price))
        return Decimal("0.00")

    def get_discounted_price_per_unit(self) -> Decimal:
        return _q2((self.selling_price or Decimal("0.00")) - self.get_discount_amount_per_unit())

    def get_pricing_breakdown(self, enable_gst: bool = True) -> dict:
        original_price = _q2(self.selling_price or Decimal("0.00"))
        discount_amount = self.get_discount_amount_per_unit()
        discounted_price = _q2(original_price - discount_amount)
        gst_pct = (self.gst_percentage or Decimal("0.00")) if enable_gst else Decimal("0.00")

        if self.gst_inclusive and gst_pct > Decimal("0.00"):
            final_price = discounted_price
            divisor = Decimal("1.00") + (gst_pct / Decimal("100.00"))
            taxable_price = _q2(final_price / divisor)
            gst_amount = _q2(final_price - taxable_price)
        else:
            taxable_price = discounted_price
            gst_amount = _q2(taxable_price * gst_pct / Decimal("100.00"))
            final_price = _q2(taxable_price + gst_amount)

        return {
            "original_price": original_price,
            "discount_amount": discount_amount,
            "discounted_price": discounted_price,
            "taxable_price": taxable_price,
            "gst_amount": gst_amount,
            "final_price": final_price,
        }

    def get_image_url(self) -> str | None:
        if self.image_data:
            ts = int(self.updated_at.timestamp()) if self.updated_at else 0
            return f"/products/{self.pk}/image/?v={ts}"
        if self.image:
            return self.image.url
        return None

    def __str__(self) -> str:
        return f"{self.name} ({self.category.name})"
