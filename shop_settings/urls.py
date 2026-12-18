from django.urls import path

from shop_settings import views

app_name = "shop_settings"

urlpatterns = [
    path("", views.shop_settings_view, name="edit"),
]
