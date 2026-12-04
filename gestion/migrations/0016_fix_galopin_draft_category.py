from django.db import migrations

DRAFT_GALOPIN = 3


def fix_galopins(apps, schema_editor):
    """
    Galopins created by gestion.views.addKeg were saved with the "Demi" draft category.
    Every product referenced as a keg galopin is a galopin.
    """
    Keg = apps.get_model('gestion', 'Keg')
    Product = apps.get_model('gestion', 'Product')
    ids = Keg.objects.exclude(galopin=None).values_list('galopin_id', flat=True)
    Product.objects.filter(pk__in=list(ids)).update(draft_category=DRAFT_GALOPIN)


class Migration(migrations.Migration):

    dependencies = [
        ('gestion', '0015_alter_historicalconsumption_options_and_more'),
    ]

    operations = [
        migrations.RunPython(fix_galopins, migrations.RunPython.noop),
    ]
