# Local places dataset table (merged Chicago places; LOCAL_PLACES_ENABLED).

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('adventures', '0091_activity_heart_rate_and_track_validator'),
    ]

    operations = [
        migrations.CreateModel(
            name='LocalPlace',
            fields=[
                ('place_id', models.TextField(primary_key=True, serialize=False)),
                ('name', models.TextField()),
                ('name_normalized', models.TextField(db_index=True)),
                ('latitude', models.FloatField()),
                ('longitude', models.FloatField()),
                ('address', models.TextField(blank=True, default='')),
                ('website', models.TextField(blank=True, default='')),
                ('phone', models.TextField(blank=True, default='')),
                ('opening_hours', models.TextField(blank=True, default='')),
                ('cuisine', models.TextField(blank=True, default='')),
                ('wheelchair', models.TextField(blank=True, default='')),
                ('category', models.TextField(blank=True, default='')),
                ('category_group', models.TextField(blank=True, default='')),
                ('layer', models.TextField(default='business')),
                ('rec_categories', models.JSONField(default=list)),
                ('unverified', models.BooleanField(default=False)),
                ('source', models.TextField(blank=True, default='')),
                ('last_checked', models.TextField(blank=True, default='')),
            ],
            options={
                'db_table': 'adventures_localplace',
                'indexes': [models.Index(fields=['latitude', 'longitude'], name='adventures__latitud_4a05b2_idx')],
            },
        ),
    ]
