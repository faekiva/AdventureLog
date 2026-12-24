# LocalPlace: a covering index for searching names and addresses around a point.
#
# Not built concurrently on purpose: only the out-of-band dataset load writes this table, and an
# interrupted concurrent build would leave an invalid index that fails every later migrate.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('adventures', '0094_location_is_daily_place'),
    ]

    operations = [
        migrations.AddIndex(
            model_name='localplace',
            index=models.Index(
                fields=['latitude', 'longitude'],
                include=['name_normalized', 'address', 'place_id'],
                name='localplace_search_idx',
            ),
        ),
    ]
