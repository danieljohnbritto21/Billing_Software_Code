from django.urls import path

from categories import views

app_name = "categories"

urlpatterns = [
    path("", views.category_list, name="list"),
    path("new/", views.category_create, name="create"),
    path("<int:pk>/edit/", views.category_edit, name="edit"),
    path("<int:pk>/toggle/", views.category_toggle_active, name="toggle"),
]
