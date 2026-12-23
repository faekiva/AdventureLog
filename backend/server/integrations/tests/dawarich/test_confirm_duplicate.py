"""Given a stop and a typed name, when a new place would be created, then a near match is offered."""

from datetime import datetime, timedelta, timezone

from django.contrib.gis.geos import Point
from django.test import TestCase

from adventures.models import Location
from integrations.models import DawarichStop
from integrations.services.dawarich import CHOICE_NEW, StopDuplicateError, confirm_stop
from users.models import CustomUser

STOP_LAT = 41.8826
STOP_LON = -87.6226
START = datetime(2026, 12, 1, 15, 0, tzinfo=timezone.utc)
END = START + timedelta(minutes=45)


def offset(meters_north=0.0, meters_east=0.0):
    return (
        STOP_LAT + meters_north / 111320.0,
        STOP_LON + meters_east / (111320.0 * 0.7434),
    )


class NewPlaceDuplicateTests(TestCase):
    def setUp(self):
        self.user = CustomUser.objects.create_user(
            username='dawarich-new-dup-user', email='new-dup@example.com', password='testpassword123'
        )
        self.stop = DawarichStop.objects.create(
            user=self.user, start_at=START, end_at=END, latitude=STOP_LAT, longitude=STOP_LON
        )

    def make_location(self, name, meters_north=0.0, meters_east=0.0):
        lat, lon = offset(meters_north, meters_east)
        return Location.objects.create(
            user=self.user, name=name, coordinates=Point(lon, lat, srid=4326)
        )

    def confirm_new(self, name, **kwargs):
        return confirm_stop(self.user, self.stop, CHOICE_NEW, name=name, **kwargs)

    def test_a_same_named_place_within_150_m_is_offered_instead_of_created(self):
        # Given the user's place with the same name 80 m from the stop
        existing = self.make_location('Millennium Park', meters_north=80)

        # When a new place with that name is confirmed
        with self.assertRaises(StopDuplicateError) as raised:
            self.confirm_new('Millennium Park')

        # Then the existing place is offered and nothing is created
        self.assertEqual(raised.exception.duplicate.location.id, existing.id)
        self.assertEqual(raised.exception.status_code, 409)
        self.assertEqual(Location.objects.filter(user=self.user).count(), 1)

    def test_a_similarly_named_place_within_150_m_is_offered(self):
        # Given a place whose name is close but not identical
        existing = self.make_location('Millennium Park Pavilion', meters_north=30)

        with self.assertRaises(StopDuplicateError) as raised:
            self.confirm_new('Millennium Park')

        self.assertEqual(raised.exception.duplicate.location.id, existing.id)

    def test_a_differently_named_place_within_150_m_is_not_a_duplicate(self):
        # Given a different business on the same block: two places share a block,
        # so near alone is not enough — the name has to agree too.
        self.make_location('Chicago Athletic Club', meters_north=40)

        result = self.confirm_new('Millennium Park')

        self.assertTrue(result.location_created)
        self.assertEqual(Location.objects.filter(user=self.user).count(), 2)

    def test_a_same_named_place_far_away_is_not_a_duplicate(self):
        # Given the same name 2 km from the stop: another branch, not this place.
        self.make_location('Millennium Park', meters_north=2000)

        result = self.confirm_new('Millennium Park')

        self.assertTrue(result.location_created)

    def test_create_anyway_creates_the_place_despite_the_match(self):
        # Given a near same-named place
        self.make_location('Millennium Park', meters_north=50)

        # When the user says to create anyway
        result = self.confirm_new('Millennium Park', create_anyway=True)

        # Then the new place is created
        self.assertTrue(result.location_created)
        self.assertEqual(Location.objects.filter(user=self.user).count(), 2)

    def test_no_owned_places_means_no_duplicate(self):
        result = self.confirm_new('Millennium Park')

        self.assertTrue(result.location_created)
