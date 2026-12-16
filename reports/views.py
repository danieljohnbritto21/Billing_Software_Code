import csv
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Count, Sum
from django.http import HttpResponse
from django.shortcuts import render
from django.utils import timezone

from accounts.models import AuditLog
from accounts.permissions import admin_required
from billing.models import Bill, BillItem, Refund


def _resolve_date_range(request) -> tuple[str, date, date]:
    today = timezone.localdate()
    report_type = request.GET.get("type", "daily")
    date_from_str = request.GET.get("date_from", "").strip()
    date_to_str = request.GET.get("date_to", "").strip()

    if date_from_str and date_to_str:
        try:
            start_date = date.fromisoformat(date_from_str)
            end_date = date.fromisoformat(date_to_str)
            if start_date <= end_date:
                return "custom", start_date, end_date
        except ValueError:
            pass

    if report_type == "weekly":
        return "weekly", today - timedelta(days=6), today
    if report_type == "monthly":
        return "monthly", today.replace(day=1), today
    return "daily", today, today


def build_report_data(start_date: date, end_date: date) -> dict:
    valid_statuses = [
        Bill.Status.COMPLETED,
        Bill.Status.PARTIAL_REFUND,
        Bill.Status.REFUNDED,
    ]
    bills_qs = Bill.objects.filter(
        created_at__date__gte=start_date,
        created_at__date__lte=end_date,
    )
    completed_qs = bills_qs.filter(status__in=valid_statuses)
    cancelled_qs = bills_qs.filter(status=Bill.Status.CANCELLED)

    agg = completed_qs.aggregate(
        gross_sales=Sum("grand_total"),
        bill_count=Count("id"),
        total_gst=Sum("total_gst"),
        total_cgst=Sum("cgst_amount"),
        total_sgst=Sum("sgst_amount"),
        total_igst=Sum("igst_amount"),
        total_discounts=Sum("discount_amount"),
        taxable_total=Sum("taxable_amount"),
    )
    refunds_total = (
        Refund.objects.filter(bill__in=completed_qs).aggregate(total=Sum("amount"))["total"]
        or Decimal("0.00")
    )

    gross_sales = agg["gross_sales"] or Decimal("0.00")
    net_sales = gross_sales - refunds_total
    bill_count = agg["bill_count"] or 0
    avg_bill_value = (net_sales / bill_count).quantize(Decimal("0.01")) if bill_count > 0 else Decimal("0.00")

    cancelled_agg = cancelled_qs.aggregate(
        count=Count("id"),
        amount=Sum("grand_total"),
    )

    payment_labels = dict(Bill.PaymentMethod.choices)
    payment_rows = (
        completed_qs.values("payment_method")
        .annotate(total=Sum("grand_total"), count=Count("id"))
        .order_by("-total")
    )
    payment_summary = [
        {
            "method": r["payment_method"],
            "label": payment_labels.get(r["payment_method"], r["payment_method"]),
            "total": r["total"] or Decimal("0.00"),
            "count": r["count"],
        }
        for r in payment_rows
    ]

    cashier_rows = (
        completed_qs.values("cashier__id", "cashier__username", "cashier__first_name", "cashier__last_name")
        .annotate(
            bill_count=Count("id"),
            gross_sales=Sum("grand_total"),
            total_gst=Sum("total_gst"),
            total_discounts=Sum("discount_amount"),
        )
        .order_by("-gross_sales")
    )
    refunds_by_cashier = {
        r["bill__cashier_id"]: r["total"] or Decimal("0.00")
        for r in Refund.objects.filter(bill__in=completed_qs)
        .values("bill__cashier_id")
        .annotate(total=Sum("amount"))
    }
    cashier_summary = []
    for row in cashier_rows:
        cid = row["cashier__id"]
        full = f"{row['cashier__first_name']} {row['cashier__last_name']}".strip()
        c_gross = row["gross_sales"] or Decimal("0.00")
        c_refund = refunds_by_cashier.get(cid, Decimal("0.00"))
        cashier_summary.append(
            {
                "username": row["cashier__username"],
                "display_name": full or row["cashier__username"],
                "bill_count": row["bill_count"],
                "gross_sales": c_gross,
                "refunds": c_refund,
                "net_sales": c_gross - c_refund,
                "total_gst": row["total_gst"] or Decimal("0.00"),
                "total_discounts": row["total_discounts"] or Decimal("0.00"),
            }
        )

    product_summary = list(
        BillItem.objects.filter(bill__in=completed_qs)
        .values("product_name", "category_name")
        .annotate(
            qty_sold=Sum("quantity"),
            total_discount=Sum("discount_allocated"),
            total_gst=Sum("gst_amount"),
            total_sales=Sum("line_total"),
        )
        .order_by("-total_sales")[:50]
    )

    return {
        "gross_sales": gross_sales,
        "refunds_total": refunds_total,
        "net_sales": net_sales,
        "bill_count": bill_count,
        "avg_bill_value": avg_bill_value,
        "taxable_total": agg["taxable_total"] or Decimal("0.00"),
        "total_gst": agg["total_gst"] or Decimal("0.00"),
        "total_cgst": agg["total_cgst"] or Decimal("0.00"),
        "total_sgst": agg["total_sgst"] or Decimal("0.00"),
        "total_igst": agg["total_igst"] or Decimal("0.00"),
        "total_discounts": agg["total_discounts"] or Decimal("0.00"),
        "cancelled_count": cancelled_agg["count"] or 0,
        "cancelled_amount": cancelled_agg["amount"] or Decimal("0.00"),
        "payment_summary": payment_summary,
        "cashier_summary": cashier_summary,
        "product_summary": product_summary,
        "completed_bills": completed_qs.select_related("cashier").order_by("-created_at")[:100],
    }


@admin_required
def sales_reports(request):
    report_type, start_date, end_date = _resolve_date_range(request)
    data = build_report_data(start_date, end_date)
    context = {
        "report_type": report_type,
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        **data,
    }
    return render(request, "reports/sales_reports.html", context)


@admin_required
def export_sales_csv(request):
    report_type, start_date, end_date = _resolve_date_range(request)
    bills = (
        Bill.objects.select_related("cashier")
        .filter(created_at__date__gte=start_date, created_at__date__lte=end_date)
        .order_by("-created_at")
    )

    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = (
        f'attachment; filename="sales_report_{start_date.isoformat()}_to_{end_date.isoformat()}.csv"'
    )

    writer = csv.writer(response)
    writer.writerow(
        [
            "Bill Number",
            "Date & Time",
            "Cashier",
            "Order Type",
            "Table",
            "Status",
            "Payment Method",
            "Gross Subtotal",
            "Discount",
            "Taxable Amount",
            "CGST",
            "SGST",
            "IGST",
            "Total GST",
            "Grand Total",
            "Refunded Amount",
        ]
    )

    for b in bills:
        writer.writerow(
            [
                b.bill_number,
                timezone.localtime(b.created_at).strftime("%Y-%m-%d %H:%M:%S"),
                b.cashier.get_display_name(),
                b.get_order_type_display(),
                b.table_number or "-",
                b.get_status_display(),
                b.get_payment_method_display(),
                f"{b.gross_subtotal:.2f}",
                f"{b.discount_amount:.2f}",
                f"{b.taxable_amount:.2f}",
                f"{b.cgst_amount:.2f}",
                f"{b.sgst_amount:.2f}",
                f"{b.igst_amount:.2f}",
                f"{b.total_gst:.2f}",
                f"{b.grand_total:.2f}",
                f"{b.total_refunded:.2f}",
            ]
        )
    return response


@admin_required
def audit_log_list(request):
    logs = AuditLog.objects.select_related("actor").all()[:200]
    return render(request, "reports/audit_logs.html", {"logs": logs})
