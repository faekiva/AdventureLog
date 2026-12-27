"""Given a typed search that finds little or nothing, when a language model is set up, then what it
suggests is searched for, and only real places come back."""

import json
import tempfile
from unittest.mock import MagicMock, patch

import requests
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from adventures.tests.places.test_local_source import CHICAGO, OSM_RESULT, make_place
from core.results import ProviderResult

TYPED = 'Mitsui Shopping Center LaLaport'


def answer(*searches):
    response = MagicMock()
    response.json.return_value = {'choices': [{'message': {'content': json.dumps({'searches': searches})}}]}
    return response



def reading(**readings):
    response = MagicMock()
    response.json.return_value = {'choices': [{'message': {'content': json.dumps({'readings': readings})}}]}
    return response


@override_settings(
    LOCAL_PLACES_ENABLED=True, GOOGLE_MAPS_API_KEY=None,
    PLACES_LLM_URL='http://llm.test/v1', PLACES_LLM_MODEL='some-model', PLACES_LLM_TOKEN_FILE='',
)
class SuggestedSearchTests(TestCase):
    def setUp(self):
        cache.clear()
        address = '博多区那珂6-23-1, 福岡市'
        make_place('shop', 'ロフト', 33.5647, 130.4402, address=address, region='japan')
        make_place('mall', 'ららぽーと福岡', 33.5647, 130.4402, address=address, region='japan')
        make_place('bank', 'ATM ららぽーと福岡', 33.5647, 130.4402, address=address, region='japan')
        make_place('uniqlo', 'Uniqlo Lalaport Fukuoka', 33.5647, 130.4402, region='japan')
        self.client = APIClient()
        self.client.force_authenticate(get_user_model().objects.create_user('ada', password='x'))
        self.osm = self.patched('adventures.services.places.search.osm_search', ProviderResult(data=[]))
        self.llm = self.patched('adventures.providers.places.llm.requests.post', answer('ららぽーと福岡'))

    def patched(self, target, returns):
        patcher = patch(target, return_value=returns)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def names(self, q, **params):
        response = self.client.get('/api/places/search/', {'q': q, 'suggest': 'true', **params})
        self.assertEqual(response.status_code, 200)
        self.body = response.json()
        return [place['name'] for place in self.body['results']]

    def test_an_english_name_finds_the_place_under_its_local_name(self):
        self.assertEqual(self.names(TYPED)[0], 'ららぽーと福岡')
        self.assertEqual(self.body['providers_attempted'], ['local', 'osm', 'llm'])

    def test_a_place_far_from_the_map_is_still_found(self):
        self.assertEqual(self.names(TYPED, near='%s,%s' % CHICAGO)[0], 'ららぽーと福岡')

    def test_an_address_finds_the_building_before_its_shops(self):
        self.llm.return_value = answer('博多区那珂6-23-1')

        self.assertEqual(self.names('6-chōme-23-1 Naka, Hakata Ward, Fukuoka')[0], 'ららぽーと福岡')

    def test_one_shop_that_mentions_the_text_is_not_the_whole_answer(self):
        self.assertEqual(
            self.names('LaLaport Fukuoka'), ['ららぽーと福岡', 'ATM ららぽーと福岡', 'Uniqlo Lalaport Fukuoka'],
        )

    def test_a_plain_answer_does_not_ask_the_model(self):
        self.assertEqual(self.names('uniqlo'), ['Uniqlo Lalaport Fukuoka'])
        self.llm.assert_not_called()

    def test_a_lookup_nobody_typed_does_not_ask_the_model(self):
        response = self.client.get('/api/places/search/', {'q': TYPED})

        self.assertEqual(response.json()['results'], [])
        self.llm.assert_not_called()

    @override_settings(PLACES_LLM_URL='')
    def test_nothing_is_sent_without_a_model(self):
        self.assertEqual(self.names(TYPED), [])
        self.llm.assert_not_called()

    def test_coordinates_are_not_sent(self):
        self.names('33.5647,130.4402')
        self.llm.assert_not_called()

    def test_only_the_typed_text_is_sent(self):
        self.names(TYPED, near='33.5,130.4')

        messages = self.llm.call_args.kwargs['json']['messages']
        self.assertEqual([m['content'] for m in messages if m['role'] == 'user'], [TYPED])
        self.assertNotIn('130.4', json.dumps(messages))

    def test_a_district_written_wrong_is_found_by_how_it_is_read(self):
        # Given a model that writes Naka as 中, and two districts of the ward with that block
        make_place('far', 'よそ', 33.56, 130.45, address='博多区諸岡6丁目23-1', region='japan')
        self.llm.side_effect = [answer('福岡市博多区中6-23-1'), reading(那珂='naka', 諸岡='moroka')]

        names = self.names('6-chōme-23-1 Naka, Hakata Ward, Fukuoka')

        self.assertEqual(names[0], 'ららぽーと福岡')
        self.assertNotIn('よそ', names)

    def test_an_address_that_does_not_exist_is_not_swapped_for_one_that_does(self):
        self.llm.side_effect = [answer('福岡市博多区諸岡6-23-1'), reading(那珂='naka')]

        self.assertEqual(self.names('6-chōme-23-1 Moroka, Hakata Ward, Fukuoka'), [])

    def test_long_vowels_and_spaces_do_not_matter(self):
        make_place('park', '公園', 33.58, 130.37, address='中央区大濠公園1-2', region='japan')
        self.llm.side_effect = [answer('福岡市中央区大堀公園1-2'), reading(大濠公園='ohorikoen')]

        self.assertEqual(self.names('1-2 Ōhori Kōen, Chuo Ward, Fukuoka'), ['公園'])

    def test_a_chain_lists_its_malls_before_shops_with_shorter_names(self):
        make_place('dentist', 'ららぽーと歯科', 35.68, 139.99, region='japan')
        self.llm.return_value = answer('ららぽーと')

        self.assertEqual(self.names(TYPED)[0], 'ららぽーと福岡')

    def test_text_that_is_no_place_is_asked_about_once(self):
        self.llm.return_value = answer()

        self.assertEqual(self.names('my dentist appointment'), [])
        self.assertEqual(self.llm.call_count, 1)

    def test_a_suggestion_outside_the_dataset_is_looked_up_with_the_providers(self):
        self.llm.return_value = answer('清水寺')
        temple = {**OSM_RESULT, 'name': '清水寺', 'display_name': '清水寺, 京都市'}
        self.osm.side_effect = lambda q, **_: ProviderResult(data=[temple] if q == '清水寺' else [])

        self.assertEqual(self.names('Kiyomizu Temple'), ['清水寺'])

    def test_a_provider_answer_that_only_looks_like_the_suggestion_is_not_shown(self):
        # Given Nominatim, which answers 覗坂 with 寺坂
        other = {**OSM_RESULT, 'name': '寺坂', 'display_name': '寺坂, 今治市'}
        self.llm.return_value = answer('覗坂')
        self.osm.side_effect = lambda q, **_: ProviderResult(data=[other] if q == '覗坂' else [])

        self.assertEqual(self.names('Nozokizaka Slope'), [])

    def test_a_vaguer_suggestion_does_not_beat_a_better_one(self):
        # Given a salon that shares a word with the museum
        make_place('salon', 'Louvre', 35.4, 136.7, region='japan')
        museum = {**OSM_RESULT, 'name': 'Musée du Louvre', 'display_name': 'Musée du Louvre, Paris'}
        self.llm.return_value = answer('Musée du Louvre', 'Louvre')
        self.osm.side_effect = lambda q, **_: ProviderResult(data=[museum] if q == 'Musée du Louvre' else [])

        self.assertEqual(self.names('Louvre Museum Pariss'), ['Musée du Louvre'])

    def test_a_suggestion_nothing_matches_is_never_shown_as_a_place(self):
        self.llm.return_value = answer('存在しない場所')

        self.assertEqual(self.names(TYPED), [])
        self.assertTrue(self.body['warning'])

    def test_a_model_that_fails_leaves_the_plain_result(self):
        broken = MagicMock()
        broken.json.return_value = {'choices': [{'message': {'content': None}}]}
        for failure in ({'side_effect': requests.exceptions.ConnectTimeout()}, {'return_value': broken}):
            with self.subTest(failure=failure):
                self.llm.configure_mock(**{'side_effect': None, **failure})
                self.assertEqual(self.names(TYPED), [])

    def test_the_same_search_is_not_sent_twice(self):
        self.names(TYPED)
        self.names(TYPED)
        self.assertEqual(self.llm.call_count, 1)

    def test_the_token_is_read_from_its_file_for_every_request(self):
        with tempfile.NamedTemporaryFile('w+') as token, override_settings(PLACES_LLM_TOKEN_FILE=token.name):
            for value in ('first', 'second'):
                token.seek(0)
                token.truncate()
                token.write(value + '\n')
                token.flush()
                self.names(f'{TYPED} {value}')
                self.assertEqual(self.llm.call_args.kwargs['headers'], {'Authorization': f'Bearer {value}'})
