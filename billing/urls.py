from django.urls import path

from billing import views

app_name = "billing"

urlpatterns = [
    path("pos/", views.pos_view, name="pos"),
    path("api/checkout/", views.checkout_api, name="checkout_api"),
    path("bills/", views.bill_list, name="bill_list"),
    path("bills/<int:pk>/", views.bill_detail, name="detail"),
    path("bills/<int:pk>/receipt/", views.bill_receipt, name="receipt"),
    path("bills/<int:pk>/print-status/", views.bill_print_status_api, name="print_status"),
    path("bills/<int:pk>/cancel/", views.bill_cancel_view, name="cancel"),
    path("bills/<int:pk>/refund/", views.bill_refund_view, name="refund"),
    path("kots/", views.kot_list, name="kot_list"),
    path("kots/<int:pk>/", views.kot_detail, name="kot_detail"),
    path("kots/<int:pk>/print/", views.kot_print, name="kot_print"),
    path("kots/<int:pk>/status/", views.kot_update_status, name="kot_status"),
    path("kots/<int:pk>/retry-print/", views.kot_retry_print, name="kot_retry_print"),
]
