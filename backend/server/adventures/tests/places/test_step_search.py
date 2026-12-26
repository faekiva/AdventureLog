"""Given places in and around the map, when they are searched outward, then what the map shows
answers first and each later step adds only ground that was not searched yet."""

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import SimpleTestCase, TestCase, override_settings

from adventures.models import LocalPlace
from adventures.services.places.local_source import normalize_query
from adventures.services.places.step_search import plan_steps

CLARK_AND_BELMONT = (41.9399, -87.6530)
VIEW = '-87.660,41.9335,-87.642,41.9445'
# Roughly a kilometre of latitude.
KM = 1 / 111.32


def make_place(place_id, name, latitude, longitude, **kwargs):
    return LocalPlace.objects.create(
        place_id=place_id, name=name, name_normalized=normalize_query(name),
        latitude=latitude, longitude=longitude, region='chicago', **kwargs,
    )


@override_settings(LOCAL_PLACES_ENABLED=True, ENABLE_RATE_LIMITS=False)
class SearchOutwardTests(TestCase):
    def setUp(self):
        self.client.force_login(get_user_model().objects.create_user('kiva', password='x'))
        lat, lon = CLARK_AND_BELMONT
        make_place('quandary', 'The Quandary Escape Rooms', 41.94017, -87.650454, address='3205 N Clark St')
        make_place('near', 'Escape Artistry', lat + 3 * KM, lon)
        make_place('downtown', 'Escape', lat + 9 * KM, lon)
        make_place('far', 'Escape', lat + 40 * KM, lon)
        make_place('other-city', 'Escape', lat + 200 * KM, lon)

    def search(self, q='escape', **params):
        near = ','.join(map(str, CLARK_AND_BELMONT))
        response = self.client.get('/api/places/search-outward/', {'q': q, 'near': near, 'view': VIEW, **params})
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def walk(self, **params):
        """Every step's names, following ``next_step`` to the end."""
        pages, step = [], 0
        while step is not None:
            body = self.search(step=step, **params)
            pages.append([r['name'] + '@' + str(round(r['lat'], 2)) for r in body['results']])
            step = body['next_step']
        return pages

    def test_what_the_map_shows_answers_first_even_when_a_farther_name_fits_better(self):
        # When "escape" is searched with the map on Clark and Belmont
        body = self.search()

        # Then the one in view is the whole first answer, and there is more to ask for
        self.assertEqual([r['name'] for r in body['results']], ['The Quandary Escape Rooms'])
        self.assertIsNotNone(body['next_step'])

    def test_later_steps_go_outward_and_never_repeat_a_place(self):
        pages = self.walk()

        self.assertEqual(
            [page for page in pages if page],
            [['The Quandary Escape Rooms@41.94'], ['Escape Artistry@41.97'], ['Escape@42.02'], ['Escape@42.3']],
        )

    def test_empty_ground_is_skipped_in_one_request(self):
        # Given nothing called "artistry" in view, when it is searched
        body = self.search(q='artistry')

        # Then the first answer already has the match from farther out
        self.assertEqual([r['name'] for r in body['results']], ['Escape Artistry'])

    def test_no_match_within_reach_ends_the_search(self):
        self.assertEqual(self.search(q='nothing here'), {'results': [], 'next_step': None})

    def test_a_crowded_step_still_leaves_the_ring_outside_it_reachable(self):
        # Given more matches in view than one step ranks
        LocalPlace.objects.bulk_create(
            LocalPlace(place_id=f'c{i}', name='Coffee', name_normalized='coffee',
                       latitude=41.94, longitude=-87.65 + i * 1e-6)
            for i in range(250)
        )
        make_place('ring', 'Coffee Ring', CLARK_AND_BELMONT[0] + 3 * KM, CLARK_AND_BELMONT[1])

        # When the search goes on past the view
        first = self.search(q='coffee')
        second = self.search(q='coffee', step=first['next_step'])

        # Then the ring's own match is there, not hidden behind nearer ones
        self.assertEqual(len(first['results']), 20)
        self.assertEqual([r['name'] for r in second['results']], ['Coffee Ring'])

    def test_without_a_view_the_rings_start_at_the_centre(self):
        self.assertEqual(self.search(view='')['results'][0]['name'], 'The Quandary Escape Rooms')

    def test_a_view_of_half_the_country_starts_from_its_middle(self):
        # Given a map that shows hundreds of kilometres, when it is searched
        pages = [page for page in self.walk(view='-95,35,-80,48') if page]

        # Then the middle comes first and the edge of the view is still searched
        self.assertEqual(pages[0][-1], 'The Quandary Escape Rooms@41.94')
        self.assertEqual(pages[-1], ['Escape@43.74'])

    def test_a_text_the_name_index_cannot_look_up_never_reads_half_the_country(self):
        # Given a two-letter name far from the middle of a very wide view
        make_place('tiny', 'Zz', 47.0, -87.65)

        # Then it is not found from here, and the map providers are asked instead
        self.assertEqual(self.search(q='zz', view='-95,35,-80,48'), {'results': [], 'next_step': None})

    def test_bad_coordinates_are_refused(self):
        for params in ({'near': 'Chicago'}, {'near': '41,-87', 'view': '1,2,3'}, {'near': '41,-87', 'view': '5,5,1,1'}):
            with self.subTest(params=params):
                response = self.client.get('/api/places/search-outward/', {'q': 'x', **params})
                self.assertEqual(response.status_code, 400)

    @override_settings(LOCAL_PLACES_ENABLED=False)
    def test_without_the_dataset_there_is_no_answer_here(self):
        self.assertEqual(self.search(), {'results': [], 'next_step': None})


class PlanTests(SimpleTestCase):
    """Given a view, when the steps are planned, then together they cover it out to the last ring."""

    def test_rings_start_past_the_corners_of_the_view(self):
        steps = plan_steps(CLARK_AND_BELMONT, (-87.70, 41.91, -87.61, 41.97))

        self.assertIsNone(steps[0].within_m)
        # The corners are about 5 km out, so the first ring is the 12 km one, read from its centre
        self.assertEqual([(s.beyond_m, s.within_m) for s in steps[1:]],
                         [(0.0, 12_000.0), (12_000.0, 25_000.0), (25_000.0, 50_000.0)])
        self.assertTrue(all(s.excluding for s in steps[1:]))

    def test_the_middle_of_a_very_wide_view_is_read_without_reading_the_rest(self):
        # Given a view of all of Japan, whose rows are most of the table
        steps = plan_steps((36.5, 138.0), (128.0, 30.0, 146.0, 46.0))

        # Then each ring reads a box of its own size, and only the last step reads the view
        for step in steps[:-1]:
            self.assertLess(step.bounds[3] - step.bounds[1], 2.1 * step.within_m / 111_320)
        self.assertEqual(steps[-1].bounds, (128.0, 30.0, 146.0, 46.0))
        self.assertTrue(steps[-1].needs_name_index)


@override_settings(LOCAL_PLACES_ENABLED=True)
class LocalPlaceDetailTests(TestCase):
    def setUp(self):
        self.client.force_login(get_user_model().objects.create_user('kiva', password='x'))
        make_place('fsq:1', 'The Quandary Escape Rooms', 41.94, -87.65, address='3205 N Clark St', phone='(224) 307-4886')

    def test_a_place_drawn_on_the_map_can_be_read(self):
        body = self.client.get('/api/places/local/', {'id': 'fsq:1'}).json()

        self.assertEqual((body['address'], body['phone']), ('3205 N Clark St', '(224) 307-4886'))

    def test_an_unknown_id_is_not_found(self):
        self.assertEqual(self.client.get('/api/places/local/', {'id': 'nope'}).status_code, 404)


class SpatialIndexTests(TestCase):
    """Given the position index, when places in a box are read, then the query is one it can answer.

    The index is on an expression: a query that spells it differently silently scans every row.
    """

    def test_reading_a_box_uses_the_position_index(self):
        from adventures.services.places.local_queries import places_in

        with connection.cursor() as cursor:
            cursor.execute('SET LOCAL enable_seqscan = off')
        plan = places_in((-87.66, 41.93, -87.64, 41.95)).explain()

        self.assertIn('localplace_point_idx', plan)
