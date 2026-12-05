import os
import tempfile
from django.test import SimpleTestCase, TestCase
from decimal import Decimal
from apps.resources.models import Resource, ResourceCategory
from apps.products.models import Product
from apps.suppliers.models import Supplier, ResourceSupplier
from apps.bom.models import BOMItem
import pandas as pd
from .services import _sheet_exists
from apps.core.testing import make_company, make_user, tc  # noqa: F401

class ImportServicesTests(SimpleTestCase):
    def test_sheet_exists_closes_temp_file(self):
        fd, path = tempfile.mkstemp(suffix='.xlsx')
        os.close(fd)
        df = pd.DataFrame({'A': [1, 2, 3]})
        with pd.ExcelWriter(path, engine='openpyxl') as writer:
            df.to_excel(writer, sheet_name='Sheet1', index=False)

        self.assertTrue(_sheet_exists(path, 'Sheet1'))

        os.remove(path)
        self.assertFalse(os.path.exists(path))

class EffectiveRateTest(TestCase):

    def setUp(self):
        ResourceCategory.objects.create(company=tc(), name='Wood')
        self.resource = Resource.objects.create(company=tc(), 
            resource_name='Teak', category='Wood',
            unit='SFT', rate=Decimal('500.00'),
        )
        self.supplier = Supplier.objects.create(company=tc(), supplier_name='ABC Wood')

    def test_master_rate_when_no_suppliers(self):
        self.assertEqual(self.resource.effective_rate, Decimal('500.00'))

    def test_preferred_supplier_rate_wins(self):
        ResourceSupplier.objects.create(
            resource=self.resource, supplier=self.supplier,
            supplier_rate=Decimal('420.00'), preferred=True, active=True,
        )
        self.assertEqual(self.resource.effective_rate, Decimal('420.00'))

    def test_manual_override_beats_supplier(self):
        ResourceSupplier.objects.create(
            resource=self.resource, supplier=self.supplier,
            supplier_rate=Decimal('420.00'), preferred=True, active=True,
        )
        self.resource.manual_override_rate = Decimal('380.00')
        self.resource.save()
        self.assertEqual(self.resource.effective_rate, Decimal('380.00'))


class BOMItemCostTest(TestCase):

    def setUp(self):
        ResourceCategory.objects.create(company=tc(), name='Wood')
        self.resource = Resource.objects.create(company=tc(), 
            resource_name='Teak', category='Wood',
            unit='SFT', rate=Decimal('500.00'),
        )
        self.product = Product.objects.create(company=tc(), 
            product_name='Test Table', product_code='TEST-TABLE',
        )
        self.bom_item = BOMItem.objects.create(
            product=self.product, resource=self.resource,
            quantity=Decimal('10.00'),
        )
        self.supplier = Supplier.objects.create(company=tc(), supplier_name='ABC Wood')

    def test_cost_uses_master_rate_when_no_supplier(self):
        # 10 × 500 = 5000
        self.assertEqual(self.bom_item.cost, Decimal('5000.00'))

    def test_cost_uses_preferred_supplier_rate(self):
        ResourceSupplier.objects.create(
            resource=self.resource, supplier=self.supplier,
            supplier_rate=Decimal('420.00'), preferred=True, active=True,
        )
        # After fix: 10 × 420 = 4200
        # This FAILS before the fix — proving the bug exists
        self.assertEqual(self.bom_item.cost, Decimal('4200.00'))

class ValidateWoodUnitTests(TestCase):
    """
    Regression tests for the WU/BU/LU unit validation added to
    validate_wood. Covers the two real bugs found against the actual
    production spreadsheet: garbage/blank units must be rejected, but
    LU='no' on a sheet-material row must NOT be (Length is genuinely
    unused there, per the Width x Breadth SFT formula).
    """

    def setUp(self):
        from .services import validate_wood
        self.validate_wood = validate_wood

        self.product = Product.objects.create(company=tc(), 
            product_name='Test Table', product_code='TEST-TABLE',
        )
        self.teak = Resource.objects.create(company=tc(), 
            resource_name='Teak Wood', category='Carpentry Materials',
            material_type='solid_wood', unit='cft', rate=Decimal('1000'),
        )
        self.ply = Resource.objects.create(company=tc(), 
            resource_name='Plywood 6mm', category='Carpentry Materials',
            material_type='sheet', unit='sqft', rate=Decimal('80'),
        )

    def _write_wood_sheet(self, rows):
        """rows: list of dicts with Product/Resource/Width/Breath/Length/WU/BU/LU/Parts"""
        df = pd.DataFrame(rows)
        fd, path = tempfile.mkstemp(suffix='.xlsx')
        os.close(fd)
        with pd.ExcelWriter(path, engine='openpyxl') as writer:
            df.to_excel(writer, sheet_name='Wood, Ply MDF', index=False)
            # validate_wood cross-references these via helper functions
            # that read from the same file
            pd.DataFrame({0: ['Test Table']}).to_excel(
                writer, sheet_name='Products', index=False, header=False
            )
            pd.DataFrame({
                'Resource': ['Teak Wood', 'Plywood 6mm'],
                'Category': ['Carpentry Materials', 'Carpentry Materials'],
                'Units': ['cft', 'sqft'],
                'Rate': [1000, 80],
            }).to_excel(writer, sheet_name='Resource', index=False)
        return path

    def test_valid_solid_wood_row_passes(self):
        path = self._write_wood_sheet([{
            'Product': 'Test Table', 'Resource': 'Teak Wood', 'Parts': 'Leg 1',
            'Width': 2, 'Breath': 2, 'Length': 8,
            'WU': 'in', 'BU': 'in', 'LU': 'ft',
        }])
        errors = self.validate_wood(path, tc())
        os.remove(path)
        self.assertEqual(errors, [])

    def test_garbage_unit_is_rejected(self):
        path = self._write_wood_sheet([{
            'Product': 'Test Table', 'Resource': 'Teak Wood', 'Parts': 'Leg 1',
            'Width': 2, 'Breath': 2, 'Length': 8,
            'WU': '0.5', 'BU': 'in', 'LU': 'ft',   # garbage WU
        }])
        errors = self.validate_wood(path, tc())
        os.remove(path)
        self.assertTrue(any('Width Unit' in e['message'] for e in errors))

    def test_sheet_row_with_lu_no_is_not_rejected(self):
        # This is the real production pattern: sheet-material rows use
        # LU='no' as a placeholder since Length isn't used in the SFT
        # formula. This must NOT be flagged as an error.
        path = self._write_wood_sheet([{
            'Product': 'Test Table', 'Resource': 'Plywood 6mm', 'Parts': 'Top Panel',
            'Width': 4, 'Breath': 8, 'Length': 1,
            'WU': 'ft', 'BU': 'ft', 'LU': 'no',
        }])
        errors = self.validate_wood(path, tc())
        os.remove(path)
        self.assertEqual(errors, [])

    def test_sheet_row_with_bad_breadth_unit_is_still_rejected(self):
        # Sanity check: relaxing the Length check for sheet goods must
        # NOT relax the Breadth check — Breadth is load-bearing for SFT.
        path = self._write_wood_sheet([{
            'Product': 'Test Table', 'Resource': 'Plywood 6mm', 'Parts': 'Top Panel',
            'Width': 4, 'Breath': 8, 'Length': 1,
            'WU': 'ft', 'BU': 'garbage', 'LU': 'no',
        }])
        errors = self.validate_wood(path, tc())
        os.remove(path)
        self.assertTrue(any('Breath Unit' in e['message'] for e in errors))


    def test_sheet_row_width_and_length_without_breath(self):
        # New format: plywood is Width x Length, Breath left blank.
        path = self._write_wood_sheet([{
            'Product': 'Test Table', 'Resource': 'Plywood 6mm', 'Parts': 'Top Panel',
            'Width': 4, 'Breath': None, 'Length': 8,
            'WU': 'ft', 'BU': None, 'LU': 'ft',
        }])
        errors = self.validate_wood(path, tc())
        os.remove(path)
        self.assertEqual(errors, [])

    def test_sheet_row_missing_length_is_rejected(self):
        path = self._write_wood_sheet([{
            'Product': 'Test Table', 'Resource': 'Plywood 6mm', 'Parts': 'Top Panel',
            'Width': 4, 'Breath': None, 'Length': None,
            'WU': 'ft', 'BU': None, 'LU': None,
        }])
        errors = self.validate_wood(path, tc())
        os.remove(path)
        self.assertTrue(errors)

class ResourceTamilColumnsImportTests(TestCase):
    """
    The Resource sheet accepts OPTIONAL 'Tamil Name' / 'Aliases' columns.
    Workbooks without them must import exactly as before, and a blank
    cell must never wipe an existing Tamil value.
    """

    def setUp(self):
        self.paths = []

    def tearDown(self):
        for path in self.paths:
            os.remove(path)

    def _write_resource_sheet(self, data):
        fd, path = tempfile.mkstemp(suffix='.xlsx')
        os.close(fd)
        with pd.ExcelWriter(path, engine='openpyxl') as writer:
            pd.DataFrame(data).to_excel(writer, sheet_name='Resource', index=False)
        self.paths.append(path)
        return path

    def _import(self, data):
        from .services import validate_resources, import_resources
        path = self._write_resource_sheet(data)
        self.assertEqual(validate_resources(path, tc()), [])
        return import_resources(path, tc())

    def test_workbook_without_new_columns_imports_unchanged(self):
        existing = Resource.objects.create(company=tc(), 
            resource_name='Teak Wood', category='Carpentry Materials',
            unit='cft', rate=Decimal('900'),
            name_ta='தேக்கு மரம்', aliases='Teak\nதேக்கு',
        )
        result = self._import({
            'Resource': ['Teak Wood', 'Fevicol'],
            'Category': ['Carpentry Materials', 'Hardware'],
            'Units':    ['cft', 'kg'],
            'Rate':     [1000, 250],
        })

        self.assertEqual(result['imported'], 1)
        self.assertEqual(result['updated'], 1)
        existing.refresh_from_db()
        self.assertEqual(existing.rate, Decimal('1000'))
        self.assertEqual(existing.name_ta, 'தேக்கு மரம்')
        self.assertEqual(existing.aliases, 'Teak\nதேக்கு')
        new = Resource.objects.get(resource_name='Fevicol')
        self.assertEqual((new.name_ta, new.aliases), ('', ''))

    def test_tamil_columns_are_imported(self):
        self._import({
            'Resource':   ['Teak Wood'],
            'Category':   ['Carpentry Materials'],
            'Units':      ['cft'],
            'Rate':       [1000],
            'Tamil Name': ['தேக்கு மரம்'],
            'Aliases':    ['Teak\nதேக்கு'],
        })
        teak = Resource.objects.get(resource_name='Teak Wood')
        self.assertEqual(teak.name_ta, 'தேக்கு மரம்')
        self.assertEqual(teak.aliases, 'Teak\nதேக்கு')

    def test_tamil_columns_update_existing_resource(self):
        Resource.objects.create(company=tc(), 
            resource_name='Teak Wood', category='Carpentry Materials',
            unit='cft', rate=Decimal('900'), name_ta='பழைய',
        )
        self._import({
            'Resource':   ['Teak Wood'],
            'Category':   ['Carpentry Materials'],
            'Units':      ['cft'],
            'Rate':       [1000],
            'Tamil Name': ['தேக்கு'],
        })
        self.assertEqual(Resource.objects.get(resource_name='Teak Wood').name_ta, 'தேக்கு')

    def test_blank_tamil_cell_keeps_existing_value(self):
        Resource.objects.create(company=tc(), 
            resource_name='Teak Wood', category='Carpentry Materials',
            unit='cft', rate=Decimal('900'), name_ta='தேக்கு', aliases='Teak',
        )
        self._import({
            'Resource':   ['Teak Wood', 'Fevicol'],
            'Category':   ['Carpentry Materials', 'Hardware'],
            'Units':      ['cft', 'kg'],
            'Rate':       [1000, 250],
            'Tamil Name': [None, 'ஃபெவிகால்'],
            'Aliases':    [None, None],
        })
        teak = Resource.objects.get(resource_name='Teak Wood')
        self.assertEqual(teak.name_ta, 'தேக்கு')
        self.assertEqual(teak.aliases, 'Teak')
        self.assertEqual(Resource.objects.get(resource_name='Fevicol').name_ta, 'ஃபெவிகால்')
