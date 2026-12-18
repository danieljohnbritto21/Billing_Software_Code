from django import forms

from shop_settings.models import ShopSettings


class ShopSettingsForm(forms.ModelForm):
    class Meta:
        model = ShopSettings
        fields = [
            "shop_name",
            "logo",
            "address",
            "phone",
            "gstin",
            "shop_state",
            "enable_gst",
            "enable_cash",
            "enable_upi",
            "enable_card",
            "enable_bank_transfer",
            "allow_cashier_discount",
            "max_cashier_discount_percent",
            "currency_symbol",
            "receipt_footer_message",
        ]
        widgets = {
            "shop_name": forms.TextInput(attrs={"class": "form-control"}),
            "logo": forms.ClearableFileInput(attrs={"class": "form-control"}),
            "address": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
            "phone": forms.TextInput(attrs={"class": "form-control"}),
            "gstin": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g., 29ABCDE1234F1Z5"}),
            "shop_state": forms.TextInput(attrs={"class": "form-control"}),
            "enable_gst": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "enable_cash": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "enable_upi": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "enable_card": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "enable_bank_transfer": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "allow_cashier_discount": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "max_cashier_discount_percent": forms.NumberInput(
                attrs={"class": "form-control", "step": "0.01", "min": "0", "max": "100"}
            ),
            "currency_symbol": forms.TextInput(attrs={"class": "form-control"}),
            "receipt_footer_message": forms.TextInput(attrs={"class": "form-control"}),
        }

    def clean(self):
        cleaned = super().clean()
        if not any(
            [
                cleaned.get("enable_cash"),
                cleaned.get("enable_upi"),
                cleaned.get("enable_card"),
                cleaned.get("enable_bank_transfer"),
            ]
        ):
            raise forms.ValidationError("At least one payment method must remain enabled for Cashiers.")
        return cleaned
