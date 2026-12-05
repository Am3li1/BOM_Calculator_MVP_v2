from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .models import Product
from apps.core.testing import make_company, make_user, tc  # noqa: F401


User = get_user_model()


class ProductListPaginationTests(TestCase):
    def setUp(self):
        self.user = make_user(username='tester', password='pass')
        Product.objects.bulk_create([
            Product(company=tc(), product_name=f'Product {i}', product_code=f'PROD{i}')
            for i in range(1, 28)
        ])

    def test_pagination_controls_appear_when_more_than_page_size(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse('products:list'))

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['page_obj'].has_other_pages())
        self.assertContains(response, 'Page 1 of')
        self.assertContains(response, 'page=2')

    def test_filters_are_preserved_when_navigating_pages(self):
        self.client.force_login(self.user)
        response = self.client.get(
            reverse('products:list') + '?search=Product&status=active&page=2'
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['page_obj'].number, 2)
        self.assertContains(response, 'search=Product&amp;status=active&amp;page=1')
        self.assertContains(response, 'search=Product&amp;status=active')


class ProductCloneTests(TestCase):
    def test_clone_keeps_part_grouping_and_units(self):
        from decimal import Decimal
        from apps.bom.models import Part, WoodPart
        from apps.resources.models import Resource

        admin = make_user('boss', password='x', is_staff=True)
        self.client.force_login(admin)
        product = Product.objects.create(company=tc(), product_name='Cot', product_code='COT')
        ply = Resource.objects.create(company=tc(), 
            resource_name='Plywood 10mm', category='Wood and Plywood',
            material_type='sheet', unit='sqft', rate=Decimal('90'),
        )
        bottom = Part.objects.create(company=tc(), name='Bottom')
        WoodPart.objects.create(
            product=product, resource=ply, part=bottom, part_name='Bottom',
            width=7, width_unit='ft', length=3, length_unit='ft', pieces=1,
        )

        self.client.post(reverse('products:clone', args=[product.pk]),
                         {'new_product_name': 'Cot Copy'})

        copy = WoodPart.objects.get(product__product_name='Cot Copy')
        self.assertEqual(copy.part, bottom)
        self.assertEqual((copy.width_unit, copy.length_unit), ('ft', 'ft'))
        self.assertAlmostEqual(float(copy.calculated_quantity), 21.0)


class ProductCloneExactTests(TestCase):
    """Clone must be an exact copy — only name, code and ids differ."""

    @staticmethod
    def _fields(obj, skip):
        skip = set(skip) | {'id', 'created_at', 'updated_at'}
        return {f.attname: getattr(obj, f.attname)
                for f in obj._meta.concrete_fields if f.name not in skip}

    def test_everything_is_copied_exactly(self):
        from decimal import Decimal
        from apps.bom.models import BOMItem, Part, WoodPart
        from apps.resources.models import Resource

        admin = make_user('boss2', password='x', is_staff=True)
        self.client.force_login(admin)
        product = Product.objects.create(company=tc(), 
            product_name='Wardrobe', product_code='WARDROBE',
            hsn_code='9403', gst_rate=Decimal('12.00'),
        )
        teak = Resource.objects.create(company=tc(), 
            resource_name='Teak', category='Wood and Plywood',
            material_type='solid_wood', unit='cft', rate=Decimal('4000'),
        )
        hinge = Resource.objects.create(company=tc(), 
            resource_name='Hinge', category='Hardware', unit='nos', rate=Decimal('40'),
        )
        BOMItem.objects.create(product=product, resource=hinge, quantity=Decimal('8.5'))
        WoodPart.objects.create(
            product=product, resource=teak, part=Part.objects.create(company=tc(), name='Leg'),
            part_name='Leg', width=2, width_unit='in', breadth=3, breadth_unit='in',
            height=1, height_unit='cm', length=30, length_unit='in', pieces=4,
            formula_type='area', formula_expression='width_in * length_ft * pieces',
        )

        self.client.post(reverse('products:clone', args=[product.pk]),
                         {'new_product_name': 'Wardrobe Copy'})
        clone = Product.objects.get(product_name='Wardrobe Copy')

        self.assertEqual(self._fields(clone, {'product_name', 'product_code'}),
                         self._fields(product, {'product_name', 'product_code'}))
        for model in (BOMItem, WoodPart):
            original = [self._fields(r, {'product'}) for r in model.objects.filter(product=product).order_by('pk')]
            copied = [self._fields(r, {'product'}) for r in model.objects.filter(product=clone).order_by('pk')]
            self.assertEqual(copied, original)
