"""Given a map centre, when Places search falls through to Nominatim, then the request carries a
viewbox bias around it so the answers come from the map the user is looking at."""

from unittest.mock import MagicMock, patch

from django.core.cache import cache
from django.test import SimpleTestCase

from adventures.providers.places.osm import search_places as osm_search_places


def response(data):
    r = MagicMock()
    r.json.return_value = data
    r.raise_for_status.return_value = None
    return r


class NominatimViewboxTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    @patch('adventures.providers.places.osm.requests.get')
    def test_a_viewbox_is_sent_when_given(self, mock_get):
        # Given a Nominatim search biased to Tokyo
        mock_get.return_value = response([{'name': 'UNIQLO'}])

        # When the search runs with that viewbox
        osm_search_places('Uniqlo', viewbox='138.7369,36.4262,140.5637,34.9262')

        # Then the request carries it as Nominatim's viewbox parameter
        self.assertEqual(mock_get.call_args.kwargs['params']['viewbox'], '138.7369,36.4262,140.5637,34.9262')

    @patch('adventures.providers.places.osm.requests.get')
    def test_no_viewbox_without_one(self, mock_get):
        # Given a Nominatim search with no bias
        mock_get.return_value = response([{'name': 'UNIQLO'}])

        # When the search runs
        osm_search_places('Uniqlo')

        # Then no viewbox parameter is sent
        self.assertNotIn('viewbox', mock_get.call_args.kwargs['params'])

    @patch('adventures.providers.places.osm.requests.get')
    def test_the_cache_is_per_viewbox(self, mock_get):
        # Given two maps asking for the same query
        mock_get.side_effect = [response([{'name': 'UNIQLO Shibuya'}]), response([{'name': 'Uniqlo Loop'}])]

        # When one searches Tokyo and the other Chicago
        tokyo = osm_search_places('Uniqlo', viewbox='138.7,36.4,140.6,34.9')
        chicago = osm_search_places('Uniqlo', viewbox='-88.4,42.6,-86.8,41.1')

        # Then neither answer is served from the other's cache entry
        self.assertEqual(tokyo.data[0]['name'], 'UNIQLO Shibuya')
        self.assertEqual(chicago.data[0]['name'], 'Uniqlo Loop')
        self.assertEqual(mock_get.call_count, 2)
