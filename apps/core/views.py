# apps/core/views.py

from django.shortcuts import render
from django.contrib.auth.decorators import login_required
from apps.core.decorators import not_carpenter
from apps.products.models import Product
from apps.resources.models import Resource
from apps.bom.models import BOMItem, WoodPart
from apps.suppliers.models import Supplier


@login_required
@not_carpenter
def dashboard(request):
    """
    Main dashboard view.
    
    @login_required means: if the user is not logged in,
    Django automatically redirects them to LOGIN_URL
    (which we set in settings.py as /accounts/login/)
    """

    # ── Summary Counts ──────────────────────────────────────────────
    company = request.company
    total_products = Product.objects.for_company(company).filter(is_deleted=False).count()
    total_resources = Resource.objects.for_company(company).filter(active=True).count()
    total_bom_items = BOMItem.objects.filter(product__company=company).count()
    total_wood_parts = WoodPart.objects.filter(product__company=company).count()
    total_suppliers  = Supplier.objects.for_company(company).filter(active=True).count()

    # Portfolio cost = Standard BOM + Dimensional BOM, across all
    # products (rule change — see CLAUDE.md for history).
    # Uses effective_rate (supplier/override aware) via Python property.
    all_bom_items    = BOMItem.objects.select_related('resource').filter(product__company=company)
    all_wood_parts   = WoodPart.objects.select_related('resource').filter(product__company=company)
    portfolio_cost   = (
        sum(item.cost for item in all_bom_items)
        + sum(part.cost for part in all_wood_parts)
    )

    # ── Recently Updated Resources ──────────────────────────────────
    recent_resources = Resource.objects.for_company(company).filter(
        active=True
    ).order_by('-updated_at')[:5]

    # ── Recently Added Products ─────────────────────────────────────
    recent_products = Product.objects.for_company(company).filter(
        is_deleted=False
    ).order_by('-created_at')[:5]

    context = {
        'total_products': total_products,
        'total_resources': total_resources,
        'total_bom_items': total_bom_items,
        'total_wood_parts': total_wood_parts,
        'total_suppliers': total_suppliers,
        'portfolio_cost': portfolio_cost,
        'recent_resources': recent_resources,
        'recent_products': recent_products,
        'page_title': 'Dashboard',
    }

    return render(request, 'core/dashboard.html', context)

# ── Company settings (admin) ────────────────────────────────────────
# The company's own details and its quotation markup tiers. These used to
# be Django-admin only; the Django admin is now platform-superuser only
# (it shows every company), so each company manages them here.

from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.shortcuts import redirect
from django.views.decorators.http import require_POST

from apps.core.decorators import admin_required
from apps.core.models import SystemConfig
from apps.core.tenancy import company_object_or_404


@login_required
@not_carpenter
@admin_required
def company_settings(request):
    from apps.quotations.models import MarkupTier
    from .forms import CompanySettingsForm

    config = SystemConfig.get_config(request.company)
    if request.method == 'POST':
        form = CompanySettingsForm(request.POST, instance=config)
        if form.is_valid():
            form.save()
            messages.success(request, 'Company settings saved.')
            return redirect('core:company_settings')
        messages.error(request, 'Please fix the errors below.')
    else:
        form = CompanySettingsForm(instance=config)

    return render(request, 'core/company_settings.html', {
        'page_title': 'Company Settings',
        'form': form,
        'markup_tiers': MarkupTier.objects.for_company(request.company).order_by('percentage'),
    })


@login_required
@not_carpenter
@admin_required
@require_POST
def markup_tier_add(request):
    from apps.quotations.models import MarkupTier

    name = request.POST.get('name', '').strip()[:100]
    try:
        percentage = Decimal(request.POST.get('percentage', '').strip())
        if not percentage.is_finite() or percentage < 0 or percentage >= 1000:
            raise InvalidOperation
    except (InvalidOperation, ValueError):
        percentage = None

    if not name or percentage is None:
        messages.error(request, 'Enter a name and a markup between 0 and 999.99 %.')
    else:
        MarkupTier.objects.create(company=request.company, name=name, percentage=percentage)
        messages.success(request, f'Markup tier "{name}" added.')
    return redirect('core:company_settings')


@login_required
@not_carpenter
@admin_required
@require_POST
def markup_tier_toggle(request, pk):
    from apps.quotations.models import MarkupTier

    tier = company_object_or_404(MarkupTier, request.company, pk=pk)
    tier.active = not tier.active
    tier.save(update_fields=['active'])
    messages.success(request, f'Markup tier "{tier.name}" {"activated" if tier.active else "deactivated"}.')
    return redirect('core:company_settings')
