from django.contrib import messages
from django.core.files.storage import default_storage
from django.db.models import Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.permissions import admin_required, log_audit, staff_user_required
from categories.models import Category
from products.forms import ProductForm
from products.models import Product


def _delete_unused_product_image(old_image_name: str | None, exclude_pk: int | None = None) -> None:
    if not old_image_name:
        return
    qs = Product.objects.filter(image=old_image_name)
    if exclude_pk is not None:
        qs = qs.exclude(pk=exclude_pk)
    if not qs.exists() and default_storage.exists(old_image_name):
        default_storage.delete(old_image_name)


@admin_required
def product_list(request):
    query = request.GET.get("q", "").strip()
    category_id = request.GET.get("category", "").strip()
    status = request.GET.get("status", "").strip()

    products = Product.objects.select_related("category").all()
    if query:
        products = products.filter(Q(name__icontains=query) | Q(description__icontains=query))
    if category_id.isdigit():
        products = products.filter(category_id=int(category_id))
    if status == "active":
        products = products.filter(is_active=True)
    elif status == "inactive":
        products = products.filter(is_active=False)

    categories = Category.objects.order_by("name")
    return render(
        request,
        "products/product_list.html",
        {
            "products": products,
            "categories": categories,
            "query": query,
            "selected_category": category_id,
            "selected_status": status,
        },
    )


@admin_required
def product_create(request):
    form = ProductForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        product = form.save()
        log_audit(
            request.user,
            "PRODUCT_CREATED",
            "Product",
            product.pk,
            f"Created product {product.name} at {product.selling_price} (GST {product.gst_percentage}%)",
            request=request,
        )
        messages.success(request, f"Product '{product.name}' created successfully.")
        return redirect("products:list")
    return render(
        request,
        "products/product_form.html",
        {"form": form, "title": "Create Product"},
    )


@admin_required
def product_edit(request, pk):
    product = get_object_or_404(Product, pk=pk)
    old_image_name = product.image.name if product.image else None
    form = ProductForm(request.POST or None, request.FILES or None, instance=product)
    if request.method == "POST" and form.is_valid():
        product = form.save()
        new_image_name = product.image.name if product.image else None
        if old_image_name and old_image_name != new_image_name:
            _delete_unused_product_image(old_image_name, exclude_pk=product.pk)
        log_audit(
            request.user,
            "PRODUCT_UPDATED",
            "Product",
            product.pk,
            f"Updated product {product.name} (price={product.selling_price}, gst={product.gst_percentage}%, active={product.is_active})",
            request=request,
        )
        messages.success(request, f"Product '{product.name}' updated successfully.")
        return redirect("products:list")
    return render(
        request,
        "products/product_form.html",
        {"form": form, "product": product, "title": f"Edit Product: {product.name}"},
    )


@require_POST
@admin_required
def product_toggle_active(request, pk):
    product = get_object_or_404(Product, pk=pk)
    product.is_active = not product.is_active
    product.save(update_fields=["is_active", "updated_at"])
    state = "activated" if product.is_active else "deactivated"
    log_audit(
        request.user,
        "PRODUCT_STATUS_TOGGLED",
        "Product",
        product.pk,
        f"Product {product.name} {state}",
        request=request,
    )
    messages.success(request, f"Product '{product.name}' has been {state}.")
    return redirect("products:list")


@staff_user_required
def product_image_view(request, pk):
    product = get_object_or_404(Product, pk=pk)
    if product.image_data:
        resp = HttpResponse(
            bytes(product.image_data),
            content_type=product.image_content_type or "image/jpeg",
        )
        resp["Cache-Control"] = "public, max-age=86400"
        return resp
    if product.image and default_storage.exists(product.image.name):
        with default_storage.open(product.image.name, "rb") as f:
            resp = HttpResponse(f.read(), content_type="image/jpeg")
            resp["Cache-Control"] = "public, max-age=86400"
            return resp
    raise Http404("Product image not found.")


@staff_user_required
def product_media_fallback(request, filename):
    product = get_object_or_404(Product, image=f"products/{filename}")
    return product_image_view(request, product.pk)
