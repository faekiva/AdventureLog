"""A place from the server's own local places dataset (merged Foursquare/Overture/OSM).

Rows are loaded out of band into this table and read by ``adventures.services.places.local_source``
for Nearby recommendations and Places search when ``LOCAL_PLACES_ENABLED`` is set.
"""

from django.db import models


class LocalPlace(models.Model):
    place_id = models.TextField(primary_key=True)
    name = models.TextField()
    name_normalized = models.TextField(db_index=True)
    latitude = models.FloatField()
    longitude = models.FloatField()
    address = models.TextField(blank=True, default='')
    website = models.TextField(blank=True, default='')
    phone = models.TextField(blank=True, default='')
    opening_hours = models.TextField(blank=True, default='')
    cuisine = models.TextField(blank=True, default='')
    wheelchair = models.TextField(blank=True, default='')
    category = models.TextField(blank=True, default='')
    category_group = models.TextField(blank=True, default='')
    layer = models.TextField(default='business')
    rec_categories = models.JSONField(default=list)
    unverified = models.BooleanField(default=False)
    source = models.TextField(blank=True, default='')
    last_checked = models.TextField(blank=True, default='')
    region = models.TextField(blank=True, default='', db_index=True)

    class Meta:
        db_table = 'adventures_localplace'
        indexes = [
            models.Index(fields=['latitude', 'longitude'], name='adventures__latitud_4a05b2_idx'),
            # Searching names and addresses around a point without reading the table.
            models.Index(
                fields=['latitude', 'longitude'],
                include=['name_normalized', 'address', 'place_id'],
                name='localplace_search_idx',
            ),
        ]

    def __str__(self):
        return self.name
