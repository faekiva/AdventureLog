# Location.is_daily_place: presence at the place on one local day becomes one automatic visit.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('adventures', '0093_localplace_region'),
    ]

    operations = [
        migrations.AddField(
            model_name='location',
            name='is_daily_place',
            field=models.BooleanField(
                default=False,
                help_text='Presence here on one local day becomes a single visit, created automatically.',
            ),
        ),
    ]
