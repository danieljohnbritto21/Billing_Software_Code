from django.urls import path

from reports import views

app_name = "reports"

urlpatterns = [
    path("", views.sales_reports, name="sales"),
    path("export-csv/", views.export_sales_csv, name="export_csv"),
    path("audit-logs/", views.audit_log_list, name="audit_logs"),
]
