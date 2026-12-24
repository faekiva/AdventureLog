"""Given a places table with many rows and several regions, when the picker lists or searches places
for a stop, then the ones closest to the stop are offered."""

from unittest.mock import patch

from django.test import TestCase

from adventures.models import LocalPlace
from adventures.services.places.local_source import normalize_query
from integrations.services.dawarich.places import local_place_candidates, search_candidates
from users.models import CustomUser

LAT = 41.8855
LON = -87.6235


def place(place_id, name, meters_north, address=''):
    return LocalPlace(
        place_id=place_id,
        name=name,
        name_normalized=normalize_query(name),
        latitude=LAT + meters_north / 111320.0,
        longitude=LON,
        address=address,
    )


class PlacesNearTheStopTests(TestCase):
    def setUp(self):
        self.user = CustomUser.objects.create_user(
            username='dawarich-search-user', email='search@example.com', password='testpassword123'
        )

    def search(self, query):
        return [c['id'] for c in search_candidates(self.user, LAT, LON, query)]

    def test_a_search_offers_matches_around_the_stop_nearest_first(self):
        # Given two parks near the stop and one of the same name in another region
        LocalPlace.objects.bulk_create([
            place('far', 'Millennium Park', 900_000),
            place('second', 'Millennium Park Lofts', 3_000),
            place('first', 'Millennium Park', -300),
        ])

        # When the user searches for it, then only the nearby ones are offered
        self.assertEqual(self.search('millennium park'), ['first', 'second'])

    def test_a_search_with_many_matches_keeps_the_closest(self):
        # Given more matches than are shown, the closest of them loaded last
        LocalPlace.objects.bulk_create(
            [place(f'cafe-{m:05}', 'Cafe', m) for m in range(4_000, 100, -100)]
            + [place('closest', 'Cafe', -20)]
        )

        found = self.search('cafe')

        # Then the list is full and starts at the closest
        self.assertEqual(len(found), 30)
        self.assertEqual(found[:2], ['closest', 'cafe-00200'])

    def test_an_address_is_searched_when_no_name_matches(self):
        # Given a place whose address, not its name, holds the query
        LocalPlace.objects.bulk_create([
            place('tacos', 'Millennium Taco and Dog', 20, address='151 N Michigan Ave'),
            place('other', 'Prudential Plaza', 40, address='130 E Randolph St'),
        ])

        self.assertEqual(self.search('151 michigan'), ['tacos'])

    @patch('integrations.services.dawarich.places.MAX_LOCAL_SCAN', 3)
    def test_a_crowded_nearby_list_keeps_the_closest(self):
        # Given more places in the circle than the list reads, the closest loaded last
        LocalPlace.objects.bulk_create([place(f'p{m}', 'Shop', m) for m in (-200, -150, -100, 90, 50, 10)])

        candidates = local_place_candidates(LAT, LON, 250)

        # Then the closest are the ones listed
        self.assertEqual({c['id'] for c in candidates}, {'p10', 'p50', 'p90'})
