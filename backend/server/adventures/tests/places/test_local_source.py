"""Given the local places table, when it ranks or normalizes a search, then the nearest covered
answer wins and anything out of coverage falls through to the map providers."""

from unittest.mock import patch

from django.test import SimpleTestCase, TestCase, override_settings

from adventures.models import LocalPlace
from adventures.services.places import local_source
from adventures.services.places.local_source import (
    LOCAL_SEARCH_RADIUS_M,
    normalize_query,
    search_places,
)
from adventures.services.places.search import (
    near_viewbox,
    parse_near,
    search_places as provider_search_places,
)
from core.results import ProviderResult

CHICAGO = (41.8781, -87.6298)
TOKYO = (35.6762, 139.6503)
OSM_RESULT = {
    'name': 'Uniqlo 渋谷',
    'display_name': 'Uniqlo, 渋谷, 東京, 日本',
    'lat': '35.6595',
    'lon': '139.6982',
    'importance': 0.5,
    'type': 'clothing_store',
    'category': 'shop',
    'addresstype': 'shop',
}


def make_place(place_id, name, latitude, longitude, **kwargs):
    return LocalPlace.objects.create(
        place_id=place_id,
        name=name,
        name_normalized=normalize_query(name),
        latitude=latitude,
        longitude=longitude,
        **kwargs,
    )


class NormalizationVectorTests(SimpleTestCase):
    """Given a place name, when it is normalized, then the contract's §3 table comes out."""

    def test_the_contract_vectors(self):
        vectors = [
            ('Ila’s Restaurant & Bar', 'ilas restaurant bar'),
            ("ILA'S Chicago", 'ilas chicago'),
            ('Āya Bakery', 'aya bakery'),
            ('Café Mustache', 'cafe mustache'),
            ('７－ＥＬＥＶＥＮ', '7 eleven'),
            ('ﾌｧﾐﾘｰﾏｰﾄ', 'ファミリーマート'),
            ('ガスト 渋谷店', 'ガスト 渋谷店'),
            ('一蘭　本店', '一蘭 本店'),
        ]
        for raw, expected in vectors:
            with self.subTest(raw=raw):
                self.assertEqual(normalize_query(raw), expected)

    def test_empty_input_normalizes_to_empty(self):
        self.assertEqual(normalize_query(''), '')
        self.assertEqual(normalize_query(None), '')


class CjkSearchTests(TestCase):
    """Given Japanese names, when a Japanese query is searched, then substrings find them."""

    def setUp(self):
        make_place(
            'jp-ichiran-shibuya',
            '一蘭 渋谷店',
            35.6595,
            139.6982,
            address='東京都渋谷区神南1-22-7',
            region='japan',
        )
        make_place('jp-gusto', 'ガスト 渋谷店', 35.6581, 139.7013, address='東京都渋谷区', region='japan')

    def test_a_query_without_spaces_finds_a_longer_name(self):
        results = search_places('一蘭', latitude=TOKYO[0], longitude=TOKYO[1])
        self.assertEqual([r['name'] for r in results], ['一蘭 渋谷店'])

    def test_a_voiced_kana_query_matches(self):
        results = search_places('ガスト', latitude=TOKYO[0], longitude=TOKYO[1])
        self.assertEqual([r['name'] for r in results], ['ガスト 渋谷店'])

    def test_an_unrelated_japanese_query_finds_nothing(self):
        self.assertEqual(search_places('寿司', latitude=TOKYO[0], longitude=TOKYO[1]), [])

    def test_two_characters_with_no_map_position_are_left_to_the_map_providers(self):
        # Given a text the name index cannot look up, when nothing narrows the search,
        # then the whole table is not read for it
        with self.assertNumQueries(0):
            self.assertEqual(search_places('一蘭'), [])


class LocationRankingTests(TestCase):
    """Given matches around a point, when searched with that point, then distance breaks ties."""

    def setUp(self):
        # Two matches with the same text score: one ~1 km from the Loop, one ~30 km away.
        make_place('uniqlo-near', 'Uniqlo', 41.8820, -87.6270, region='chicago')
        make_place('uniqlo-far', 'Uniqlo', 41.8781 + 0.27, -87.6298, region='chicago')

    def test_nearest_of_equal_text_scores_comes_first(self):
        results = search_places('uniqlo', latitude=CHICAGO[0], longitude=CHICAGO[1])
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0]['lat'], 41.8820)
        self.assertEqual(results[1]['lat'], 41.8781 + 0.27)

    def test_a_better_text_score_outranks_a_nearer_weaker_match(self):
        make_place('uniqlo-name', 'Uniqlo Shibuya', 41.8781 + 0.2, -87.6298, region='chicago')
        results = search_places('shibuya uniqlo', latitude=CHICAGO[0], longitude=CHICAGO[1])
        self.assertEqual(results[0]['name'], 'Uniqlo Shibuya')
        nearer = search_places('uniqlo', latitude=CHICAGO[0], longitude=CHICAGO[1])
        self.assertEqual(nearer[0]['lat'], 41.8820)


class CoverageGatingTests(TestCase):
    """Given local rows in Chicago, when the map is elsewhere, then the providers answer."""

    def setUp(self):
        make_place('chi-uniqlo-1', 'Uniqlo Michigan Ave', 41.8940, -87.6244, region='chicago')
        make_place('chi-uniqlo-2', 'Uniqlo State St', 41.8920, -87.6280, region='chicago')

    def test_local_rows_answer_within_the_search_radius(self):
        results = local_source.search_places('uniqlo', latitude=CHICAGO[0], longitude=CHICAGO[1])
        self.assertEqual(len(results), 2)
        self.assertTrue(all(r['provider'] == 'local' for r in results))

    def test_rows_beyond_the_search_radius_are_not_a_local_answer(self):
        results = local_source.search_places('uniqlo', latitude=TOKYO[0], longitude=TOKYO[1])
        self.assertEqual(results, [])

    def test_the_boundary_is_the_contract_radius(self):
        # Given the northernmost row, a point 49 km north of it is inside the radius, 51 km is not.
        northernmost = 41.8940
        lat_inside = northernmost + (LOCAL_SEARCH_RADIUS_M - 1000) / 111320.0
        lat_outside = northernmost + (LOCAL_SEARCH_RADIUS_M + 1000) / 111320.0
        self.assertEqual(
            len(local_source.search_places('uniqlo', latitude=lat_inside, longitude=CHICAGO[1])), 2
        )
        self.assertEqual(local_source.search_places('uniqlo', latitude=lat_outside, longitude=CHICAGO[1]), [])

    def test_no_point_keeps_todays_behaviour(self):
        results = local_source.search_places('uniqlo')
        self.assertEqual(len(results), 2)


class RegionDisplayNameTests(TestCase):
    """Given rows from different regions, when a result is built, then it is labelled honestly."""

    def test_a_chicago_row_is_displayed_with_its_city(self):
        # Given a legacy row with no region and a Chicago row with one
        make_place('chi-uniqlo-legacy', 'Uniqlo Michigan Ave', 41.8940, -87.6244, address='700 N Michigan Ave')
        make_place('chi-uniqlo-2', 'Uniqlo State St', 41.8920, -87.6280, address='1 State St', region='chicago')

        # When searched without a point
        results = local_source.search_places('uniqlo')

        # Then both keep the Chicago label
        self.assertEqual(
            sorted(r['display_name'] for r in results),
            ['1 State St, Chicago, IL', '700 N Michigan Ave, Chicago, IL'],
        )

    def test_a_foreign_row_is_not_labelled_chicago(self):
        # Given a Japanese row with an address
        make_place('jp-uniqlo', 'Uniqlo 渋谷店', 35.6595, 139.6982, address='東京都渋谷区', region='japan')

        # When it is searched from Tokyo
        results = local_source.search_places('uniqlo', latitude=TOKYO[0], longitude=TOKYO[1])

        # Then its own address is the display name, with no Chicago suffix
        self.assertEqual([r['name'] for r in results], ['Uniqlo 渋谷店'])
        self.assertEqual(results[0]['display_name'], '東京都渋谷区')


@override_settings(LOCAL_PLACES_ENABLED=True, GOOGLE_MAPS_API_KEY=None)
class ProviderFallthroughTests(TestCase):
    """Given LOCAL_PLACES_ENABLED, when local results are out of range, then Nominatim answers."""

    def setUp(self):
        make_place('chi-uniqlo-1', 'Uniqlo Michigan Ave', 41.8940, -87.6244, region='chicago')
        make_place('chi-uniqlo-2', 'Uniqlo State St', 41.8920, -87.6280, region='chicago')

    @patch('adventures.services.places.search.osm_search')
    def test_a_point_in_tokyo_falls_through_to_nominatim(self, osm):
        osm.return_value = ProviderResult(data=[OSM_RESULT])

        selection = provider_search_places('Uniqlo', near=TOKYO)

        self.assertEqual(selection.provider_used, 'osm')
        self.assertEqual(selection.providers_attempted, ['local', 'osm'])
        self.assertEqual([r['name'] for r in selection.results], ['Uniqlo 渋谷'])
        # And Nominatim is biased to the map the user is looking at
        viewbox = osm.call_args.kwargs['viewbox']
        left, top, right, bottom = (float(part) for part in viewbox.split(','))
        self.assertLess(left, TOKYO[1])
        self.assertGreater(right, TOKYO[1])
        self.assertGreater(top, TOKYO[0])
        self.assertLess(bottom, TOKYO[0])
        self.assertLess(top - TOKYO[0], 1.0)

    @patch('adventures.services.places.search.osm_search')
    def test_a_point_in_chicago_is_answered_locally(self, osm):
        selection = provider_search_places('Uniqlo', near=CHICAGO)

        self.assertEqual(selection.provider_used, 'local')
        self.assertEqual(len(selection.results), 2)
        osm.assert_not_called()

    @patch('adventures.services.places.search.osm_search')
    def test_no_point_keeps_todays_behaviour(self, osm):
        selection = provider_search_places('Uniqlo')

        self.assertEqual(selection.provider_used, 'local')
        self.assertEqual(len(selection.results), 2)
        osm.assert_not_called()

    @patch('adventures.services.places.search.osm_search')
    def test_coordinates_go_straight_to_the_geocoder(self, osm):
        # Given a click on the map, which is looked up as "lat,lon"
        osm.return_value = ProviderResult(data=[OSM_RESULT])

        with self.assertNumQueries(0):
            selection = provider_search_places('41.94017,-87.65045')

        self.assertEqual(selection.providers_attempted, ['osm'])

    @patch('adventures.services.places.search.osm_search')
    def test_no_local_match_falls_through(self, osm):
        osm.return_value = ProviderResult(data=[OSM_RESULT])

        selection = provider_search_places('Mazor', near=CHICAGO)

        self.assertEqual(selection.provider_used, 'osm')
        self.assertEqual(selection.providers_attempted, ['local', 'osm'])


class NearViewboxTests(SimpleTestCase):
    """Given a map centre, when the Nominatim bias is built, then it is a box around the point."""

    def test_the_box_surrounds_the_point_and_widens_with_latitude(self):
        equator = near_viewbox((0.0, 0.0)).split(',')
        north = near_viewbox((60.0, 10.0)).split(',')
        self.assertEqual([float(part) for part in equator], [-0.75, 0.75, 0.75, -0.75])
        self.assertAlmostEqual(float(north[0]), 10.0 - 1.5, places=3)
        self.assertAlmostEqual(float(north[2]), 10.0 + 1.5, places=3)

    def test_no_point_is_no_bias(self):
        self.assertIsNone(near_viewbox(None))


class NearParamTests(SimpleTestCase):
    """Given a `near` query value, when parsed, then only a valid lat,lon is a point."""

    def test_parses_a_point(self):
        self.assertEqual(parse_near('35.6762,139.6503'), (35.6762, 139.6503))
        self.assertEqual(parse_near(' 35.6762 , 139.6503 '), (35.6762, 139.6503))

    def test_anything_else_is_no_point(self):
        for value in (None, '', 'Tokyo', '35.6762', '35.6762,139.6503,1', '91,0', '0,181', 'a,b'):
            with self.subTest(value=value):
                self.assertIsNone(parse_near(value))
