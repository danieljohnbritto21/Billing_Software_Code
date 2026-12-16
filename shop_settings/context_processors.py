from shop_settings.models import ShopSettings


def shop_settings_context(request):
    try:
        settings_obj = ShopSettings.get_settings()
    except Exception:
        settings_obj = None
    return {"shop_settings": settings_obj}
