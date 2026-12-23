"""Given the places table now carries several regions, when Dawarich import candidates are built
for a stop outside Chicago, then that region's rows come back."""

from types import SimpleNamespace

from django.test import TestCase

from adventures.models import LocalPlace
from adventures.services.places.local_source import normalize_query
from integrations.services.dawarich.places import (
    DEFAULT_RADIUS_M,
    candidates_response,
    local_place_candidates,
    search_candidates,
)
from users.models import CustomUser

TOKYO_LAT = 35.6762
TOKYO_LON = 139.6503


def tokyo_place(place_id, name, meters_north=0.0, region='japan'):
    return LocalPlace.objects.create(
        place_id=place_id,
        name=name,
        name_normalized=normalize_query(name),
        latitude=TOKYO_LAT + meters_north / 111320.0,
        longitude=TOKYO_LON,
        address='東京都渋谷区',
        category='restaurant',
        category_group='Dining and Drinking',
        layer='business',
        rec_categories=[],
        region=region,
    )


class NonChicagoCandidateTests(TestCase):
    def setUp(self):
        self.user = CustomUser.objects.create_user(
            username='dawarich-tokyo-user', email='tokyo@example.com', password='testpassword123'
        )

    def test_nearby_candidates_include_a_tokyo_row(self):
        # Given a local place 30 m from a Tokyo stop
        tokyo_place('jp-ramen', '一蘭 渋谷店', meters_north=30)

        # When nearby candidates are built for the stop
        candidates = local_place_candidates(TOKYO_LAT, TOKYO_LON, DEFAULT_RADIUS_M)

        # Then the row is offered, with its region's address
        self.assertEqual([c['key'] for c in candidates], ['local:jp-ramen'])
        self.assertEqual(candidates[0]['name'], '一蘭 渋谷店')
        self.assertLess(candidates[0]['distance_m'], 40)

    def test_the_candidates_response_comes_back_for_a_tokyo_stop(self):
        # Given a Tokyo row and a stop at the same point
        tokyo_place('jp-ramen', '一蘭 渋谷店')
        stop = SimpleNamespace(latitude=TOKYO_LAT, longitude=TOKYO_LON)

        # When the response is built
        response = candidates_response(self.user, stop, DEFAULT_RADIUS_M)

        # Then it lists the row and preselects it
        self.assertEqual([c['id'] for c in response['candidates']], ['jp-ramen'])
        self.assertEqual(response['preselected_key'], 'local:jp-ramen')

    def test_a_japanese_name_query_finds_the_tokyo_row(self):
        # Given a Tokyo row whose name has no spaces between the words
        tokyo_place('jp-ramen', '一蘭 渋谷店')

        # When the picker's search is used
        candidates = search_candidates(self.user, TOKYO_LAT, TOKYO_LON, '一蘭')

        # Then the row is a candidate
        self.assertEqual([c['id'] for c in candidates], ['jp-ramen'])
