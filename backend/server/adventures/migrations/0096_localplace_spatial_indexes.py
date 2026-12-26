# LocalPlace: one spatial index and one name index instead of six b-trees.
#
# A b-tree on (latitude, longitude) reads a whole band of the globe for a small box, and one on
# the name cannot answer "contains". The `_like` indexes are the ones Django adds to every indexed
# text column; nothing here uses a prefix match.
#
# Not built concurrently on purpose: only the out-of-band dataset load writes this table, and an
# interrupted concurrent build would leave an invalid index that fails every later migrate.

import django.contrib.postgres.indexes
from django.contrib.postgres.operations import TrigramExtension
from django.db import migrations, models

import adventures.models.local_place


class Migration(migrations.Migration):

    dependencies = [
        ('adventures', '0095_localplace_search_idx'),
    ]

    operations = [
        TrigramExtension(),
        migrations.RemoveIndex(model_name='localplace', name='localplace_search_idx'),
        migrations.RemoveIndex(model_name='localplace', name='adventures__latitud_4a05b2_idx'),
        migrations.AlterField(
            model_name='localplace', name='name_normalized', field=models.TextField(),
        ),
        migrations.AlterField(
            model_name='localplace', name='region', field=models.TextField(blank=True, default=''),
        ),
        migrations.RunSQL(
            'DROP INDEX IF EXISTS adventures_localplace_place_id_fc669b03_like',
            'CREATE INDEX IF NOT EXISTS adventures_localplace_place_id_fc669b03_like '
            'ON adventures_localplace (place_id text_pattern_ops)',
        ),
        migrations.AddIndex(
            model_name='localplace',
            index=django.contrib.postgres.indexes.GistIndex(
                adventures.models.local_place.LocalPlacePoint(), name='localplace_point_idx',
            ),
        ),
        migrations.AddIndex(
            model_name='localplace',
            index=django.contrib.postgres.indexes.GinIndex(
                fields=['name_normalized'], name='localplace_name_trgm_idx', opclasses=['gin_trgm_ops'],
            ),
        ),
        migrations.AddIndex(
            model_name='localplace',
            index=models.Index(fields=['region'], name='localplace_region_idx'),
        ),
    ]
