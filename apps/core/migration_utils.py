# apps/core/migration_utils.py
#
# Shared by the multi-tenancy backfill migrations: every pre-existing row
# belongs to the first company (seeded by core.0006).


def backfill_company(app_label, *model_names, field='company'):
    def run(apps, schema_editor):
        Company = apps.get_model('core', 'Company')
        company = Company.objects.order_by('pk').first()
        for name in model_names:
            model = apps.get_model(app_label, name)
            if company is None:
                if model.objects.exists():
                    # Data but no company can't happen after core.0006.
                    raise RuntimeError('No Company to backfill %s.%s' % (app_label, name))
                continue
            model.objects.filter(**{field + '__isnull': True}).update(**{field: company})
    return run
