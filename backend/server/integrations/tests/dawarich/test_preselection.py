"""Given a stop and nearby places, when candidates are built, then the initial guess follows the rule."""

from datetime import datetime, timezone

from django.contrib.gis.geos import Point
from django.test import TestCase

from adventures.models import Category, LocalPlace, Location, Visit
from integrations.services.dawarich.places import (
    DEFAULT_RADIUS_M,
    nearby_candidates,
    pick_initial_guess,
)
from users.models import CustomUser

STOP_LAT = 41.8826
STOP_LON = -87.6226


def at(lat=STOP_LAT, lon=STOP_LON, meters_north=0.0, meters_east=0.0):
    return (
        lat + meters_north / 111320.0,
        lon + meters_east / (111320.0 * 0.7434),
    )


class PreselectionTests(TestCase):
    def setUp(self):
        self.user = CustomUser.objects.create_user(
            username='dawarich-guess-user', email='guess@example.com', password='testpassword123'
        )

    def make_location(self, name, meters_north, meters_east=0.0, visits=0, last_visit=None):
        lat, lon = at(meters_north=meters_north, meters_east=meters_east)
        location = Location.objects.create(
            user=self.user,
            name=name,
            coordinates=Point(lon, lat, srid=4326),
            location=f'{name} address',
        )
        for index in range(visits):
            Visit.objects.create(
                location=location,
                start_date=last_visit or datetime(2026, 11, 1 + index, tzinfo=timezone.utc),
            )
        return location

    def make_local_place(self, name, meters_north, meters_east=0.0, category='restaurant',
                         category_group='Dining and Drinking'):
        lat, lon = at(meters_north=meters_north, meters_east=meters_east)
        return LocalPlace.objects.create(
            place_id=f'local-{name}-{meters_north}-{meters_east}',
            name=name,
            name_normalized=name.lower(),
            latitude=lat,
            longitude=lon,
            address=f'{name} address',
            category=category,
            category_group=category_group,
            layer='business',
            rec_categories=[],
        )

    def test_a_visited_place_within_100m_beats_a_nearer_never_visited_business(self):
        # Given a visited place 80 m away and a business 20 m away
        visited = self.make_location('Old Favorite', meters_north=80, visits=1)
        self.make_local_place('Closer Cafe', meters_north=20)

        # When candidates and the initial guess are computed
        candidates = nearby_candidates(self.user, STOP_LAT, STOP_LON, DEFAULT_RADIUS_M)
        guess = pick_initial_guess(candidates, STOP_LAT, STOP_LON)

        # Then the visited place is preselected
        self.assertEqual(guess, f'location:{visited.id}')

    def test_a_visited_place_150m_away_does_not_beat_the_nearest_candidate(self):
        # Given a visited place 150 m away and a business 20 m away
        self.make_location('Too Far Favorite', meters_north=150, visits=3)
        nearest = self.make_local_place('Closer Cafe', meters_north=20)

        # When the initial guess is computed
        candidates = nearby_candidates(self.user, STOP_LAT, STOP_LON, DEFAULT_RADIUS_M)
        guess = pick_initial_guess(candidates, STOP_LAT, STOP_LON)

        # Then the nearest candidate wins
        self.assertEqual(guess, f'local:{nearest.place_id}')

    def test_with_no_visited_places_the_nearest_candidate_is_chosen(self):
        # Given an unvisited own place 80 m away and a business 20 m away
        self.make_location('Want To Go', meters_north=80, visits=0)
        nearest = self.make_local_place('Closer Cafe', meters_north=20)

        # When the initial guess is computed
        candidates = nearby_candidates(self.user, STOP_LAT, STOP_LON, DEFAULT_RADIUS_M)
        guess = pick_initial_guess(candidates, STOP_LAT, STOP_LON)

        # Then the nearest place is preselected
        self.assertEqual(guess, f'local:{nearest.place_id}')

    def test_most_visits_wins_among_visited_places_within_100m(self):
        # Given a 60 m place with one visit and a 90 m place with two visits
        self.make_location('Once', meters_north=60, visits=1, last_visit=datetime(2026, 12, 1, tzinfo=timezone.utc))
        most = self.make_location('Often', meters_north=90, visits=2, last_visit=datetime(2026, 10, 1, tzinfo=timezone.utc))

        # When the initial guess is computed
        candidates = nearby_candidates(self.user, STOP_LAT, STOP_LON, DEFAULT_RADIUS_M)

        # Then the most visited place wins
        self.assertEqual(pick_initial_guess(candidates, STOP_LAT, STOP_LON), f'location:{most.id}')

    def test_most_recent_visit_breaks_a_visit_count_tie(self):
        # Given two visited places with one visit each, the far one visited more recently
        self.make_location('Older', meters_north=60, visits=1, last_visit=datetime(2026, 9, 1, tzinfo=timezone.utc))
        recent = self.make_location('Recent', meters_north=90, visits=1, last_visit=datetime(2026, 12, 1, tzinfo=timezone.utc))

        # When the initial guess is computed
        candidates = nearby_candidates(self.user, STOP_LAT, STOP_LON, DEFAULT_RADIUS_M)

        # Then the most recent wins
        self.assertEqual(pick_initial_guess(candidates, STOP_LAT, STOP_LON), f'location:{recent.id}')

    def test_nearest_breaks_a_visit_count_and_recency_tie(self):
        # Given two visited places with the same count and date, 90 m and 40 m away
        self.make_location('Farther', meters_north=90, visits=1, last_visit=datetime(2026, 12, 1, tzinfo=timezone.utc))
        nearer = self.make_location('Nearer', meters_north=40, visits=1, last_visit=datetime(2026, 12, 1, tzinfo=timezone.utc))

        # When the initial guess is computed
        candidates = nearby_candidates(self.user, STOP_LAT, STOP_LON, DEFAULT_RADIUS_M)

        # Then the nearest wins
        self.assertEqual(pick_initial_guess(candidates, STOP_LAT, STOP_LON), f'location:{nearer.id}')

    def test_candidates_carry_both_sources_and_are_sorted_by_distance(self):
        # Given an own place and a local business near the stop
        own = self.make_location('Own Place', meters_north=120, visits=2, last_visit=datetime(2026, 12, 1, tzinfo=timezone.utc))
        own.category = Category.objects.create(user=self.user, name='cafe', display_name='Cafe', icon='☕')
        own.save()
        local = self.make_local_place('Local Place', meters_north=30, category='bakery')

        # When candidates are built
        candidates = nearby_candidates(self.user, STOP_LAT, STOP_LON, DEFAULT_RADIUS_M)

        # Then both sources are there, nearest first, with category, distance and visit count
        self.assertEqual([c['source'] for c in candidates], ['local', 'location'])
        local_row, own_row = candidates
        self.assertEqual(local_row['id'], local.place_id)
        self.assertEqual(local_row['category'], 'bakery')
        self.assertLess(local_row['distance_m'], 40)
        self.assertEqual(local_row['visit_count'], 0)
        self.assertEqual(own_row['id'], str(own.id))
        self.assertEqual(own_row['category'], 'Cafe')
        self.assertEqual(own_row['visit_count'], 2)
        self.assertGreater(own_row['distance_m'], 100)

    def make_dentist(self, meters_north):
        return self.make_local_place(
            'Dentist', meters_north=meters_north, category='Dentist', category_group='Health and Medicine'
        )

    def test_everyday_places_are_listed_after_the_others_and_not_guessed(self):
        # Given a dentist at the stop, a cafe 60 m away and an own place 200 m away
        dentist = self.make_dentist(meters_north=5)
        cafe = self.make_local_place('Cafe', meters_north=60)
        own = self.make_location('Want To Go', meters_north=200)

        # When candidates and the initial guess are computed
        candidates = nearby_candidates(self.user, STOP_LAT, STOP_LON, DEFAULT_RADIUS_M)

        # Then the dentist is still offered, last, and the cafe is the guess
        self.assertEqual(
            [c['key'] for c in candidates],
            [f'local:{cafe.place_id}', f'location:{own.id}', f'local:{dentist.place_id}'],
        )
        self.assertEqual([c['everyday'] for c in candidates], [False, False, True])
        self.assertEqual(pick_initial_guess(candidates, STOP_LAT, STOP_LON), f'local:{cafe.place_id}')

    def test_an_everyday_place_is_guessed_when_nothing_else_is_close(self):
        # Given a dentist at the stop and the nearest cafe 150 m away
        dentist = self.make_dentist(meters_north=5)
        self.make_local_place('Cafe', meters_north=150)

        # When the initial guess is computed
        candidates = nearby_candidates(self.user, STOP_LAT, STOP_LON, DEFAULT_RADIUS_M)

        # Then the dentist is the guess
        self.assertEqual(pick_initial_guess(candidates, STOP_LAT, STOP_LON), f'local:{dentist.place_id}')

    def test_a_visited_everyday_place_is_still_the_guess(self):
        # Given the user's own, visited dentist 40 m away and a cafe 10 m away
        own = self.make_location('My Dentist', meters_north=40, visits=1)
        self.make_local_place('Cafe', meters_north=10)

        # When the initial guess is computed
        candidates = nearby_candidates(self.user, STOP_LAT, STOP_LON, DEFAULT_RADIUS_M)

        # Then their dentist is the guess
        self.assertEqual(pick_initial_guess(candidates, STOP_LAT, STOP_LON), f'location:{own.id}')

    def test_radius_limits_the_candidate_list(self):
        # Given a place ~400 m away
        far = self.make_location('Far Away', meters_north=400, visits=1)
        self.make_local_place('Close', meters_north=20)

        # When the radius is 250 m then 500 m
        narrow = nearby_candidates(self.user, STOP_LAT, STOP_LON, 250)
        wide = nearby_candidates(self.user, STOP_LAT, STOP_LON, 500)

        # Then the far place appears only when widened
        self.assertNotIn(f'location:{far.id}', [c['key'] for c in narrow])
        self.assertIn(f'location:{far.id}', [c['key'] for c in wide])
