from django.urls import path

from accounts import views

app_name = "accounts"

urlpatterns = [
    path("", views.post_login_redirect, name="post_login"),
    path("login/", views.login_view, name="login"),
    path("logout/", views.logout_view, name="logout"),
    path("admin-dashboard/", views.admin_dashboard, name="admin_dashboard"),
    path("cashiers/", views.cashier_list, name="cashier_list"),
    path("cashiers/new/", views.cashier_create, name="cashier_create"),
    path("cashiers/<int:pk>/edit/", views.cashier_edit, name="cashier_edit"),
    path("cashiers/<int:pk>/toggle/", views.cashier_toggle_active, name="cashier_toggle"),
    path("cashiers/<int:pk>/orders/", views.cashier_orders, name="cashier_orders"),
]
