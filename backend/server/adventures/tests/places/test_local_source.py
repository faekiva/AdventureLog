"""Given the local places table, when it normalizes or labels a search, then the dataset's own
names come out."""

from django.test import SimpleTestCase, TestCase

from adventures.models import LocalPlace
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
