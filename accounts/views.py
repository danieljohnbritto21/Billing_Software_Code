from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_POST

from accounts.forms import CashierCreateForm, CashierUpdateForm, LoginForm
from accounts.models import User
from accounts.permissions import admin_required, get_client_ip, log_audit
from billing.models import Bill, Refund
from categories.models import Category
from products.models import Product


def _rate_limit_key(request, username: str) -> str:
    ip = get_client_ip(request) or "unknown"
    return f"login_attempts:{ip}:{username.lower()}"


@never_cache
@sensitive_post_parameters("password")
@sensitive_variables("password")
def login_view(request):
    if request.user.is_authenticated:
        return redirect("accounts:post_login")

    form = LoginForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        username = form.cleaned_data["username"].strip()
        password = form.cleaned_data["password"]
        rl_key = _rate_limit_key(request, username)
        attempts = cache.get(rl_key, 0)
        max_attempts = getattr(settings, "LOGIN_MAX_ATTEMPTS", 5)
        lockout_seconds = getattr(settings, "LOGIN_LOCKOUT_SECONDS", 300)

        if attempts >= max_attempts:
            messages.error(
                request,
                f"Too many failed login attempts. Please wait {lockout_seconds // 60} minutes before retrying.",
            )
            return render(request, "accounts/login.html", {"form": form}, status=429)

        user = authenticate(request, username=username, password=password)
        if user is not None:
            if not user.is_active:
                messages.error(request, "Your account is deactivated. Contact an administrator.")
                return render(request, "accounts/login.html", {"form": form}, status=403)
            cache.delete(rl_key)
            login(request, user)
            log_audit(user, "USER_LOGIN", "User", user.pk, f"Role: {user.role}", request=request)
            next_url = request.GET.get("next") or request.POST.get("next")
            if next_url:
                return redirect(next_url)
            if user.is_admin_role:
                return redirect("accounts:admin_dashboard")
            return redirect("billing:pos")

        cache.set(rl_key, attempts + 1, lockout_seconds)
        log_audit(None, "LOGIN_FAILED", "User", username, "Invalid credentials", request=request)
        messages.error(request, "Invalid username or password.")

    return render(request, "accounts/login.html", {"form": form})


@require_POST
@login_required
def logout_view(request):
    log_audit(
        request.user,
        "USER_LOGOUT",
        "User",
        request.user.pk,
        f"User {request.user.username} logged out (role: {request.user.role})",
        request=request,
    )
    logout(request)
    messages.info(request, "You have been logged out.")
    return redirect("accounts:login")


@login_required
def post_login_redirect(request):
    if request.user.is_admin_role:
        return redirect("accounts:admin_dashboard")
    return redirect("billing:pos")


@admin_required
def admin_dashboard(request):
    now = timezone.localtime(timezone.now())
    today = now.date()
    period = request.GET.get("period", "today")

    if period == "week":
        start_date = today - timedelta(days=6)
        period_label = "Last 7 Days"
    elif period == "month":
        start_date = today.replace(day=1)
        period_label = "This Month"
    else:
        period = "today"
        start_date = today
        period_label = "Today"

    valid_statuses = [
        Bill.Status.COMPLETED,
        Bill.Status.PARTIAL_REFUND,
        Bill.Status.REFUNDED,
    ]

    period_bills = Bill.objects.filter(
        created_at__date__gte=start_date,
        created_at__date__lte=today,
        status__in=valid_statuses,
    )

    today_bills = Bill.objects.filter(
        created_at__date=today,
        status__in=valid_statuses,
    )

    today_agg = today_bills.aggregate(
        total_sales=Sum("grand_total"),
        bill_count=Count("id"),
    )
    period_agg = period_bills.aggregate(
        total_sales=Sum("grand_total"),
        bill_count=Count("id"),
        total_gst=Sum("total_gst"),
        total_discounts=Sum("discount_amount"),
    )
    period_refunds = (
        Refund.objects.filter(
            bill__in=period_bills,
        ).aggregate(total=Sum("amount"))["total"]
        or Decimal("0.00")
    )
    today_refunds = (
        Refund.objects.filter(
            bill__in=today_bills,
        ).aggregate(total=Sum("amount"))["total"]
        or Decimal("0.00")
    )

    payment_summary = (
        period_bills.values("payment_method")
        .annotate(total=Sum("grand_total"), count=Count("id"))
        .order_by("-total")
    )
    payment_labels = dict(Bill.PaymentMethod.choices)
    payment_breakdown = [
        {
            "method": row["payment_method"],
            "label": payment_labels.get(row["payment_method"], row["payment_method"]),
            "total": row["total"] or Decimal("0.00"),
            "count": row["count"],
        }
        for row in payment_summary
    ]

    recent_bills = Bill.objects.select_related("cashier").order_by("-created_at")[:10]

    # 7-day daily sales trend from PostgreSQL
    trend_start = today - timedelta(days=6)
    trend_rows = (
        Bill.objects.filter(
            created_at__date__gte=trend_start,
            created_at__date__lte=today,
            status__in=valid_statuses,
        )
        .values("created_at__date")
        .annotate(total=Sum("grand_total"))
    )
    trend_map = {row["created_at__date"]: row["total"] or Decimal("0.00") for row in trend_rows}
    max_trend = max(trend_map.values(), default=Decimal("0.00"))
    daily_trend = []
    for offset in range(6, -1, -1):
        d = today - timedelta(days=offset)
        val = trend_map.get(d, Decimal("0.00"))
        pct = int((val / max_trend) * 100) if max_trend > 0 else 0
        daily_trend.append(
            {
                "label": d.strftime("%a"),
                "date_str": d.strftime("%d %b"),
                "total": val,
                "pct": max(pct, 4) if val > 0 else 0,
            }
        )

    context = {
        "period": period,
        "period_label": period_label,
        "today_sales": (today_agg["total_sales"] or Decimal("0.00")) - today_refunds,
        "today_bills_count": today_agg["bill_count"] or 0,
        "period_sales": (period_agg["total_sales"] or Decimal("0.00")) - period_refunds,
        "period_bills_count": period_agg["bill_count"] or 0,
        "period_gst": period_agg["total_gst"] or Decimal("0.00"),
        "period_discounts": period_agg["total_discounts"] or Decimal("0.00"),
        "period_refunds": period_refunds,
        "total_products": Product.objects.count(),
        "active_products": Product.objects.filter(is_active=True).count(),
        "total_categories": Category.objects.count(),
        "active_cashiers": User.objects.filter(role=User.Role.CASHIER, is_active=True).count(),
        "payment_breakdown": payment_breakdown,
        "recent_bills": recent_bills,
        "daily_trend": daily_trend,
    }
    return render(request, "accounts/admin_dashboard.html", context)


@admin_required
def cashier_list(request):
    query = request.GET.get("q", "").strip()
    cashiers = User.objects.filter(role=User.Role.CASHIER)
    if query:
        cashiers = cashiers.filter(
            Q(username__icontains=query)
            | Q(first_name__icontains=query)
            | Q(last_name__icontains=query)
            | Q(employee_code__icontains=query)
            | Q(phone__icontains=query)
        )
    return render(request, "accounts/cashier_list.html", {"cashiers": cashiers, "query": query})


@admin_required
def cashier_create(request):
    form = CashierCreateForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        cashier = form.save()
        log_audit(
            request.user,
            "CASHIER_CREATED",
            "User",
            cashier.pk,
            f"Created cashier {cashier.username}",
            request=request,
        )
        messages.success(request, f"Cashier '{cashier.username}' created successfully.")
        return redirect("accounts:cashier_list")
    return render(request, "accounts/cashier_form.html", {"form": form, "title": "Create Cashier Account"})


@admin_required
def cashier_edit(request, pk):
    cashier = get_object_or_404(User, pk=pk, role=User.Role.CASHIER)
    form = CashierUpdateForm(request.POST or None, instance=cashier)
    if request.method == "POST" and form.is_valid():
        cashier = form.save()
        log_audit(
            request.user,
            "CASHIER_UPDATED",
            "User",
            cashier.pk,
            f"Updated cashier {cashier.username} (active={cashier.is_active})",
            request=request,
        )
        messages.success(request, f"Cashier '{cashier.username}' updated successfully.")
        return redirect("accounts:cashier_list")
    return render(
        request,
        "accounts/cashier_form.html",
        {"form": form, "cashier": cashier, "title": f"Edit Cashier: {cashier.username}"},
    )


@require_POST
@admin_required
def cashier_toggle_active(request, pk):
    cashier = get_object_or_404(User, pk=pk, role=User.Role.CASHIER)
    cashier.is_active = not cashier.is_active
    cashier.save(update_fields=["is_active", "updated_at"])
    state = "activated" if cashier.is_active else "deactivated"
    log_audit(
        request.user,
        "CASHIER_STATUS_TOGGLED",
        "User",
        cashier.pk,
        f"Cashier {cashier.username} {state}",
        request=request,
    )
    messages.success(request, f"Cashier '{cashier.username}' has been {state}.")
    return redirect("accounts:cashier_list")


@admin_required
def cashier_orders(request, pk):
    cashier = get_object_or_404(User, pk=pk, role=User.Role.CASHIER)
    bills = (
        Bill.objects.filter(cashier=cashier)
        .select_related("cashier")
        .prefetch_related("items", "payments")
    )

    query = request.GET.get("q", "").strip()
    date_from = request.GET.get("date_from", "").strip()
    date_to = request.GET.get("date_to", "").strip()
    payment_method = request.GET.get("payment_method", "").strip()
    status = request.GET.get("status", "").strip()
    order_type = request.GET.get("order_type", "").strip()

    if query:
        bills = bills.filter(Q(bill_number__icontains=query) | Q(table_number__icontains=query))
    if date_from:
        bills = bills.filter(created_at__date__gte=date_from)
    if date_to:
        bills = bills.filter(created_at__date__lte=date_to)
    if payment_method:
        bills = bills.filter(payment_method=payment_method)
    if status:
        bills = bills.filter(status=status)
    if order_type:
        bills = bills.filter(order_type=order_type)

    valid_statuses = [
        Bill.Status.COMPLETED,
        Bill.Status.PARTIAL_REFUND,
        Bill.Status.REFUNDED,
    ]
    completed_qs = bills.filter(status__in=valid_statuses)
    total_orders = completed_qs.count()
    gross_sales = completed_qs.aggregate(total=Sum("grand_total"))["total"] or Decimal("0.00")
    refunds_total = (
        Refund.objects.filter(bill__in=completed_qs).aggregate(total=Sum("amount"))["total"]
        or Decimal("0.00")
    )
    total_sales = gross_sales - refunds_total

    return render(
        request,
        "accounts/cashier_orders.html",
        {
            "cashier": cashier,
            "bills": bills[:200],
            "total_orders": total_orders,
            "total_sales": total_sales,
            "query": query,
            "date_from": date_from,
            "date_to": date_to,
            "selected_payment": payment_method,
            "selected_status": status,
            "selected_order_type": order_type,
            "payment_methods": Bill.PaymentMethod.choices,
            "status_choices": Bill.Status.choices,
            "order_type_choices": Bill.OrderType.choices,
        },
    )
