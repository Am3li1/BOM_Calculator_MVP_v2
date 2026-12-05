# apps/products/views.py

import re

from django.shortcuts import render, redirect

from apps.core.tenancy import company_object_or_404
from django.core.paginator import Paginator
from django.contrib.auth.decorators import login_required
from apps.core.decorators import admin_required, not_carpenter
from django.contrib import messages
from django.db.models import Q

from .models import Product
from .forms import ProductForm


# ── Product code generation ─────────────────────────────────────────
# Same slugify algorithm as apps/imports/services.py:_make_product_code
# — kept in sync deliberately so a manually-created product and an
# imported one with the same name land on the same code.

def _make_product_code(name):
    code = re.sub(r'[^A-Za-z0-9]+', '-', name.strip())
    return code.strip('-').upper()[:30]


def _generate_unique_product_code(name, company):
    """
    Slugifies `name` into a code, then resolves collisions by
    appending -2, -3, etc. Uniqueness is scoped to non-deleted
    products only (matches the existing business rule: product code
    uniqueness is enforced among the company's non-deleted records).
    """
    base = _make_product_code(name)
    code = base
    suffix = 2
    while Product.objects.for_company(company).filter(product_code=code, is_deleted=False).exists():
        tail = f'-{suffix}'
        code = f'{base[:30 - len(tail)]}{tail}'
        suffix += 1
    return code


@login_required
@not_carpenter
@admin_required
def product_list(request):
    """Shows all non-deleted products with search."""

    products = Product.objects.for_company(request.company).filter(is_deleted=False)

    # ── Search ──────────────────────────────────────────────────────
    search_query = request.GET.get('search', '').strip()
    if search_query:
        products = products.filter(
            Q(product_name__icontains=search_query) |
            Q(product_code__icontains=search_query)
        )

    # ── Status Filter ─────────────────────────────────────────────────
    status_filter = request.GET.get('status', '')
    if status_filter == 'active':
        products = products.filter(active=True)
    elif status_filter == 'inactive':
        products = products.filter(active=False)

    # ── Sort ─────────────────────────────────────────────────────────
    # ?sort=name_asc / name_desc switches to a flat, letters-first
    # alphabetical sort by product_name — digit-led names (e.g.
    # "3-Door Wardrobe") sort after letters.
    sort = request.GET.get('sort', '')

    if sort in ('name_asc', 'name_desc'):
        products = list(products)

        def _sort_key(product):
            first_char = product.product_name.strip()[:1]
            return (
                (0, product.product_name.lower())
                if first_char.isalpha()
                else (1, product.product_name.lower())
            )

        products.sort(key=_sort_key, reverse=(sort == 'name_desc'))

    next_sort = 'name_desc' if sort == 'name_asc' else 'name_asc'

    paginator = Paginator(products, 25)
    page_obj  = paginator.get_page(request.GET.get('page'))

    context = {
        'page_title': 'Products',
        'products': page_obj,
        'page_obj': page_obj,
        'search_query': search_query,
        'status_filter': status_filter,
        'total_count': len(products) if isinstance(products, list) else products.count(),
        'sort': sort,
        'next_sort': next_sort,
    }
    return render(request, 'products/list.html', context)


@login_required
@not_carpenter
@admin_required
def product_create(request):
    """
    Create a new product. product_code is generated automatically from
    product_name — never typed by the user.

    Special case: if a soft-deleted product whose generated code
    exactly matches this name's code exists, restore it and update its
    details instead of creating a duplicate row. This keeps the
    database clean and preserves historical BOM data.
    """
    if request.method == 'POST':
        form = ProductForm(request.POST)
        if form.is_valid():
            name = form.cleaned_data['product_name']
            candidate_code = _make_product_code(name)

            # ── Check for a soft-deleted product with the same
            #    (unsuffixed) generated code ──
            existing = Product.objects.for_company(request.company).filter(
                product_code__iexact=candidate_code,
                is_deleted=True
            ).first()

            if existing:
                # Restore it: update fields and un-delete. Reuses the
                # exact original code rather than generating a new one.
                existing.product_name = name
                existing.active = form.cleaned_data['active']
                existing.is_deleted = False
                existing.save()
                messages.success(
                    request,
                    f'Product "{existing.product_name}" has been restored '
                    f'and updated successfully.'
                )
            else:
                product = form.save(commit=False)
                product.company = request.company
                product.product_code = _generate_unique_product_code(name, request.company)
                product.save()
                messages.success(
                    request,
                    f'Product "{product.product_name}" created successfully.'
                )

            return redirect('products:list')
        else:
            messages.error(request, 'Please fix the errors below.')
    else:
        form = ProductForm()

    return render(request, 'products/form.html', {
        'page_title': 'Add Product',
        'form': form,
        'form_title': 'Add New Product',
        'submit_label': 'Create Product',
    })


@login_required
@not_carpenter
@admin_required
def product_edit(request, pk):
    """
    Edit an existing product. product_code is immutable after creation
    (it's used as an identifier elsewhere — imports, clone-restore
    matching) and is never shown or editable here.
    """
    product = company_object_or_404(Product, request.company, pk=pk, is_deleted=False)

    if request.method == 'POST':
        form = ProductForm(request.POST, instance=product)
        if form.is_valid():
            form.save()
            messages.success(
                request,
                f'Product "{product.product_name}" updated successfully.'
            )
            return redirect('products:list')
        else:
            messages.error(request, 'Please fix the errors below.')
    else:
        form = ProductForm(instance=product)

    return render(request, 'products/form.html', {
        'page_title': f'Edit — {product.product_name}',
        'form': form,
        'form_title': f'Edit Product: {product.product_name}',
        'submit_label': 'Save Changes',
        'product': product,
    })


@login_required
@not_carpenter
@admin_required
def product_delete(request, pk):
    """
    Soft delete — marks product as deleted but keeps data.
    Only responds to POST for security (no accidental GETs).
    """
    product = company_object_or_404(Product, request.company, pk=pk, is_deleted=False)

    if request.method == 'POST':
        product_name = product.product_name
        product.delete()   # calls our custom soft-delete method
        messages.success(
            request,
            f'Product "{product_name}" has been removed.'
        )

    return redirect('products:list')


def _copy_record(obj, exclude=(), **overrides):
    """
    Saves an exact copy of `obj` as a new row: every concrete field is
    copied except the primary key, auto timestamps and `exclude`, then
    `overrides` are applied. Used by Clone so nothing is ever left out.
    """
    skip = set(exclude) | {'created_at', 'updated_at'}
    values = {
        f.attname: getattr(obj, f.attname)
        for f in obj._meta.concrete_fields
        if not f.primary_key and f.name not in skip
    }
    values.update(overrides)
    return type(obj).objects.create(**values)


@login_required
@not_carpenter
@admin_required
def clone_product(request, pk):
    """
    Clones an existing product including all its BOM items and Wood Parts.

    GET:  Shows a confirmation form asking for the new product name.
    POST: Performs the clone and redirects to the new product's BOM page.
    The new product's code is generated automatically from its name —
    never typed by the user.

    The original product is never modified.
    Each cloned BOMItem and WoodPart becomes a completely independent
    database record — changes to the clone do not affect the original.
    """
    from django.db import transaction
    from apps.bom.models import BOMItem, WoodPart

    original = company_object_or_404(Product, request.company, pk=pk, is_deleted=False)

    # Pre-fill the suggested name so the user has something to edit
    suggested_name = f'Copy of {original.product_name}'

    if request.method == 'POST':
        new_name = request.POST.get('new_product_name', '').strip()

        errors = []
        if not new_name:
            errors.append('Product name is required.')

        if errors:
            for error in errors:
                messages.error(request, error)
            context = {
                'page_title': f'Clone — {original.product_name}',
                'original': original,
                'suggested_name': new_name or suggested_name,
            }
            return render(request, 'products/clone.html', context)

        # ── Perform the clone inside a transaction ──────────────────
        # If anything fails, the entire operation rolls back.
        # We never end up with a half-cloned product.

        try:
            with transaction.atomic():

                # Exact copy: every field is copied (so new fields are
                # picked up automatically) except the ones listed —
                # the new name/code and the record's own bookkeeping.
                cloned_product = _copy_record(
                    original,
                    exclude={'product_name', 'product_code', 'is_deleted'},
                    product_name=new_name,
                    product_code=_generate_unique_product_code(new_name, request.company),
                    is_deleted=False,
                )

                # Step 2: Copy all BOM Items, exactly
                bom_count = 0
                for item in BOMItem.objects.filter(product=original).order_by('pk'):
                    _copy_record(item, exclude={'product'}, product=cloned_product)
                    bom_count += 1

                # Step 3: Copy all Wood Parts, exactly — part grouping,
                # units, height, formula, everything — in original order.
                wood_count = 0
                for part in WoodPart.objects.filter(product=original).order_by('pk'):
                    _copy_record(part, exclude={'product'}, product=cloned_product)
                    wood_count += 1

            # Clone successful
            messages.success(
                request,
                f'"{original.product_name}" cloned successfully as '
                f'"{new_name}". '
                f'Copied {bom_count} BOM item(s) and {wood_count} wood part(s). '
                f'You can now edit the cloned product.'
            )

            # Redirect to the cloned product's BOM page
            # so the user can immediately start making changes
            return redirect('bom:list', product_pk=cloned_product.pk)

        except Exception as e:
            messages.error(
                request,
                f'Clone failed due to an unexpected error: {e}'
            )

    context = {
        'page_title': f'Clone — {original.product_name}',
        'original': original,
        'suggested_name': suggested_name,
    }
    return render(request, 'products/clone.html', context)