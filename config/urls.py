from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("django-admin/", admin.site.urls),
    path("", include("accounts.urls")),
    path("categories/", include("categories.urls")),
    path("products/", include("products.urls")),
    path("billing/", include("billing.urls")),
    path("reports/", include("reports.urls")),
    path("settings/", include("shop_settings.urls")),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
