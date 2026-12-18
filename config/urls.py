from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.http import HttpResponse
from django.urls import include, path

from products.views import product_media_fallback


def robots_txt(request):
    return HttpResponse("User-agent: *\nDisallow: /\n", content_type="text/plain")


urlpatterns = [
    path("robots.txt", robots_txt, name="robots_txt"),
    path("django-admin/", admin.site.urls),
    path("", include("accounts.urls")),
    path("categories/", include("categories.urls")),
    path("products/", include("products.urls")),
    path("billing/", include("billing.urls")),
    path("reports/", include("reports.urls")),
    path("settings/", include("shop_settings.urls")),
    path("media/products/<str:filename>", product_media_fallback, name="product_media_fallback"),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
