from decimal import Decimal

from django.test import TestCase

from apps.core.units import to_inches, to_feet
from apps.core.testing import make_company, make_user, tc  # noqa: F401


class UnitConversionTests(TestCase):
    """Locks in the length-unit conversion math used by WoodPart."""

    def test_to_inches_feet(self):
        self.assertEqual(to_inches(1, 'ft'), Decimal('12'))

    def test_to_inches_mm(self):
        self.assertAlmostEqual(float(to_inches(25.4, 'mm')), 1.0, places=9)

    def test_to_feet_inches(self):
        self.assertEqual(to_feet(12, 'in'), Decimal('1'))

    def test_to_feet_metres(self):
        self.assertAlmostEqual(float(to_feet(1, 'm')), 3.28084, places=4)

    def test_invalid_unit_raises(self):
        with self.assertRaises(ValueError):
            to_inches(5, 'sqft')


class SafeEvalTests(TestCase):
    """Tests for the safe formula expression evaluator."""

    def setUp(self):
        from apps.core.safe_eval import evaluate_formula, FormulaError
        self.evaluate_formula = evaluate_formula
        self.FormulaError = FormulaError
        self.vars = {
            'width_in': 2, 'breadth_in': 2, 'length_ft': 8,
            'pieces': 4, 'divisor': 144, 'height_in': 0,
        }

    def test_basic_arithmetic(self):
        result = self.evaluate_formula(
            'width_in * breadth_in * length_ft * pieces / divisor', self.vars
        )
        self.assertAlmostEqual(result, (2 * 2 * 8 * 4) / 144, places=9)

    def test_unknown_variable_raises(self):
        with self.assertRaises(self.FormulaError):
            self.evaluate_formula('width_in * nonexistent_var', self.vars)

    def test_syntax_error_raises(self):
        with self.assertRaises(self.FormulaError):
            self.evaluate_formula('width_in * * breadth_in', self.vars)

    def test_division_by_zero_raises(self):
        with self.assertRaises(self.FormulaError):
            self.evaluate_formula('width_in / 0', self.vars)

    def test_max_function_works(self):
        result = self.evaluate_formula('max(height_in, 1)', self.vars)
        self.assertEqual(result, 1)

    def test_disallowed_function_call_raises(self):
        with self.assertRaises(self.FormulaError):
            self.evaluate_formula('__import__("os")', self.vars)

    def test_attribute_access_raises(self):
        # Blocks the classic sandbox-escape pattern
        # (''.__class__.__mro__[1].__subclasses__() etc)
        with self.assertRaises(self.FormulaError):
            self.evaluate_formula('width_in.__class__', self.vars)

    def test_empty_formula_raises(self):
        with self.assertRaises(self.FormulaError):
            self.evaluate_formula('   ', self.vars)


class SearchByNameTests(TestCase):
    """apps.core.search.search_by_name — English name, name_ta and aliases."""

    def setUp(self):
        from apps.resources.models import Resource
        from apps.bom.models import Part

        self.Resource = Resource
        self.Part = Part
        self.teak = Resource.objects.create(company=tc(), 
            resource_name='Teak Wood', category='Carpentry Materials',
            unit='cft', rate=Decimal('1000'),
            name_ta='தேக்கு மரம்', aliases='Burma Teak\nசாகுவான்',
        )
        self.ply = Resource.objects.create(company=tc(), 
            resource_name='Plywood 6mm', category='Carpentry Materials',
            unit='sqft', rate=Decimal('80'),
            name_ta='ஒட்டு பலகை',
        )
        self.leg = Part.objects.create(company=tc(), name='Leg 1', name_ta='கால் 1', aliases='Front leg')
        Part.objects.create(company=tc(), name='Table Top', name_ta='மேசை மேல்பகுதி')

    def _search(self, query, model=None, field='resource_name'):
        from apps.core.search import search_by_name
        model = model or self.Resource
        return list(search_by_name(model.objects.all(), query, field))

    def test_english_name_is_case_insensitive(self):
        self.assertEqual(self._search('teak'), [self.teak])
        self.assertEqual(self._search('TEAK WOOD'), [self.teak])

    def test_tamil_name_exact_and_substring(self):
        self.assertEqual(self._search('தேக்கு மரம்'), [self.teak])
        self.assertEqual(self._search('தேக்கு'), [self.teak])
        self.assertEqual(self._search('பலகை'), [self.ply])

    def test_alias_match_english_and_tamil(self):
        self.assertEqual(self._search('burma'), [self.teak])
        self.assertEqual(self._search('சாகுவான்'), [self.teak])

    def test_decomposed_tamil_query_matches_composed_value(self):
        import unicodedata
        # The vowel sign in கொ (U+0BCA) decomposes under NFD into
        # U+0BC6 + U+0BBE — visually identical, different code points.
        word = 'கொட்டை'
        nfd = unicodedata.normalize('NFD', word)
        self.assertNotEqual(nfd, unicodedata.normalize('NFC', word))

        nut = self.Resource.objects.create(company=tc(), 
            resource_name='Nut', category='Hardware', unit='nos',
            rate=Decimal('2'), name_ta=nfd,
        )
        nut.refresh_from_db()
        self.assertEqual(nut.name_ta, unicodedata.normalize('NFC', word))
        self.assertEqual(self._search(nfd), [nut])

    def test_query_whitespace_is_trimmed(self):
        self.assertEqual(self._search('  teak   wood '), [self.teak])

    def test_empty_query_returns_everything(self):
        self.assertEqual(len(self._search('')), 2)
        self.assertEqual(len(self._search(None)), 2)

    def test_no_match_returns_nothing(self):
        self.assertEqual(self._search('steel'), [])
        self.assertEqual(self._search('இரும்பு'), [])

    def test_works_on_part(self):
        self.assertEqual(self._search('கால்', self.Part, 'name'), [self.leg])
        self.assertEqual(self._search('front', self.Part, 'name'), [self.leg])
        self.assertEqual(self._search('leg 1', self.Part, 'name'), [self.leg])


# ════════════════════════════════════════════════════════════════════
# MULTI-TENANCY — SECURITY-CRITICAL. One company must never see or change
# another company's data. See CLAUDE.md "Multi-tenancy".
# ════════════════════════════════════════════════════════════════════

import os
import tempfile

import openpyxl
from django.contrib.auth.models import User
from django.test import override_settings
from django.urls import get_resolver, reverse
from django.urls.converters import IntConverter

_MODEL_BACKEND = 'django.contrib.auth.backends.ModelBackend'
SECRET = 'Alpha Secret'   # every Company A name contains this


def _make_tenant_data(company, prefix):
    """One of everything for `company`, every name starting with prefix."""
    from apps.bom.models import BOMItem, Part, WoodPart
    from apps.carpenter.models import BOMSubmission, SubmissionLine
    from apps.imports.models import ImportLog
    from apps.products.models import Product
    from apps.quotations.models import Customer, Invoice, MarkupTier, Quotation
    from apps.resources.models import Resource, ResourceCategory
    from apps.suppliers.models import ResourceSupplier, Supplier

    d = {}
    d['product'] = Product.objects.create(
        company=company, product_name=f'{prefix} Wardrobe', product_code=f'{prefix[:5].upper()}-WRD')
    d['category'] = ResourceCategory.objects.create(company=company, name=f'{prefix} Category')
    d['resource'] = Resource.objects.create(
        company=company, resource_name=f'{prefix} Teak', category=f'{prefix} Category',
        material_type='solid_wood', unit='cft', rate=Decimal('4321.99'))
    d['supplier'] = Supplier.objects.create(company=company, supplier_name=f'{prefix} Timber')
    d['link'] = ResourceSupplier.objects.create(
        resource=d['resource'], supplier=d['supplier'], supplier_rate=Decimal('4000'), preferred=True)
    d['part'] = Part.objects.create(company=company, name=f'{prefix} Door')
    d['bom_item'] = BOMItem.objects.create(product=d['product'], resource=d['resource'], quantity=Decimal('2'))
    d['wood_part'] = WoodPart.objects.create(
        product=d['product'], resource=d['resource'], part=d['part'], part_name=d['part'].name,
        width=2, breadth=1, length=6, pieces=2, width_unit='in', breadth_unit='in', length_unit='ft')
    d['submission'] = BOMSubmission.objects.create(
        company=company, product=d['product'], status=BOMSubmission.STATUS_PENDING)
    SubmissionLine.objects.create(submission=d['submission'], line_type='bom',
                                  resource=d['resource'], quantity=Decimal('3'))
    d['customer'] = Customer.objects.create(company=company, name=f'{prefix} Customer',
                                            state='Tamil Nadu', gst_number='33AAQPA5503L1ZT')
    d['tier'] = MarkupTier.objects.create(company=company, name=f'{prefix} Retail', percentage=Decimal('20'))
    d['quotation'] = Quotation.objects.create(company=company, quotation_number='QTN-2026-0001',
                                              customer=d['customer'], status='accepted')
    d['invoice'] = Invoice.objects.create(company=company, invoice_number='INV-2026-0001',
                                          quotation=d['quotation'])
    d['import_log'] = ImportLog.objects.create(company=company, file_name=f'{prefix}.xlsx')
    return d


def _iter_named_urls(patterns, namespace=None):
    from django.urls import URLPattern, URLResolver
    for entry in patterns:
        if isinstance(entry, URLResolver):
            yield from _iter_named_urls(entry.url_patterns, entry.namespace or namespace)
        elif isinstance(entry, URLPattern) and entry.name and namespace:
            yield namespace, entry


@override_settings(BOM_ASSISTANT_API_KEY='')
class _TwoCompanies(TestCase):
    """Company A (the victim, created first so its ids are the lower ones)
    and Company B, whose admin tries to reach A's data."""

    @classmethod
    def setUpTestData(cls):
        cls.company_a = make_company('Alpha Furniture', api_key='key-alpha')
        cls.company_b = make_company('Beta Furniture', api_key='key-beta')
        cls.a = _make_tenant_data(cls.company_a, SECRET)
        cls.b = _make_tenant_data(cls.company_b, 'Beta Public')
        cls.admin_a = make_user('admin_a', password='x', company=cls.company_a, is_staff=True)
        cls.admin_b = make_user('admin_b', password='x', company=cls.company_b, is_staff=True)

    def login_b(self):
        self.client.force_login(self.admin_b, backend=_MODEL_BACKEND)


class TenantIsolationSweepTests(_TwoCompanies):
    """Walks every app URL as Company B's admin using Company A's ids."""

    NAMESPACES = {'core', 'accounts', 'products', 'resources', 'suppliers',
                  'bom', 'costing', 'imports', 'quotations'}

    def _a_only_ids(self):
        a_ids = {obj.pk for obj in self.a.values()} | {self.admin_a.pk}
        b_ids = {obj.pk for obj in self.b.values()} | {self.admin_b.pk}
        ids = a_ids - b_ids
        self.assertTrue(ids, 'Company A needs ids that Company B does not have')
        return sorted(ids)

    def _snapshot(self):
        from apps.bom.models import BOMItem, WoodPart
        a = self.a
        return (
            [type(o).objects.filter(pk=o.pk).values().first() for o in a.values()],
            BOMItem.objects.filter(product=a['product']).count(),
            WoodPart.objects.filter(product=a['product']).count(),
            User.objects.get(pk=self.admin_a.pk).password,
        )

    def test_company_b_admin_cannot_reach_company_a_objects(self):
        self.login_b()
        before = self._snapshot()
        ids = self._a_only_ids()
        checked = 0

        for namespace, pattern in _iter_named_urls(get_resolver().url_patterns):
            if namespace not in self.NAMESPACES:
                continue
            converters = getattr(pattern.pattern, 'converters', {})
            if not any(isinstance(c, IntConverter) for c in converters.values()):
                continue
            for value in ids:
                kwargs = {name: value if isinstance(conv, IntConverter) else 'x'
                          for name, conv in converters.items()}
                url = reverse(f'{namespace}:{pattern.name}', kwargs=kwargs)
                for method in ('get', 'post'):
                    with self.subTest(url=url, method=method):
                        response = getattr(self.client, method)(url)
                        self.assertIn(response.status_code, (404, 405))
                        self.assertNotIn(SECRET, response.content.decode(errors='ignore'))
                        checked += 1

        self.assertGreaterEqual(checked, 60)          # the sweep really ran
        self.assertEqual(self._snapshot(), before)    # nothing of A changed

    def test_company_b_pages_never_show_company_a_data(self):
        self.login_b()
        checked = 0
        for namespace, pattern in _iter_named_urls(get_resolver().url_patterns):
            if namespace not in self.NAMESPACES:
                continue
            converters = getattr(pattern.pattern, 'converters', {})
            if any(isinstance(c, IntConverter) for c in converters.values()):
                continue
            url = reverse(f'{namespace}:{pattern.name}', kwargs={n: 'x' for n in converters})
            with self.subTest(url=url):
                response = self.client.get(url + '?search=&q=')
                self.assertNotIn(SECRET, response.content.decode(errors='ignore'))
                checked += 1
        self.assertGreaterEqual(checked, 15)

    def test_company_b_sees_its_own_data(self):
        self.login_b()
        for url in (reverse('products:list'), reverse('resources:list'),
                    reverse('suppliers:supplier_list'), reverse('costing:list')):
            with self.subTest(url=url):
                self.assertContains(self.client.get(url), 'Beta Public')

    def test_full_export_contains_only_own_company(self):
        self.login_b()
        response = self.client.get(reverse('costing:export_full'))
        self.assertEqual(response.status_code, 200)
        fd, path = tempfile.mkstemp(suffix='.xlsx')
        try:
            with os.fdopen(fd, 'wb') as fh:
                fh.write(response.content)
            workbook = openpyxl.load_workbook(path)
            cells = ' '.join(str(c.value) for ws in workbook for row in ws.iter_rows() for c in row)
            workbook.close()
        finally:
            os.remove(path)
        self.assertIn('Beta Public', cells)
        self.assertNotIn(SECRET, cells)

    def test_user_management_lists_only_own_company(self):
        self.login_b()
        response = self.client.get(reverse('accounts:user_list'))
        self.assertContains(response, 'admin_b')
        self.assertNotContains(response, 'admin_a')

    def test_same_names_allowed_in_different_companies(self):
        from apps.resources.forms import ResourceForm
        from apps.suppliers.forms import SupplierForm
        form = ResourceForm(company=self.company_b, categories=[f'{SECRET} Category'], data={
            'resource_name': f'{SECRET} Teak', 'category': f'{SECRET} Category',
            'material_type': 'other', 'unit': 'nos', 'rate': '1', 'active': 'on',
        })
        self.assertTrue(form.is_valid(), form.errors)
        self.assertTrue(SupplierForm(company=self.company_b,
                                     data={'supplier_name': f'{SECRET} Timber', 'active': 'on'}).is_valid())
        # …but still unique inside one company.
        self.assertFalse(SupplierForm(company=self.company_a,
                                      data={'supplier_name': f'{SECRET} Timber', 'active': 'on'}).is_valid())

    def test_quotation_form_refuses_other_company_product(self):
        from apps.quotations.forms import QuotationItemForm
        form = QuotationItemForm(company=self.company_b, data={
            'product': self.a['product'].pk, 'quantity': 1, 'markup_tier': self.b['tier'].pk,
        })
        self.assertFalse(form.is_valid())
        self.assertIn('product', form.errors)

    def test_reviewer_learns_only_from_own_company(self):
        from apps.bom import reviewer
        profiles = reviewer.product_profiles(self.company_b)
        self.assertIn(self.b['product'].pk, profiles)
        self.assertNotIn(self.a['product'].pk, profiles)

    def test_line_cleaning_rejects_other_company_resource(self):
        from apps.bom.services import LineError, clean_bom_line
        with self.assertRaises(LineError):
            clean_bom_line(self.a['resource'].pk, '2', company=self.company_b)
        self.assertEqual(
            clean_bom_line(self.b['resource'].pk, '2', company=self.company_b)['resource'],
            self.b['resource'])


class TenantPublicLinkTests(_TwoCompanies):
    """The carpenter magic link has no user — the link's company is the tenant."""

    def _link(self, submission):
        return reverse('carpenter:link_form', kwargs={'token': submission.token})

    def _open_link(self, company):
        from apps.carpenter.models import BOMSubmission
        return BOMSubmission.objects.create(company=company, product=None)

    def test_link_never_shows_other_company_materials_or_products(self):
        response = self.client.get(self._link(self._open_link(self.company_b)))
        self.assertEqual(response.status_code, 200)
        body = response.content.decode()
        self.assertIn('Beta Public Teak', body)
        self.assertNotIn(SECRET, body)

    def test_posting_other_company_resource_is_rejected(self):
        from apps.carpenter.models import SubmissionLine
        submission = self._open_link(self.company_b)
        response = self.client.post(self._link(submission), {
            'new_product_name': 'Sneaky Table',
            'bom_resource': [str(self.a['resource'].pk)],
            'bom_quantity': ['2'],
            'based_on': str(self.a['product'].pk),
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(SubmissionLine.objects.filter(submission=submission).exists())
        submission.refresh_from_db()
        self.assertNotEqual(submission.status, submission.STATUS_PENDING)
        self.assertIsNone(submission.based_on)

    def test_link_of_inactive_company_is_404(self):
        submission = self._open_link(self.company_b)
        type(self.company_b).objects.filter(pk=self.company_b.pk).update(active=False)
        self.assertEqual(self.client.get(self._link(submission)).status_code, 404)


class TenantApiAndAdminTests(_TwoCompanies):

    def _api(self, code, key):
        return self.client.get(f'/api/products/{code}/cost/', HTTP_X_API_KEY=key)

    def test_api_key_only_reads_own_company(self):
        a_code, b_code = self.a['product'].product_code, self.b['product'].product_code
        self.assertEqual(self._api(a_code, 'key-alpha').status_code, 200)
        self.assertEqual(self._api(b_code, 'key-alpha').status_code, 404)
        self.assertEqual(self._api(a_code, 'key-beta').status_code, 404)
        self.assertEqual(self._api(a_code, 'wrong').status_code, 401)
        self.assertEqual(self._api(a_code, '').status_code, 401)

    def test_django_admin_is_superuser_only(self):
        self.login_b()   # is_staff company admin
        response = self.client.get(reverse('admin:index'))
        self.assertNotEqual(response.status_code, 200)
        self.assertNotContains(self.client.get(reverse('core:dashboard')), reverse('admin:index'))

        root = User.objects.create_superuser('root', password='x')
        self.client.force_login(root, backend=_MODEL_BACKEND)
        self.assertEqual(self.client.get(reverse('admin:index')).status_code, 200)

    def test_user_without_company_is_refused(self):
        lost = User.objects.create_user('lost', password='x')   # no company
        self.client.force_login(lost, backend=_MODEL_BACKEND)
        self.assertEqual(self.client.get(reverse('core:dashboard')).status_code, 403)
        self.assertEqual(self.client.get(reverse('products:list')).status_code, 403)

    def test_import_into_one_company_leaves_the_other_alone(self):
        import pandas as pd
        from apps.imports.services import import_resources, validate_resources
        from apps.resources.models import Resource

        fd, path = tempfile.mkstemp(suffix='.xlsx')
        os.close(fd)
        try:
            with pd.ExcelWriter(path, engine='openpyxl') as writer:
                pd.DataFrame({'Resource': [f'{SECRET} Teak'], 'Category': [f'{SECRET} Category'],
                              'Units': ['cft'], 'Rate': [1]}).to_excel(writer, sheet_name='Resource', index=False)
            self.assertEqual(validate_resources(path, self.company_b), [])
            import_resources(path, self.company_b)
        finally:
            os.remove(path)

        self.a['resource'].refresh_from_db()
        self.assertEqual(self.a['resource'].rate, Decimal('4321.99'))     # A untouched
        self.assertTrue(Resource.objects.for_company(self.company_b)
                        .filter(resource_name=f'{SECRET} Teak', rate=1).exists())


class CompanySignupTests(TestCase):

    def _post(self, **overrides):
        data = {'company_name': 'Gamma Interiors', 'username': 'gamma_admin',
                'email': '', 'password': 'Str0ng-Passw0rd!', 'password2': 'Str0ng-Passw0rd!'}
        data.update(overrides)
        return self.client.post(reverse('accounts:signup'), data)

    def setUp(self):
        from django.core.cache import cache
        cache.clear()

    def test_login_page_links_to_signup(self):
        self.assertContains(self.client.get(reverse('account_login')), reverse('accounts:signup'))

    def test_signup_creates_empty_company_and_logs_in_as_admin(self):
        from apps.core.models import Company, SystemConfig
        from apps.products.models import Product
        from apps.resources.models import Resource, ResourceCategory
        from apps.suppliers.models import Supplier

        # Another company with data already exists.
        anna = make_company('Anna Furniture')
        Product.objects.create(company=anna, product_name='Anna Wardrobe', product_code='ANNA-WRD')
        Resource.objects.create(company=anna, resource_name='Anna Teak', category='Wood', unit='cft', rate=1)

        response = self._post()
        self.assertRedirects(response, reverse('core:dashboard'))

        company = Company.objects.get(name='Gamma Interiors')
        user = User.objects.get(username='gamma_admin')
        self.assertEqual(user.profile.company, company)
        self.assertEqual(user.profile.role, 'admin')
        self.assertTrue(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertEqual(SystemConfig.get_config(company).company_name, 'Gamma Interiors')
        for model in (Product, Resource, ResourceCategory, Supplier):
            self.assertEqual(model.objects.for_company(company).count(), 0)

        dashboard = self.client.get(reverse('core:dashboard'))
        self.assertContains(dashboard, 'Gamma Interiors')
        self.assertNotContains(dashboard, 'Anna Wardrobe')
        self.assertNotContains(self.client.get(reverse('resources:list')), 'Anna Teak')

    def test_new_company_can_add_its_first_category_and_resource(self):
        from apps.resources.models import Resource, ResourceCategory
        self._post()
        response = self.client.post(reverse('resources:create'), {
            'resource_name': 'Teak', 'category': '__new__', 'new_category': 'Wood and Plywood',
            'material_type': 'solid_wood', 'unit': 'cft', 'rate': '4000', 'active': 'on',
        })
        self.assertRedirects(response, reverse('resources:list'))
        company = User.objects.get(username='gamma_admin').profile.company
        self.assertTrue(Resource.objects.for_company(company).filter(
            resource_name='Teak', category='Wood and Plywood').exists())
        self.assertTrue(ResourceCategory.objects.for_company(company).filter(name='Wood and Plywood').exists())

    def test_duplicate_company_name_or_username_is_rejected(self):
        make_company('Gamma Interiors')
        make_user('taken_user', password='x')
        response = self._post(company_name='gamma interiors', username='taken_user')
        self.assertEqual(response.status_code, 200)
        self.assertIn('company_name', response.context['form'].errors)
        self.assertIn('username', response.context['form'].errors)

    def test_weak_or_mismatched_password_is_rejected(self):
        self.assertIn('password', self._post(password='123', password2='123').context['form'].errors)
        self.assertIn('password2', self._post(password2='different-Pass-9').context['form'].errors)

    def test_signup_is_throttled_per_ip(self):
        from apps.accounts.views import SIGNUP_LIMIT_PER_HOUR
        from apps.core.models import Company
        for i in range(SIGNUP_LIMIT_PER_HOUR):
            self._post(company_name=f'Co {i}', username=f'user{i}')
            self.client.logout()
        self._post(company_name='One Too Many', username='late_user')
        self.assertFalse(Company.objects.filter(name='One Too Many').exists())

    def test_logged_in_user_is_sent_to_dashboard(self):
        self.client.force_login(make_user('someone', password='x'), backend=_MODEL_BACKEND)
        self.assertRedirects(self.client.get(reverse('accounts:signup')), reverse('core:dashboard'))
