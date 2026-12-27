# LocalPlace: a trigram index on the address, for places searched by address with no map position.
#
# On UPPER(address), because that is what `address__icontains` compares. About 150 MB on the full
# dataset. Not built concurrently, for the reason given in 0096.

from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('adventures', '0096_localplace_spatial_indexes'),
    ]

    operations = [
        migrations.RunSQL(
            'CREATE INDEX localplace_address_trgm_idx ON adventures_localplace '
            'USING gin (UPPER(address) gin_trgm_ops)',
            'DROP INDEX localplace_address_trgm_idx',
        ),
        # An index on an expression has no statistics until the table is analyzed.
        migrations.RunSQL('ANALYZE adventures_localplace', migrations.RunSQL.noop),
    ]
