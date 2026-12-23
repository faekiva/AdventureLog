"""Given the local places table, when it normalizes or labels a search, then the dataset's own
names come out."""

from django.test import SimpleTestCase, TestCase

from adventures.models import LocalPlace
from adventures.services.places import local_source
from adventures.services.places.local_source import normalize_query, search_places

CHICAGO = (41.8781, -87.6298)
TOKYO = (35.6762, 139.6503)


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
        results = search_places('一蘭')
        self.assertEqual([r['name'] for r in results], ['一蘭 渋谷店'])

    def test_a_voiced_kana_query_matches(self):
        results = search_places('ガスト')
        self.assertEqual([r['name'] for r in results], ['ガスト 渋谷店'])

    def test_an_unrelated_japanese_query_finds_nothing(self):
        self.assertEqual(search_places('寿司'), [])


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
    def test_no_local_match_falls_through(self, osm):
        osm.return_value = ProviderResult(data=[OSM_RESULT])

        selection = provider_search_places('Mazor', near=CHICAGO)

        self.assertEqual(selection.provider_used, 'osm')
        self.assertEqual(selection.providers_attempted, ['local', 'osm'])
