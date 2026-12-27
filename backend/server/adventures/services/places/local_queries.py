"""Reading ``LocalPlace`` by position (``localplace_point_idx``), name (``localplace_name_trgm_idx``)
and address (``localplace_address_trgm_idx``).

The table holds millions of rows: a query that uses none of these indexes reads all of it.
"""

import math
from functools import cache
from typing import Iterable, Tuple

from django.contrib.gis.geos import Polygon
from django.db import connection, models
from django.db.models import QuerySet
from django.db.models.functions import StrIndex, Upper

from adventures.models import LocalPlace
from adventures.models.local_place import LocalPlacePoint

METRES_PER_DEGREE = 111_320.0

Bounds = Tuple[float, float, float, float]


class MetresFrom(models.Func):
    """Great-circle distance from a row to a point."""

    function = 'ST_DistanceSphere'
    output_field = models.FloatField()

    def __init__(self, latitude: float, longitude: float):
        centre = LocalPlacePoint(models.Value(float(longitude)), models.Value(float(latitude)))
        super().__init__(LocalPlacePoint(), centre)


def bounds_around(latitude: float, longitude: float, radius_m: float) -> Bounds:
    """The ``(west, south, east, north)`` box that holds the circle."""
    dlat = radius_m / METRES_PER_DEGREE
    dlon = radius_m / (METRES_PER_DEGREE * max(0.1, math.cos(math.radians(latitude))))
    return longitude - dlon, latitude - dlat, longitude + dlon, latitude + dlat


def places_in(bounds: Bounds) -> QuerySet[LocalPlace]:
    box = Polygon.from_bbox(bounds)
    box.srid = 4326
    return LocalPlace.objects.alias(point=LocalPlacePoint()).filter(point__bboverlaps=box)


def nearest_first(places: QuerySet[LocalPlace], latitude: float, longitude: float) -> QuerySet[LocalPlace]:
    """Nearest first with a stable order, so a slice keeps the closest rows.

    ``places`` is a queryset from ``places_in``. Degrees of longitude are shorter than degrees of
    latitude, so this sorts by real distance and not by the index's own.
    """
    return places.alias(metres=MetresFrom(latitude, longitude)).order_by('metres', 'place_id')


@cache
def _index_reads_other_scripts() -> bool:
    """Whether trigrams exist for non-Latin text here: a database with the C locale has none."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT cardinality(show_trgm('日本語')) > 0")
        return cursor.fetchone()[0]


def name_index_finds(token: str) -> bool:
    """Whether the name and address indexes can look the token up. They need three letters."""
    return len(token) >= 3 and (token.isascii() or _index_reads_other_scripts())


def name_contains(places: QuerySet[LocalPlace], tokens: Iterable[str]) -> QuerySet[LocalPlace]:
    for number, token in enumerate(tokens):
        if name_index_finds(token):
            places = places.filter(name_normalized__contains=token)
        else:
            # Not LIKE: Postgres would still choose the name index for it and read all of that.
            position = StrIndex('name_normalized', models.Value(token))
            places = places.alias(**{f'found_{number}': position}).filter(**{f'found_{number}__gt': 0})
    return places


def address_contains(places: QuerySet[LocalPlace], tokens: Iterable[str]) -> QuerySet[LocalPlace]:
    for number, token in enumerate(tokens):
        if name_index_finds(token):
            places = places.filter(address__icontains=token)
        else:
            position = StrIndex(Upper('address'), Upper(models.Value(token)))
            places = places.alias(**{f'address_{number}': position}).filter(**{f'address_{number}__gt': 0})
    return places
