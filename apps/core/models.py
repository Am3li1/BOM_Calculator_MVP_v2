# apps/core/models.py

from django.db import models
from django.db.models.functions import Lower


class Company(models.Model):
    """
    A tenant. Every piece of business data (products, resources,
    suppliers, BOM, submissions, quotations, ...) belongs to exactly one
    Company, and users only ever see their own company's rows.
    See CLAUDE.md "Multi-tenancy".
    """
    name = models.CharField(max_length=255)
    api_key = models.CharField(
        max_length=255, blank=True, default='',
        help_text="Secret for the read-only product cost API. Empty = API disabled for this company.",
    )
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']
        verbose_name_plural = 'Companies'
        constraints = [
            models.UniqueConstraint(Lower('name'), name='core_company_name_ci_unique'),
        ]

    def __str__(self):
        return self.name


class SystemConfig(models.Model):
    """
    Per-company configuration (one row per Company).

    Note: wood_divisor used to live here but was removed — the wood
    quantity divisor is no longer a global setting. The two built-in
    material_type formulas use a fixed constant (see
    apps.bom.models._BUILTIN_DIVISOR), and custom formulas
    (Resource/WoodPart.formula_expression) have the user type the
    divisor literally, e.g. ".../166".
    """

    company = models.OneToOneField(
        Company, on_delete=models.CASCADE, related_name='config', null=True,
    )
    company_state = models.CharField(max_length=50, default='Tamil Nadu')
    company_gstin = models.CharField(max_length=20, blank=True)
    
    company_name = models.CharField(
        max_length=255,
        default='My Company',
        help_text="Your company name, shown in reports and headers."
    )
    company_address = models.TextField(
        blank=True,
        help_text="Company address shown on quotations, invoices, and PDFs."
    )

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "System Configuration"
        verbose_name_plural = "System Configuration"

    def __str__(self):
        return f"{self.company_name} — Config"

    @classmethod
    def get_config(cls, company):
        """
        The config row of `company`, created with defaults on first use.

            config = SystemConfig.get_config(request.company)
        """
        obj, _ = cls.objects.get_or_create(
            company=company, defaults={'company_name': company.name},
        )
        return obj