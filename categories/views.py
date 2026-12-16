from django.contrib import messages
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.permissions import admin_required, log_audit
from categories.forms import CategoryForm
from categories.models import Category


@admin_required
def category_list(request):
    query = request.GET.get("q", "").strip()
    categories = Category.objects.annotate(product_count=Count("products"))
    if query:
        categories = categories.filter(name__icontains=query)
    return render(
        request,
        "categories/category_list.html",
        {"categories": categories, "query": query},
    )


@admin_required
def category_create(request):
    form = CategoryForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        category = form.save()
        log_audit(
            request.user,
            "CATEGORY_CREATED",
            "Category",
            category.pk,
            f"Created category {category.name}",
            request=request,
        )
        messages.success(request, f"Category '{category.name}' created successfully.")
        return redirect("categories:list")
    return render(
        request,
        "categories/category_form.html",
        {"form": form, "title": "Create Category"},
    )


@admin_required
def category_edit(request, pk):
    category = get_object_or_404(Category, pk=pk)
    form = CategoryForm(request.POST or None, instance=category)
    if request.method == "POST" and form.is_valid():
        category = form.save()
        log_audit(
            request.user,
            "CATEGORY_UPDATED",
            "Category",
            category.pk,
            f"Updated category {category.name} (active={category.is_active})",
            request=request,
        )
        messages.success(request, f"Category '{category.name}' updated successfully.")
        return redirect("categories:list")
    return render(
        request,
        "categories/category_form.html",
        {"form": form, "category": category, "title": f"Edit Category: {category.name}"},
    )


@require_POST
@admin_required
def category_toggle_active(request, pk):
    category = get_object_or_404(Category, pk=pk)
    category.is_active = not category.is_active
    category.save(update_fields=["is_active", "updated_at"])
    state = "activated" if category.is_active else "deactivated"
    log_audit(
        request.user,
        "CATEGORY_STATUS_TOGGLED",
        "Category",
        category.pk,
        f"Category {category.name} {state}",
        request=request,
    )
    messages.success(request, f"Category '{category.name}' has been {state}.")
    return redirect("categories:list")
