# apps/resources/models.py

from django.db import models
from apps.core.tenancy import CompanyManager
from decimal import Decimal

# ── Canonical unit code -> full label ──────────────────────────────
# Single source of truth for "what does this unit code mean". The
# short CODE (left side) is what's actually stored on Resource.unit
# and on WoodPart's width/breadth/height/length_unit fields, and is
# what's shown everywhere in the Standard BOM and Dimensional BOM
# (list/detail/add-item screens) — short form there is intentional,
# it's what fits in a cost table.
#
# The full LABEL (right side) is only used where we want a reader
# who isn't necessarily familiar with the abbreviations to pick the
# right one without guessing — currently just the Add/Edit Resource
# Unit dropdown. Both apps.resources.forms.ResourceForm and
# apps.bom.views's woodpart_add/woodpart_edit pull their choices from
# this one list so they can't drift out of sync with each other.
#
# NOTE: this only covers units going forward — it does not migrate or
# validate any unit values already sitting in the database (e.g. an
# old resource could still have a legacy free-text value like '1set'
# or 'feet' saved on it). Editing such a resource just won't show a
# pre-selected match in this fixed dropdown; the stored value itself
# is left untouched.
UNIT_CHOICES = [
    ('cft',    'Cubic Feet'),
    ('cm',     'Centimeters'),
    ('days',   'Days'),
    ('ft',     'Feet'),
    ('in',     'Inches'),
    ('kg',     'Kilograms'),
    ('litres', 'Litres'),
    ('m',      'Meters'),
    ('mm',     'Millimeters'),
    ('nos',    'Numbers'),
    ('pkt',    'Packet'),
    ('roll',   'Roll'),
    ('set',    'Set'),
    ('sqft',   'Square Feet'),
]

# Subset of UNIT_CHOICES that make sense for a physical dimension
# (WoodPart width/breadth/height/length) — excludes non-dimensional
# units like kg/days/litres/pkt/roll/set that only apply to Resource
# itself, not to a measured piece of material.
DIMENSIONAL_UNIT_CODES = ['cm', 'cft', 'ft', 'in', 'm', 'mm', 'nos', 'sqft']

DIMENSIONAL_UNIT_CHOICES = [
    (code, label) for code, label in UNIT_CHOICES
    if code in DIMENSIONAL_UNIT_CODES
]

class ResourceCategory(models.Model):
    """
    Stores resource categories as database records.
    Administrators can add/rename/remove without code changes.
    """
    # Tenant — see CLAUDE.md "Multi-tenancy". Always query through
    # X.objects.for_company(company).
    company = models.ForeignKey(
        'core.Company', on_delete=models.PROTECT, related_name='+',
    )
    objects = CompanyManager()

    name = models.CharField(max_length=100)
    sort_order = models.PositiveIntegerField(default=0)
    active = models.BooleanField(default=True)
    # material_type / default_unit REMOVED — wrong granularity,
    # Carpentry Materials holds both Teak and Plywood.

    class Meta:
        ordering = ['sort_order', 'name']
        verbose_name = "Resource Category"
        verbose_name_plural = "Resource Categories"
        unique_together = [['company', 'name']]

    def __str__(self):
        return self.name
    
    @classmethod
    def get_available_names(cls, company):
        """
        Every category name that should appear in a category dropdown:
        active ResourceCategory rows, PLUS any category name actually
        in use on a Resource but not (yet) registered as a
        ResourceCategory — e.g. categories that came in via Excel
        import, which write directly to Resource.category as free
        text and don't create a ResourceCategory row.

        Without this fallback, the Add/Edit Resource form's dropdown
        only shows what's in ResourceCategory — which can be empty or
        incomplete even when Resources already have real category
        values, making it impossible to pick an existing category for
        a new resource. Returns a sorted list of plain name strings.
        """
        db_categories = cls.objects.for_company(company).filter(
            active=True
        ).values_list('name', flat=True)

        in_use_categories = Resource.objects.for_company(company).exclude(
            category=''
        ).values_list('category', flat=True).distinct()

        all_names = set(list(db_categories) + list(in_use_categories))

        def _sort_key(name):
            # Letters-first alphabetical (case-insensitive); anything
            # starting with a digit, symbol, or quote sorts after.
            first_char = name.strip()[:1]
            return (0, name.lower()) if first_char.isalpha() else (1, name.lower())

        return sorted(all_names, key=_sort_key)
    
class Resource(models.Model):
    """
    Represents a raw material, labour type, or overhead cost item.

    Rate priority chain (what costing actually uses):
        1. manual_override_rate  — if user has deliberately set one
        2. preferred supplier rate — if one supplier is marked preferred
        3. lowest active supplier rate — cheapest available supplier
        4. self.rate — original master rate, ultimate fallback

    This means:
        - Resources with no suppliers → use self.rate (unchanged behaviour)
        - Resources with suppliers → auto-use best available rate
        - User can override any time for business reasons
    """

    # Tenant — see CLAUDE.md "Multi-tenancy". Always query through
    # X.objects.for_company(company).
    company = models.ForeignKey(
        'core.Company', on_delete=models.PROTECT, related_name='+',
    )
    objects = CompanyManager()

    resource_name = models.CharField(max_length=255)

    # ── Tamil display layer ──────────────────────────────────────
    # resource_name stays the English canonical name used everywhere
    # (costing, exports, imports). These only help carpenters read and
    # search — see CLAUDE.md Carpenter Entry and apps.core.search.
    name_ta = models.CharField(
        max_length=255,
        blank=True,
        default='',
        help_text="Tamil display name (optional)."
    )
    aliases = models.TextField(
        blank=True,
        default='',
        help_text="Other names this resource is known by, English or Tamil — one per line."
    )

    category = models.CharField(
        max_length=100,
        help_text="Category this resource belongs to."
    )

    unit = models.CharField(
        max_length=50,
        help_text="Unit of measurement e.g. cft, sqft, kg, day, nos"
    )

    MATERIAL_TYPE_CHOICES = [
        ('sheet',      'Sheet Material (SFT formula)'),
        ('solid_wood', 'Solid Wood (CFT formula)'),
        ('other',      'Other / Not Dimensional'),
    ]
    material_type = models.CharField(
        max_length=20,
        choices=MATERIAL_TYPE_CHOICES,
        default='other',
        help_text=(
            "Drives WoodPart formula selection. Set to 'Solid Wood' for "
            "Teak/Country Wood (CFT: W×B×L÷divisor), 'Sheet Material' for "
            "Plywood/MDF/PLPB (SFT: W×L, no divisor)."
        ),
    )

    rate = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        help_text=(
            "Master rate. Used as fallback when no supplier "
            "links exist."
        )
    )

    # ── Supplier override ─────────────────────────────────────────
    manual_override_rate = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        help_text=(
            "When set, this rate is used for all costing — "
            "overriding supplier rates. "
            "Clear this field to revert to automatic supplier pricing."
        )
    )

    override_reason = models.CharField(
        max_length=255,
        blank=True,
        help_text=(
            "Optional note explaining why the override was set. "
            "e.g. 'Better quality', 'Existing credit terms'"
        )
    )


    active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['category', 'resource_name']
        verbose_name = "Resource"
        verbose_name_plural = "Resources"
        unique_together = [['company', 'resource_name', 'category']]

    def __str__(self):
        return (
            f"{self.resource_name} ({self.category})"
            f" — ₹{self.effective_rate}/{self.unit}"
        )

    def save(self, *args, **kwargs):
        from apps.core.search import normalize_text, normalize_multiline
        self.name_ta = normalize_text(self.name_ta)
        self.aliases = normalize_multiline(self.aliases)
        # A NEW resource priced per sq ft is a two-dimensional (sheet)
        # material: same ft units and W × L formula as plywood. Existing
        # resources are left exactly as they are.
        if self._state.adding and (self.unit or '').strip().lower() == 'sqft':
            self.material_type = 'sheet'
        super().save(*args, **kwargs)

    # ── Rate properties ───────────────────────────────────────────

    @property
    def lowest_supplier_rate(self):
        """
        The cheapest rate among all active supplier links.
        Returns None if no active supplier links exist.

        This is purely informational — it does NOT affect costing
        unless no preferred supplier or override is set.
        """
        active_links = self.supplier_links.filter(active=True)
        if not active_links.exists():
            return None
        cheapest = active_links.order_by('supplier_rate').first()
        return cheapest.supplier_rate

    @property
    def preferred_supplier_rate(self):
        """
        The rate from the supplier marked as preferred.
        Returns None if no preferred supplier is set.

        Preferred ≠ cheapest. The company may prefer a supplier
        for quality, reliability, or payment terms.
        """
        preferred = self.supplier_links.filter(
            preferred=True,
            active=True
        ).first()
        if preferred:
            return preferred.supplier_rate
        return None

    @property
    def effective_rate(self):
        """
        THE rate the costing engine uses. Single source of truth.

        Priority:
            1. manual_override_rate (deliberate business decision)
            2. preferred supplier rate (chosen supplier)
            3. lowest active supplier rate (cheapest available)
            4. self.rate (master rate — no suppliers exist)
        """
        if self.manual_override_rate is not None:
            return self.manual_override_rate

        preferred = self.preferred_supplier_rate
        if preferred is not None:
            return preferred

        lowest = self.lowest_supplier_rate
        if lowest is not None:
            return lowest

        return self.rate

    @property
    def effective_rate_source(self):
        """
        Explains WHERE effective_rate comes from.
        Used in UI to show users what the system is doing.

        Returns a dict:
            source:   'override' | 'preferred' | 'lowest' | 'master'
            label:    Human-readable description
            rate:     The actual rate value
            supplier: Supplier name (or None)
        """
        if self.manual_override_rate is not None:
            return {
                'source':   'override',
                'label':    'Manual Override',
                'rate':     self.manual_override_rate,
                'supplier': None,
                'reason':   self.override_reason or '',
            }

        preferred_link = self.supplier_links.filter(
            preferred=True, active=True
        ).first()
        if preferred_link:
            return {
                'source':   'preferred',
                'label':    'Preferred Supplier',
                'rate':     preferred_link.supplier_rate,
                'supplier': preferred_link.supplier.supplier_name,
                'reason':   '',
            }

        cheapest_link = self.supplier_links.filter(
            active=True
        ).order_by('supplier_rate').first()
        if cheapest_link:
            return {
                'source':   'lowest',
                'label':    'Lowest Supplier Rate',
                'rate':     cheapest_link.supplier_rate,
                'supplier': cheapest_link.supplier.supplier_name,
                'reason':   '',
            }

        return {
            'source':   'master',
            'label':    'Master Rate',
            'rate':     self.rate,
            'supplier': None,
            'reason':   '',
        }