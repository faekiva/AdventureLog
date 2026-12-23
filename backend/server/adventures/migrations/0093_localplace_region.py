# LocalPlace.region: which dataset region a row belongs to (multi-region places).

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('adventures', '0092_local_place'),
    ]

    operations = [
        migrations.AddField(
            model_name='localplace',
            name='region',
            field=models.TextField(blank=True, db_index=True, default=''),
        ),
    ]
