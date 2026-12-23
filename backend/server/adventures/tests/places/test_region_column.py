"""Given migration 0093_localplace_region, when it is applied, then LocalPlace carries an indexed
`region` column that defaults to the empty string."""

from django.db import connection
from django.test import TestCase

from adventures.models import LocalPlace
from adventures.services.places.local_source import normalize_query


class RegionColumnTests(TestCase):
    def test_the_column_defaults_to_empty_and_is_not_null(self):
        # Given the migration ran, when a row is written without a region
        place = LocalPlace.objects.create(
            place_id='legacy-chicago-row',
            name='Legacy Diner',
            name_normalized=normalize_query('Legacy Diner'),
            latitude=41.8781,
            longitude=-87.6298,
        )
        # Then it reads back as the empty string
        place.refresh_from_db()
        self.assertEqual(place.region, '')

    def test_rows_can_be_selected_by_region(self):
        # Given rows from two regions
        for place_id, region in (('chi-row', 'chicago'), ('jp-row', 'japan')):
            LocalPlace.objects.create(
                place_id=place_id,
                name=place_id,
                name_normalized=place_id,
                latitude=35.0,
                longitude=139.0,
                region=region,
            )
        # When one region is selected, then only its rows come back
        self.assertEqual(
            list(LocalPlace.objects.filter(region='japan').values_list('place_id', flat=True)),
            ['jp-row'],
        )

    def test_the_column_has_an_index_in_the_database(self):
        # Given the migration ran, when the table's constraints are inspected
        with connection.cursor() as cursor:
            constraints = connection.introspection.get_constraints(cursor, LocalPlace._meta.db_table)
        # Then an index covers exactly the region column
        self.assertTrue(
            any(
                constraint['index'] and constraint['columns'] == ['region']
                for constraint in constraints.values()
            ),
            constraints,
        )
