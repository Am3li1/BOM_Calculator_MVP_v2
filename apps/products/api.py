# apps/products/api.py
from decimal import Decimal

import hmac

from django.http import JsonResponse
from django.views.decorators.http import require_GET
from django.utils import timezone

from apps.core.models import Company

from .models import Product


def _company_for_key(api_key):
    """The company whose api_key matches (constant-time), or None.
    Each company has its own key; an empty key disables the API for it."""
    if not api_key:
        return None
    for company in Company.objects.filter(active=True).exclude(api_key=''):
        if hmac.compare_digest(company.api_key.encode(), api_key.encode()):
            return company
    return None


def _get_product_cost(product):
    """
    Same calculation as apps.costing.views.cost_sheet's grand total:
    Standard BOM (BOMItem.cost) + Dimensional BOM (WoodPart.cost).
    Duplicated here rather than imported — matches the existing pattern
    in apps.quotations.services.get_product_base_cost (see that
    function's docstring: consolidate into a shared helper if
    apps.costing is ever refactored to expose one).
    """
    from apps.bom.models import BOMItem, WoodPart

    bom_total = sum(
        (item.cost for item in BOMItem.objects.filter(product=product).select_related('resource')),
        Decimal('0')
    )
    dimensional_total = sum(
        (part.cost for part in WoodPart.objects.filter(product=product).select_related('resource')),
        Decimal('0')
    )
    return bom_total + dimensional_total


@require_GET
def product_cost_api(request, product_code):
    """
    Read-only, cross-system endpoint. Elite Furniture Mart's separate
    sales system calls this to fetch a live manufacturing cost for the
    products it sources from Anna Furniture, keyed by product_code (the
    same stable identifier already used for import-matching — see
    CLAUDE.md's Upsert behaviour table).

    Auth is a shared-secret header, not Django sessions — this is a
    server-to-server call between two separate Django projects, not a
    logged-in browser request. Both systems sit on the same Tailscale
    network per CLAUDE.md's deployment notes, so this never touches the
    public internet, but the key still guards against anything else on
    the tailnet reading cost data.
    """
    company = _company_for_key(request.headers.get('X-API-Key'))
    if company is None:
        return JsonResponse({'error': 'Invalid or missing API key'}, status=401)

    # The key decides the company: a product of another company is a 404.
    try:
        product = Product.objects.for_company(company).get(product_code__iexact=product_code, is_deleted=False)
    except (Product.DoesNotExist, Product.MultipleObjectsReturned):
        return JsonResponse({'error': 'Product not found'}, status=404)

    cost = _get_product_cost(product)

    return JsonResponse({
        'product_code': product.product_code,
        'product_name': product.product_name,
        'hsn_code': product.hsn_code,
        'gst_rate': str(product.gst_rate),
        'cost': str(cost),
        'active': product.active,
        'as_of': timezone.now().isoformat(),
    })