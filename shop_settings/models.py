from decimal import Decimal

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


class ShopSettings(models.Model):
    """Singleton shop configuration for receipts, GST, and cashier permissions."""

    shop_name = models.CharField(max_length=160, default="Spice & Flame Kitchen")
    logo = models.ImageField(upload_to="shop_logo/", blank=True, null=True)
    address = models.TextField(default="123 Main Market Road, City Center")
    phone = models.CharField(max_length=30, default="+91 98765 43210")
    gstin = models.CharField(max_length=20, blank=True, default="")
    shop_state = models.CharField(max_length=60, default="Karnataka")
    enable_gst = models.BooleanField(default=True)
    enable_cash = models.BooleanField(default=True)
    enable_upi = models.BooleanField(default=True)
    enable_card = models.BooleanField(default=True)
    enable_bank_transfer = models.BooleanField(default=True)
    allow_cashier_discount = models.BooleanField(default=False)
    max_cashier_discount_percent = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("20.00"),
        validators=[
            MinValueValidator(Decimal("0.00")),
            MaxValueValidator(Decimal("100.00")),
        ],
    )
    currency_symbol = models.CharField(max_length=8, default="₹")
    receipt_footer_message = models.CharField(
        max_length=255,
        default="Thank you for dining with us! Please visit again.",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Shop Settings"
        verbose_name_plural = "Shop Settings"

    @classmethod
    def get_settings(cls) -> "ShopSettings":
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def get_enabled_payment_methods(self) -> list[tuple[str, str]]:
        methods = []
        if self.enable_cash:
            methods.append(("cash", "Cash"))
        if self.enable_upi:
            methods.append(("upi", "UPI"))
        if self.enable_card:
            methods.append(("card", "Card"))
        if self.enable_bank_transfer:
            methods.append(("bank_transfer", "Bank Transfer"))
        return methods

    def __str__(self) -> str:
        return self.shop_name
