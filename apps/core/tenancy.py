# apps/core/tenancy.py
#
# Multi-tenancy helpers. Scoping is EXPLICIT: every query on a
# company-owned model goes through .for_company(company), and every
# object fetch in a view goes through company_object_or_404(), so an id
# belonging to another company is a 404. See CLAUDE.md "Multi-tenancy".

from django.db import models
from django.shortcuts import get_object_or_404


class CompanyQuerySet(models.QuerySet):
    def for_company(self, company):
        """Rows of `company` only. None (no company) → nothing."""
        if company is None:
            return self.none()
        return self.filter(company=company)


CompanyManager = models.Manager.from_queryset(CompanyQuerySet)


def scoped(model_or_qs, company):
    """Queryset of a company-owned model (or a queryset of one) limited to `company`."""
    qs = model_or_qs._default_manager.all() if isinstance(model_or_qs, type) else model_or_qs
    return qs.for_company(company) if hasattr(qs, 'for_company') else qs.none()


def company_object_or_404(model_or_qs, company, **lookup):
    """get_object_or_404 limited to `company` — another tenant's id is a 404."""
    return get_object_or_404(scoped(model_or_qs, company), **lookup)
