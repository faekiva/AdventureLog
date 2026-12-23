# DawarichStop.daily_date: the local day of an automatic visit at a daily place.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('integrations', '0010_dawarich'),
    ]

    operations = [
        migrations.AddField(
            model_name='dawarichstop',
            name='daily_date',
            field=models.DateField(
                blank=True,
                help_text='The local day this stop was created for as a daily place visit.',
                null=True,
            ),
        ),
        migrations.AddConstraint(
            model_name='dawarichstop',
            constraint=models.UniqueConstraint(
                condition=models.Q(('daily_date__isnull', False), ('location_id__isnull', False)),
                fields=('user', 'location_id', 'daily_date'),
                name='unique_daily_place_visit_per_day',
            ),
        ),
    ]
