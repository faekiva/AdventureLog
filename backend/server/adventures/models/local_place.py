"""A place from the server's own local places dataset (merged Foursquare/Overture/OSM).

Rows are loaded out of band into this table and read by ``adventures.services.places.local_source``
for Nearby recommendations and Places search when ``LOCAL_PLACES_ENABLED`` is set.
"""

from django.contrib.gis.db.models import PointField
from django.contrib.postgres.indexes import GinIndex, GistIndex
from django.db import models


class LocalPlacePoint(models.Func):
    """A row's position as the geometry ``localplace_point_idx`` is built on.

    Queries have to use this same expression, or Postgres does not consider the index.
    """

    template = 'ST_SetSRID(ST_MakePoint(%(expressions)s), 4326)'
    arity = 2
    output_field = PointField(srid=4326)

    def __init__(self, longitude='longitude', latitude='latitude', **extra):
        super().__init__(longitude, latitude, **extra)


class LocalPlace(models.Model):
    place_id = models.TextField(primary_key=True)
    name = models.TextField()
    name_normalized = models.TextField()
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
    region = models.TextField(blank=True, default='')

    class Meta:
        db_table = 'adventures_localplace'
        # Each index here is 100-300 MB on the full dataset, so there is one per kind of question:
        # where (map searches, Nearby, Dawarich stops), what name, and which region the loader swaps.
        # A fourth, localplace_address_trgm_idx on UPPER(address), is made with SQL in 0097: Django writes
        # an operator class on an expression only with django.contrib.postgres installed.
        indexes = [
            GistIndex(LocalPlacePoint(), name='localplace_point_idx'),
            GinIndex(fields=['name_normalized'], opclasses=['gin_trgm_ops'], name='localplace_name_trgm_idx'),
            models.Index(fields=['region'], name='localplace_region_idx'),
        ]

    def __str__(self):
        return self.name
