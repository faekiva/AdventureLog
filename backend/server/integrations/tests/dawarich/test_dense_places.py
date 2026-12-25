"""Given a stop in a dense city, when its places are listed, then none within the circle is left out,
however many there are, and a first part can be asked for."""

from datetime import datetime, timedelta, timezone

from rest_framework.test import APITestCase

from adventures.models import LocalPlace, Visit
from integrations.models import DawarichIntegration, DawarichStop
from users.models import CustomUser

LAT = 35.67
LON = 139.7624
START = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


def place(place_id, meters_north, *, everyday=False):
    return LocalPlace(
        place_id=place_id,
        name=place_id,
        name_normalized=place_id,
        latitude=LAT + meters_north / 111320.0,
        longitude=LON,
        category='Office' if everyday else 'Ramen Restaurant',
        category_group='Business and Professional Services' if everyday else 'Dining and Drinking',
    )


class DensePlacesTests(APITestCase):
    def setUp(self):
        self.user = CustomUser.objects.create_user(
            username='dawarich-dense-user', email='dense@example.com', password='testpassword123'
        )
        self.client.force_authenticate(self.user)
        DawarichIntegration.objects.create(user=self.user, server_url='https://dawarich.example', api_key='key')
        self.stop = DawarichStop.objects.create(
            user=self.user, start_at=START, end_at=START + timedelta(hours=1), latitude=LAT, longitude=LON
        )

    def given_offices_up_to_90_m(self, count):
        LocalPlace.objects.bulk_create(
            [place(f'office-{i:04}', 90 * (i + 1) / count, everyday=True) for i in range(count)]
        )

    def candidates(self, **params):
        response = self.client.get(f'/api/integrations/dawarich/stops/{self.stop.id}/candidates/', params)
        self.assertEqual(response.status_code, 200)
        return response.json()

    def queued_guess(self):
        [stop] = self.client.get('/api/integrations/dawarich/stops/').json()['stops']
        return stop['guess'] and stop['guess']['key']

    def test_a_restaurant_past_hundreds_of_offices_is_listed(self):
        # Given more offices around the stop than a list used to hold, and a restaurant past them
        self.given_offices_up_to_90_m(700)
        place('ramen', 240).save()

        # When the stop's places are listed
        data = self.candidates()

        # Then every one of them is there, the restaurant ahead of the offices
        self.assertEqual(len(data['candidates']), 701)
        self.assertEqual(data['candidates'][0]['id'], 'ramen')
        self.assertFalse(data['has_more'])

    def test_a_first_part_holds_the_closest_and_says_there_is_more(self):
        # Given more places than the first part holds, the closest loaded last
        LocalPlace.objects.bulk_create([place(f'p{m}', m) for m in (200, 150, 100, 90, 50, 10)])

        # When only the first three are asked for, then they are the closest ones
        first = self.candidates(limit=3)
        self.assertEqual([c['id'] for c in first['candidates']], ['p10', 'p50', 'p90'])
        self.assertTrue(first['has_more'])

        # And a part with room for all of them is the whole list
        self.assertFalse(self.candidates(limit=7)['has_more'])

    def test_a_first_part_already_knows_the_best_guess(self):
        # Given a restaurant within 100 m that the first part does not reach
        self.given_offices_up_to_90_m(20)
        place('ramen', 95).save()

        first = self.candidates(limit=5)

        # Then the guess is the restaurant, the same as in the whole list and in the queue
        self.assertNotIn('local:ramen', [c['key'] for c in first['candidates']])
        self.assertEqual(first['guess']['key'], 'local:ramen')
        self.assertEqual(self.candidates()['guess']['key'], 'local:ramen')
        self.assertEqual(self.queued_guess(), 'local:ramen')

    def test_a_stop_with_nothing_close_is_guessed_from_the_rest_of_the_circle(self):
        # Given an office and, further out, a restaurant, both past 100 m
        LocalPlace.objects.bulk_create([place('ramen', 220), place('office', 180, everyday=True)])

        # Then the nearest of them is the guess
        self.assertEqual(self.queued_guess(), 'local:office')
        self.assertEqual(self.candidates()['guess']['key'], 'local:office')

    def test_a_place_right_on_the_guess_radius_is_guessed_the_same_everywhere(self):
        # Given a restaurant a few centimeters past 100 m, shown as 100.0 m, and an office at the stop
        LocalPlace.objects.bulk_create([place('ramen', 100.15), place('office', 5, everyday=True)])
        listed = {c['id']: c['distance_m'] for c in self.candidates()['candidates']}
        self.assertEqual(listed['ramen'], 100.0)

        self.assertEqual(self.candidates()['guess']['key'], 'local:ramen')
        self.assertEqual(self.queued_guess(), 'local:ramen')

    def test_a_stop_with_no_places_has_no_guess(self):
        self.assertIsNone(self.queued_guess())
        self.assertEqual(self.candidates()['candidates'], [])

    def test_confirming_every_guess_uses_the_guess_shown(self):
        # Given a stop whose guess is a restaurant past the offices
        self.given_offices_up_to_90_m(20)
        place('ramen', 95).save()

        # When all best guesses are confirmed
        response = self.client.post('/api/integrations/dawarich/stops/confirm-all/', {}, format='json')

        # Then the visit is at the restaurant
        self.assertEqual(response.json(), {'confirmed': 1, 'skipped': 0})
        self.assertEqual(Visit.objects.get().location.name, 'ramen')
