import json

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.templatetags.static import static
from django.urls import reverse
from django.views.decorators.http import require_POST

from accounts.models import User
from accounts.permissions import admin_required, staff_user_required
from billing.models import Bill, KOT, PrintJob
from billing.services import (
    BillingValidationError,
    cancel_bill,
    create_bill_from_payload,
    mark_kot_printed,
    process_refund,
    requeue_kot_print,
    update_combined_print_status,
    update_kot_status,
)
from categories.models import Category
from products.models import Product
from shop_settings.models import ShopSettings


@staff_user_required
def pos_view(request):
    categories = Category.objects.filter(is_active=True).order_by("name")
    products = (
        Product.objects.select_related("category")
        .filter(is_active=True, category__is_active=True)
        .order_by("category__name", "name")
    )
    shop_settings = ShopSettings.get_settings()

    placeholder_url = static("images/product-placeholder.svg")
    products_data = []
    for p in products:
        pricing = p.get_pricing_breakdown(enable_gst=shop_settings.enable_gst)
        products_data.append(
            {
                "id": p.id,
                "name": p.name,
                "category_id": p.category_id,
                "category_name": p.category.name,
                "original_price": str(pricing["original_price"]),
                "discount_type": p.discount_type,
                "discount_value": str(p.discount_value),
                "discount_amount": str(pricing["discount_amount"]),
                "discounted_price": str(pricing["discounted_price"]),
                "gst_percentage": str(p.gst_percentage),
                "gst_inclusive": p.gst_inclusive,
                "description": p.description,
                "image_url": p.get_image_url() or placeholder_url,
            }
        )

    context = {
        "categories": categories,
        "products": products,
        "products_json": json.dumps(products_data),
        "placeholder_url": placeholder_url,
        "shop_settings": shop_settings,
        "payment_methods": shop_settings.get_enabled_payment_methods(),
        "can_apply_discount": request.user.is_admin_role or shop_settings.allow_cashier_discount,
        "max_discount_pct": str(
            "100.00" if request.user.is_admin_role else shop_settings.max_cashier_discount_percent
        ),
    }
    return render(request, "billing/pos.html", context)


@require_POST
@staff_user_required
def checkout_api(request):
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({"error": "Invalid JSON payload."}, status=400)

    try:
        bill, created = create_bill_from_payload(
            user=request.user,
            items_payload=payload.get("items", []),
            order_type=payload.get("order_type", Bill.OrderType.DINE_IN),
            table_number=payload.get("table_number", ""),
            payment_method=payload.get("payment_method", Bill.PaymentMethod.CASH),
            payment_reference=payload.get("payment_reference", ""),
            discount_type=payload.get("discount_type", Bill.DiscountType.NONE),
            discount_value=payload.get("discount_value", "0"),
            customer_state=payload.get("customer_state", ""),
            notes=payload.get("notes", ""),
            idempotency_key=payload.get("idempotency_key"),
            request=request,
        )
    except BillingValidationError as exc:
        return JsonResponse({"error": str(exc)}, status=400)

    kot = getattr(bill, "kot", None)
    combined_job = (
        bill.print_jobs.filter(job_type=PrintJob.JobType.COMBINED)
        .order_by("-created_at")
        .first()
    )
    return JsonResponse(
        {
            "success": True,
            "created": created,
            "bill_id": bill.id,
            "bill_number": bill.bill_number,
            "grand_total": str(bill.grand_total),
            "receipt_url": reverse("billing:receipt", kwargs={"pk": bill.pk}),
            "detail_url": reverse("billing:detail", kwargs={"pk": bill.pk}),
            "print_status_url": reverse("billing:print_status", kwargs={"pk": bill.pk}),
            "print_job_id": combined_job.id if combined_job else None,
            "print_status": combined_job.status if combined_job else PrintJob.Status.PENDING,
            "kot_id": kot.id if kot else None,
            "kot_number": kot.kot_number if kot else None,
            "kot_print_url": reverse("billing:kot_print", kwargs={"pk": kot.pk}) if kot else None,
        },
        status=201 if created else 200,
    )


@staff_user_required
def bill_list(request):
    bills = Bill.objects.select_related("cashier").prefetch_related("items", "payments").all()
    if not request.user.is_admin_role:
        bills = bills.filter(cashier=request.user)

    query = request.GET.get("q", "").strip()
    date_from = request.GET.get("date_from", "").strip()
    date_to = request.GET.get("date_to", "").strip()
    payment_method = request.GET.get("payment_method", "").strip()
    status = request.GET.get("status", "").strip()
    cashier_id = request.GET.get("cashier", "").strip()

    if query:
        bills = bills.filter(Q(bill_number__icontains=query) | Q(table_number__icontains=query))
    if date_from and date_to and date_to < date_from:
        messages.error(request, "To Date cannot be earlier than From Date.")
    else:
        if date_from:
            bills = bills.filter(created_at__date__gte=date_from)
        if date_to:
            bills = bills.filter(created_at__date__lte=date_to)
    if payment_method:
        bills = bills.filter(payment_method=payment_method)
    if status:
        bills = bills.filter(status=status)
    if request.user.is_admin_role and cashier_id.isdigit():
        bills = bills.filter(cashier_id=int(cashier_id))

    cashiers = User.objects.filter(role=User.Role.CASHIER).order_by("username") if request.user.is_admin_role else []

    return render(
        request,
        "billing/bill_list.html",
        {
            "bills": bills[:200],
            "query": query,
            "date_from": date_from,
            "date_to": date_to,
            "selected_payment": payment_method,
            "selected_status": status,
            "selected_cashier": cashier_id,
            "cashiers": cashiers,
            "payment_methods": Bill.PaymentMethod.choices,
            "status_choices": Bill.Status.choices,
        },
    )


def _get_authorized_bill(request, pk: int) -> Bill:
    bill = get_object_or_404(
        Bill.objects.select_related("cashier", "cancellation", "cancellation__cancelled_by").prefetch_related(
            "items", "payments", "refunds", "refunds__processed_by"
        ),
        pk=pk,
    )
    if not request.user.is_admin_role and bill.cashier_id != request.user.id:
        raise PermissionDenied("You do not have permission to view this bill.")
    return bill


@staff_user_required
def bill_detail(request, pk):
    bill = _get_authorized_bill(request, pk)
    return render(
        request,
        "billing/bill_detail.html",
        {
            "bill": bill,
            "payment_methods": Bill.PaymentMethod.choices,
        },
    )


@staff_user_required
def bill_receipt(request, pk):
    bill = _get_authorized_bill(request, pk)
    shop_settings = ShopSettings.get_settings()
    auto_print = request.GET.get("autoprint") == "1"
    kot = getattr(bill, "kot", None)
    print_job = (
        bill.print_jobs.filter(job_type=PrintJob.JobType.COMBINED)
        .order_by("-created_at")
        .first()
    )
    return render(
        request,
        "billing/receipt_80mm.html",
        {
            "bill": bill,
            "kot": kot,
            "print_job": print_job,
            "print_status_url": reverse("billing:print_status", kwargs={"pk": bill.pk}),
            "shop_settings": shop_settings,
            "auto_print": auto_print,
        },
    )


@require_POST
@staff_user_required
def bill_print_status_api(request, pk):
    bill = _get_authorized_bill(request, pk)
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({"error": "Invalid JSON payload."}, status=400)

    status_val = (payload.get("status") or "").strip().lower()
    error_message = (payload.get("error_message") or "").strip()
    try:
        job = update_combined_print_status(
            bill=bill,
            user=request.user,
            status=status_val,
            error_message=error_message,
            request=request,
        )
    except BillingValidationError as exc:
        return JsonResponse({"error": str(exc)}, status=400)

    kot = getattr(bill, "kot", None)
    return JsonResponse(
        {
            "success": True,
            "print_job_id": job.id,
            "status": job.status,
            "attempts": job.attempts,
            "kot_print_status": kot.print_status if kot else None,
        }
    )


@require_POST
@admin_required
def bill_cancel_view(request, pk):
    bill = get_object_or_404(Bill, pk=pk)
    reason = request.POST.get("reason", "").strip()
    try:
        cancel_bill(bill=bill, admin_user=request.user, reason=reason, request=request)
        messages.success(request, f"Bill {bill.bill_number} has been cancelled.")
    except BillingValidationError as exc:
        messages.error(request, str(exc))
    return redirect("billing:detail", pk=bill.pk)


def _get_authorized_kot(request, pk: int) -> KOT:
    kot = get_object_or_404(
        KOT.objects.select_related("bill", "cashier").prefetch_related("items", "print_jobs"),
        pk=pk,
    )
    if not request.user.is_admin_role and kot.cashier_id != request.user.id:
        raise PermissionDenied("You do not have permission to view this KOT.")
    return kot


@staff_user_required
def kot_list(request):
    kots = KOT.objects.select_related("bill", "cashier").annotate(item_count=Count("items"))
    if not request.user.is_admin_role:
        kots = kots.filter(cashier=request.user)

    kot_number = request.GET.get("kot_number", "").strip()
    bill_number = request.GET.get("bill_number", "").strip()
    date_from = request.GET.get("date_from", "").strip()
    date_to = request.GET.get("date_to", "").strip()
    status = request.GET.get("status", "").strip()
    print_status = request.GET.get("print_status", "").strip()
    cashier_id = request.GET.get("cashier", "").strip()

    if kot_number:
        kots = kots.filter(kot_number__icontains=kot_number)
    if bill_number:
        kots = kots.filter(bill__bill_number__icontains=bill_number)
    if date_from:
        kots = kots.filter(created_at__date__gte=date_from)
    if date_to:
        kots = kots.filter(created_at__date__lte=date_to)
    if status:
        kots = kots.filter(status=status)
    if print_status:
        kots = kots.filter(print_status=print_status)
    if request.user.is_admin_role and cashier_id.isdigit():
        kots = kots.filter(cashier_id=int(cashier_id))

    cashiers = User.objects.filter(role=User.Role.CASHIER).order_by("username") if request.user.is_admin_role else []

    return render(
        request,
        "billing/kot_list.html",
        {
            "kots": kots[:200],
            "kot_number": kot_number,
            "bill_number": bill_number,
            "date_from": date_from,
            "date_to": date_to,
            "selected_status": status,
            "selected_print_status": print_status,
            "selected_cashier": cashier_id,
            "cashiers": cashiers,
            "status_choices": KOT.Status.choices,
            "print_status_choices": KOT.PrintStatus.choices,
        },
    )


@staff_user_required
def kot_detail(request, pk):
    kot = _get_authorized_kot(request, pk)
    return render(
        request,
        "billing/kot_detail.html",
        {
            "kot": kot,
            "status_choices": KOT.Status.choices,
        },
    )


@staff_user_required
def kot_print(request, pk):
    kot = _get_authorized_kot(request, pk)
    shop_settings = ShopSettings.get_settings()
    mark_kot_printed(kot=kot, user=request.user, request=request)
    auto_print = request.GET.get("autoprint") == "1"
    return render(
        request,
        "billing/kot_80mm.html",
        {
            "kot": kot,
            "shop_settings": shop_settings,
            "auto_print": auto_print,
        },
    )


@require_POST
@admin_required
def kot_update_status(request, pk):
    kot = get_object_or_404(KOT, pk=pk)
    new_status = request.POST.get("status", "").strip()
    try:
        update_kot_status(kot=kot, user=request.user, new_status=new_status, request=request)
        messages.success(request, f"{kot.kot_number} status updated to {kot.get_status_display()}.")
    except BillingValidationError as exc:
        messages.error(request, str(exc))
    next_url = request.POST.get("next") or reverse("billing:kot_detail", kwargs={"pk": kot.pk})
    return redirect(next_url)


@require_POST
@staff_user_required
def kot_retry_print(request, pk):
    kot = _get_authorized_kot(request, pk)
    requeue_kot_print(kot=kot, user=request.user, request=request)
    messages.info(request, f"Reprint queued for {kot.kot_number}.")
    return redirect(f"{reverse('billing:kot_print', kwargs={'pk': kot.pk})}?autoprint=1")


@require_POST
@admin_required
def bill_refund_view(request, pk):
    bill = get_object_or_404(Bill, pk=pk)
    amount = request.POST.get("amount", "")
    refund_method = request.POST.get("refund_method", Bill.PaymentMethod.CASH)
    reason = request.POST.get("reason", "").strip()
    try:
        refund = process_refund(
            bill=bill,
            admin_user=request.user,
            amount=amount,
            refund_method=refund_method,
            reason=reason,
            request=request,
        )
        messages.success(request, f"Refund of {refund.amount} processed for {bill.bill_number}.")
    except BillingValidationError as exc:
        messages.error(request, str(exc))
    return redirect("billing:detail", pk=bill.pk)


def _get_authorized_kot(request, pk: int) -> KOT:
    kot = get_object_or_404(
        KOT.objects.select_related("bill", "cashier").prefetch_related("items", "print_jobs"),
        pk=pk,
    )
    if not request.user.is_admin_role and kot.cashier_id != request.user.id:
        raise PermissionDenied("You do not have permission to view this KOT.")
    return kot


@staff_user_required
def kot_list(request):
    kots = KOT.objects.select_related("bill", "cashier").annotate(item_count=Count("items"))
    if not request.user.is_admin_role:
        kots = kots.filter(cashier=request.user)

    kot_number = request.GET.get("kot_number", "").strip()
    bill_number = request.GET.get("bill_number", "").strip()
    date_from = request.GET.get("date_from", "").strip()
    date_to = request.GET.get("date_to", "").strip()
    status = request.GET.get("status", "").strip()
    print_status = request.GET.get("print_status", "").strip()
    cashier_id = request.GET.get("cashier", "").strip()

    if kot_number:
        kots = kots.filter(kot_number__icontains=kot_number)
    if bill_number:
        kots = kots.filter(bill__bill_number__icontains=bill_number)
    if date_from:
        kots = kots.filter(created_at__date__gte=date_from)
    if date_to:
        kots = kots.filter(created_at__date__lte=date_to)
    if status:
        kots = kots.filter(status=status)
    if print_status:
        kots = kots.filter(print_status=print_status)
    if request.user.is_admin_role and cashier_id.isdigit():
        kots = kots.filter(cashier_id=int(cashier_id))

    cashiers = User.objects.filter(role=User.Role.CASHIER).order_by("username") if request.user.is_admin_role else []

    return render(
        request,
        "billing/kot_list.html",
        {
            "kots": kots[:200],
            "kot_number": kot_number,
            "bill_number": bill_number,
            "date_from": date_from,
            "date_to": date_to,
            "selected_status": status,
            "selected_print_status": print_status,
            "selected_cashier": cashier_id,
            "cashiers": cashiers,
            "status_choices": KOT.Status.choices,
            "print_status_choices": KOT.PrintStatus.choices,
        },
    )


@staff_user_required
def kot_detail(request, pk):
    kot = _get_authorized_kot(request, pk)
    return render(
        request,
        "billing/kot_detail.html",
        {
            "kot": kot,
            "status_choices": KOT.Status.choices,
        },
    )


@staff_user_required
def kot_print(request, pk):
    kot = _get_authorized_kot(request, pk)
    shop_settings = ShopSettings.get_settings()
    mark_kot_printed(kot=kot, user=request.user, request=request)
    auto_print = request.GET.get("autoprint") == "1"
    return render(
        request,
        "billing/kot_80mm.html",
        {
            "kot": kot,
            "shop_settings": shop_settings,
            "auto_print": auto_print,
        },
    )


@require_POST
@admin_required
def kot_update_status(request, pk):
    kot = get_object_or_404(KOT, pk=pk)
    new_status = request.POST.get("status", "").strip()
    try:
        update_kot_status(kot=kot, user=request.user, new_status=new_status, request=request)
        messages.success(request, f"{kot.kot_number} status updated to {kot.get_status_display()}.")
    except BillingValidationError as exc:
        messages.error(request, str(exc))
    next_url = request.POST.get("next") or reverse("billing:kot_detail", kwargs={"pk": kot.pk})
    return redirect(next_url)


@require_POST
@staff_user_required
def kot_retry_print(request, pk):
    kot = _get_authorized_kot(request, pk)
    requeue_kot_print(kot=kot, user=request.user, request=request)
    messages.info(request, f"Reprint queued for {kot.kot_number}.")
    return redirect(f"{reverse('billing:kot_print', kwargs={'pk': kot.pk})}?autoprint=1")
