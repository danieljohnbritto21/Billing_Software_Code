from django.urls import path

from billing import views

app_name = "billing"

urlpatterns = [
    path("pos/", views.pos_view, name="pos"),
    path("api/checkout/", views.checkout_api, name="checkout_api"),
    path("bills/", views.bill_list, name="bill_list"),
    path("bills/<int:pk>/", views.bill_detail, name="detail"),
    path("bills/<int:pk>/receipt/", views.bill_receipt, name="receipt"),
    path("bills/<int:pk>/cancel/", views.bill_cancel_view, name="cancel"),
    path("bills/<int:pk>/refund/", views.bill_refund_view, name="refund"),
]
