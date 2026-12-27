"""Given local places with addresses, when an address is searched with no map position, then the map
providers answer first and the places at that address answer when they cannot."""

from unittest.mock import patch

from django.db import connection
from django.test import TestCase, override_settings

from adventures.models import LocalPlace
from adventures.services.places.local_queries import address_contains
from adventures.services.places.search import search_places
from adventures.tests.places.test_local_source import OSM_RESULT, TOKYO, make_place
from core.results import ProviderResult


@override_settings(LOCAL_PLACES_ENABLED=True, GOOGLE_MAPS_API_KEY=None)
@patch('adventures.services.places.search.osm_search')
class AddressSearchTests(TestCase):
    def setUp(self):
        make_place('mall', 'ららぽーと福岡', 33.5647, 130.4402, address='博多区那珂6-23-1, 福岡市', region='japan')
        make_place('bakery', '伊都きんぐ', 33.5647, 130.4402, address='博多区那珂6丁目23-1, 福岡市', region='japan')
        make_place('other', 'もやい', 33.5600, 130.4300, address='南区五十川1-15-4, 福岡市', region='japan')
        make_place('chi', 'Corner Shop', 41.8940, -87.6244, address='700 N Michigan Ave', region='chicago')

    def test_an_address_the_providers_do_not_know_finds_the_places_there(self, osm):
        osm.return_value = ProviderResult(data=[])

        selection = search_places('那珂6-23-1')

        self.assertIsNone(selection.error)
        self.assertEqual(selection.provider_used, 'local')
        self.assertEqual({r['name'] for r in selection.results}, {'ららぽーと福岡', '伊都きんぐ'})

    def test_either_way_of_writing_the_block_finds_both(self, osm):
        osm.return_value = ProviderResult(data=[])

        names = {r['name'] for r in search_places('博多区那珂6丁目23-1').results}

        self.assertEqual(names, {'ららぽーと福岡', '伊都きんぐ'})

    def test_a_longer_house_number_is_another_address(self, osm):
        osm.return_value = ProviderResult(data=[])
        make_place('next-door', 'となり', 33.5647, 130.4402, address='博多区那珂6-23-12, 福岡市', region='japan')

        self.assertNotIn('となり', [r['name'] for r in search_places('那珂6-23-1').results])
        # But it is better than nothing when the exact one is not known
        self.assertEqual([r['name'] for r in search_places('那珂6-23-12').results], ['となり'])

    def test_letter_case_does_not_matter(self, osm):
        osm.return_value = ProviderResult(data=[])

        self.assertEqual([r['name'] for r in search_places('700 n michigan').results], ['Corner Shop'])

    def test_a_provider_answer_wins_over_the_shops_at_the_address(self, osm):
        osm.return_value = ProviderResult(data=[OSM_RESULT])

        self.assertEqual(search_places('700 N Michigan Ave').provider_used, 'osm')

    def test_an_address_nobody_knows_is_still_no_result(self, osm):
        osm.return_value = ProviderResult(data=[])

        selection = search_places('99999 Nowhere Boulevard')

        self.assertEqual((selection.results, selection.provider_used), ([], None))
        self.assertTrue(selection.error)

    def test_words_too_short_to_look_up_do_not_read_the_table(self, osm):
        osm.return_value = ProviderResult(data=[])

        with self.assertNumQueries(0):
            search_places('6-23')

    def test_a_map_position_still_limits_addresses_to_its_surroundings(self, osm):
        osm.return_value = ProviderResult(data=[])
        make_place('tokyo', '一蘭', 35.6595, 139.6982, address='那珂6-23-1', region='japan')

        selection = search_places('那珂6-23-1', near=TOKYO)

        self.assertEqual([r['name'] for r in selection.results], ['一蘭'])


class AddressIndexTests(TestCase):
    def test_the_lookup_is_one_the_index_can_serve(self):
        # Given an index on UPPER(address), when reading the whole table is ruled out,
        # then the query uses it, so its expression matches the index's
        with connection.cursor() as cursor:
            cursor.execute('SET LOCAL enable_seqscan = off')
        plan = address_contains(LocalPlace.objects.all(), ['michigan', '23']).explain()
        self.assertIn('localplace_address_trgm_idx', plan)
