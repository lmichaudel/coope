from django.db import migrations
from django.db.models import ProtectedError


def remove_cheque(apps, schema_editor):
    """
    The "Chèque" payment method is no longer used: delete it, or deactivate it if past operations
    (reloads, consumptions, cotisations…) reference it.
    """
    PaymentMethod = apps.get_model('preferences', 'PaymentMethod')
    for method in PaymentMethod.objects.filter(name__in=["Chèque", "Chèques", "Cheque"]):
        try:
            method.delete()
        except ProtectedError:
            method.is_active = False
            method.is_usable_in_reload = False
            method.is_usable_in_cotisation = False
            method.save()


class Migration(migrations.Migration):

    dependencies = [
        ('preferences', '0024_remove_price_profiles_and_improvements'),
        ('gestion', '0018_remove_kegs_and_stocks'),
        ('users', '0015_remove_historicalprofile_direct_debit_and_more'),
    ]

    operations = [
        migrations.RunPython(remove_cheque, migrations.RunPython.noop),
    ]
