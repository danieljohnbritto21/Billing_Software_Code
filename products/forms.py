import os
from decimal import Decimal

from django import forms
from django.core.files.uploadedfile import UploadedFile
from PIL import Image, UnidentifiedImageError

from categories.models import Category
from products.models import Product

MAX_IMAGE_SIZE_BYTES = 5 * 1024 * 1024  # 5 MB
ALLOWED_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
ALLOWED_PIL_FORMATS = {"JPEG", "PNG", "WEBP"}


class ProductForm(forms.ModelForm):
    remove_image = forms.BooleanField(required=False, widget=forms.HiddenInput())

    class Meta:
        model = Product
        fields = [
            "name",
            "category",
            "description",
            "image",
            "selling_price",
            "discount_type",
            "discount_value",
            "gst_percentage",
            "gst_inclusive",
            "is_active",
        ]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g., Classic Veg Burger"}),
            "category": forms.Select(attrs={"class": "form-control"}),
            "description": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
            "image": forms.FileInput(
                attrs={
                    "class": "image-file-input",
                    "accept": ".jpg,.jpeg,.png,.webp,image/jpeg,image/png,image/webp",
                }
            ),
            "selling_price": forms.NumberInput(attrs={"class": "form-control", "step": "0.01", "min": "0.01"}),
            "discount_type": forms.Select(attrs={"class": "form-control"}),
            "discount_value": forms.NumberInput(attrs={"class": "form-control", "step": "0.01", "min": "0.00"}),
            "gst_percentage": forms.NumberInput(
                attrs={"class": "form-control", "step": "0.01", "min": "0", "max": "100"}
            ),
            "gst_inclusive": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = Category.objects.order_by("name")

    def clean_image(self):
        image = self.cleaned_data.get("image")
        if not image or not isinstance(image, UploadedFile):
            return image

        if image.size > MAX_IMAGE_SIZE_BYTES:
            raise forms.ValidationError("Image file size must not exceed 5 MB.")

        ext = os.path.splitext(image.name or "")[1].lower()
        if ext not in ALLOWED_IMAGE_EXTENSIONS:
            raise forms.ValidationError("Only JPG, JPEG, PNG, and WEBP image files are allowed.")

        try:
            image.seek(0)
            with Image.open(image) as img:
                img.verify()
                fmt = (img.format or "").upper()
            if fmt not in ALLOWED_PIL_FORMATS:
                raise forms.ValidationError("Invalid image format. Allowed formats: JPG, PNG, WEBP.")
            image.seek(0)
        except (UnidentifiedImageError, OSError, ValueError) as exc:
            raise forms.ValidationError("Uploaded file is not a valid image.") from exc

        return image

    def clean_selling_price(self):
        price = self.cleaned_data["selling_price"]
        if price is None or price <= Decimal("0.00"):
            raise forms.ValidationError("Selling price must be greater than zero.")
        return price

    def clean_discount_value(self):
        val = self.cleaned_data.get("discount_value")
        if val is None:
            return Decimal("0.00")
        if val < Decimal("0.00"):
            raise forms.ValidationError("Discount value cannot be negative.")
        return val

    def clean_gst_percentage(self):
        gst = self.cleaned_data["gst_percentage"]
        if gst is None or gst < Decimal("0.00") or gst > Decimal("100.00"):
            raise forms.ValidationError("GST percentage must be between 0 and 100.")
        return gst

    def clean(self):
        cleaned = super().clean()
        name = (cleaned.get("name") or "").strip()
        category = cleaned.get("category")
        if name and category:
            cleaned["name"] = name
            qs = Product.objects.filter(category=category, name__iexact=name)
            if self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                self.add_error("name", "This product already exists in the selected category.")

        selling_price = cleaned.get("selling_price")
        discount_type = cleaned.get("discount_type") or Product.DiscountType.NONE
        discount_value = cleaned.get("discount_value") or Decimal("0.00")

        if discount_type == Product.DiscountType.NONE:
            cleaned["discount_value"] = Decimal("0.00")
        elif discount_type == Product.DiscountType.PERCENT:
            if discount_value > Decimal("100.00"):
                self.add_error("discount_value", "Percentage discount cannot exceed 100%.")
        elif discount_type == Product.DiscountType.AMOUNT:
            if selling_price is not None and discount_value > selling_price:
                self.add_error("discount_value", "Fixed discount cannot exceed the product's selling price.")

        return cleaned

    def save(self, commit=True):
        product = super().save(commit=False)
        uploaded = self.cleaned_data.get("image")
        if isinstance(uploaded, UploadedFile):
            uploaded.seek(0)
            raw_bytes = uploaded.read()
            uploaded.seek(0)
            ext = os.path.splitext(uploaded.name or "")[1].lower()
            ctype_map = {
                ".jpg": "image/jpeg",
                ".jpeg": "image/jpeg",
                ".png": "image/png",
                ".webp": "image/webp",
            }
            product.image_data = raw_bytes
            product.image_content_type = ctype_map.get(ext, "image/jpeg")
        elif self.cleaned_data.get("remove_image"):
            product.image = None
            product.image_data = None
            product.image_content_type = ""
        if commit:
            product.save()
        return product
