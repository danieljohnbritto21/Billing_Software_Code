from django.contrib import messages
from django.shortcuts import redirect, render

from accounts.permissions import admin_required, log_audit
from shop_settings.forms import ShopSettingsForm
from shop_settings.models import ShopSettings


@admin_required
def shop_settings_view(request):
    settings_obj = ShopSettings.get_settings()
    form = ShopSettingsForm(request.POST or None, request.FILES or None, instance=settings_obj)
    if request.method == "POST" and form.is_valid():
        settings_obj = form.save()
        log_audit(
            request.user,
            "SHOP_SETTINGS_UPDATED",
            "ShopSettings",
            settings_obj.pk,
            f"Updated shop settings (GST={settings_obj.enable_gst}, CashierDiscount={settings_obj.allow_cashier_discount})",
            request=request,
        )
        messages.success(request, "Shop settings saved successfully.")
        return redirect("shop_settings:edit")
    return render(
        request,
        "shop_settings/settings_form.html",
        {"form": form, "settings_obj": settings_obj},
    )
