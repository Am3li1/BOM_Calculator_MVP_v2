# 1. Sheet materials (plywood / MDF) are always measured in feet. Existing
#    sheet sizes saved as "in" were feet typed under the old "in" default
#    (a cot bottom of "7 in x 3 in"), so values up to 12 are relabelled as
#    feet. Larger "in" values (no sheet is over 12 ft) and cm / mm / m are
#    genuinely converted to feet.
# 2. Product clone used to drop the Part link, leaving every cloned
#    dimension row "Ungrouped". Re-links rows by their part name.

from decimal import Decimal

from django.db import migrations

_TO_FEET = {
    'mm': Decimal('1') / Decimal('304.8'),
    'cm': Decimal('1') / Decimal('30.48'),
    'm':  Decimal('1') / Decimal('0.3048'),
    'ft': Decimal('1'),
}
_FOUR = Decimal('0.0001')


def _feet(value, unit):
    if unit == 'in':
        return value if value <= 12 else (value / 12).quantize(_FOUR)
    if unit in _TO_FEET:
        return (value * _TO_FEET[unit]).quantize(_FOUR)
    return value   # nos / sqft / … — already meant as feet


def forwards(apps, schema_editor):
    WoodPart = apps.get_model('bom', 'WoodPart')
    Part = apps.get_model('bom', 'Part')

    for wp in WoodPart.objects.filter(resource__material_type='sheet'):
        wp.width = _feet(wp.width, wp.width_unit)
        wp.length = _feet(wp.length, wp.length_unit)
        wp.width_unit = wp.breadth_unit = wp.height_unit = wp.length_unit = 'ft'
        wp.save(update_fields=['width', 'length', 'width_unit', 'breadth_unit',
                               'height_unit', 'length_unit'])

    for wp in WoodPart.objects.filter(part__isnull=True).select_related('resource'):
        name = ' '.join((wp.part_name or '').split()) or wp.resource.resource_name
        wp.part, _ = Part.objects.get_or_create(name=name[:200])
        wp.part_name = wp.part.name
        wp.save(update_fields=['part', 'part_name'])


class Migration(migrations.Migration):

    dependencies = [
        ('bom', '0010_sheet_width_length'),
    ]

    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
