# Multi-tenancy: everything that existed before becomes the first
# company, "Anna Furniture". The old singleton SystemConfig (pk=1) is
# linked to it unchanged (its company_name is what quotations/PDFs
# print). The old shared API key is carried over so the existing API
# caller keeps working.

from django.conf import settings
from django.db import migrations

DEFAULT_NAME = 'Anna Furniture'


def seed(apps, schema_editor):
    Company = apps.get_model('core', 'Company')
    SystemConfig = apps.get_model('core', 'SystemConfig')

    config = SystemConfig.objects.order_by('pk').first()
    company = Company.objects.order_by('pk').first()
    if company is None:
        company = Company.objects.create(
            name=DEFAULT_NAME, api_key=getattr(settings, 'EXTERNAL_API_KEY', '') or '',
        )
    if config and config.company_id is None:
        config.company = company
        config.save(update_fields=['company'])


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0005_company'),
    ]

    operations = [
        migrations.RunPython(seed, migrations.RunPython.noop),
    ]
