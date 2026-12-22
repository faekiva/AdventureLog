"""Given a detected stop, when the user confirms it, then the right Location and Visit exist."""

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from django.contrib.gis.geos import Point
from django.test import TestCase

from adventures.models import LocalPlace, Location, Visit
from integrations.models import DawarichIgnoredSpot, DawarichStop, DawarichIntegration
from integrations.services.dawarich import (
    CHOICE_IGNORE,
    CHOICE_LOCAL,
    CHOICE_LOCATION,
    CHOICE_NEW,
    CHOICE_SKIP,
    TrackPoint,
    confirm_stop,
    list_pending_stops,
    scan_integration,
)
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


class FakeDawarichClient:
    def __init__(self, points):
        self.points = points

    def iter_points(self, **kwargs):
        return iter(self.points)


class ConfirmStopTests(TestCase):
    def setUp(self):
        self.user = CustomUser.objects.create_user(
            username='dawarich-confirm-user', email='confirm@example.com', password='testpassword123'
        )

    def make_stop(self, start=START, end=END, lat=STOP_LAT, lon=STOP_LON):
        return DawarichStop.objects.create(
            user=self.user, start_at=start, end_at=end, latitude=lat, longitude=lon
        )

    def make_location(self, name, lat=STOP_LAT, lon=STOP_LON):
        return Location.objects.create(
            user=self.user, name=name, coordinates=Point(lon, lat, srid=4326)
        )

    def make_local_place(self, place_id='place-1', name='Blue Bottle', meters_north=10, **extra):
        lat, lon = offset(meters_north=meters_north)
        defaults = {
            'name': name,
            'name_normalized': name.lower(),
            'latitude': lat,
            'longitude': lon,
            'address': '123 W Main St',
            'category': 'cafe',
            'category_group': 'Dining and Drinking',
            'layer': 'business',
            'rec_categories': [],
        }
        defaults.update(extra)
        return LocalPlace.objects.create(place_id=place_id, **defaults)

    def test_confirming_an_existing_location_reuses_it_and_adds_a_visit(self):
        # Given an own Location and a pending stop
        location = self.make_location('Home Base')
        stop = self.make_stop()

        # When the stop is confirmed with that location
        result = confirm_stop(self.user, stop, CHOICE_LOCATION, location_id=location.id)

        # Then the visit is on the existing place with the stop's dates and timezone
        self.assertEqual(result.location.id, location.id)
        self.assertEqual(result.stop.status, DawarichStop.CONFIRMED)
        self.assertEqual(Location.objects.filter(user=self.user).count(), 1)
        visit = Visit.objects.get(pk=result.visit.id)
        self.assertEqual(visit.location_id, location.id)
        self.assertEqual(visit.start_date, START)
        self.assertEqual(visit.end_date, END)
        self.assertEqual(visit.timezone, 'America/Chicago')
        self.assertEqual(result.stop.visit_id, visit.id)

    def test_confirming_a_local_place_reuses_an_existing_location_with_the_same_name_nearby(self):
        # Given the user already has this business as a Location 10 m from the dataset row
        lat, lon = offset(meters_north=12)
        existing = self.make_location('Blue Bottle', lat=lat, lon=lon)
        place = self.make_local_place('place-1', 'Blue Bottle', meters_north=10)
        stop = self.make_stop()

        # When the local place choice is confirmed
        result = confirm_stop(self.user, stop, CHOICE_LOCAL, place_id=place.place_id)

        # Then the existing Location is reused
        self.assertEqual(result.location.id, existing.id)
        self.assertFalse(result.location_created)
        self.assertEqual(Location.objects.filter(user=self.user).count(), 1)
        self.assertEqual(Visit.objects.filter(location=existing).count(), 1)

    @patch('adventures.services.quick_add.lookup_reverse_geocode', return_value={})
    def test_confirming_a_local_place_without_an_existing_location_creates_one_via_quick_add(self, _geocode):
        # Given a LocalPlace with an address and category and no matching Location
        place = self.make_local_place('place-2', 'Test Cafe', meters_north=20, address='456 N State St')
        stop = self.make_stop()

        # When the local place choice is confirmed
        result = confirm_stop(self.user, stop, CHOICE_LOCAL, place_id=place.place_id)

        # Then a new Location was created with the dataset's address and category
        self.assertTrue(result.location_created)
        location = Location.objects.get(pk=result.location.id)
        self.assertEqual(location.name, 'Test Cafe')
        self.assertEqual(location.location, '456 N State St')
        self.assertEqual(location.category.display_name, 'cafe')
        self.assertIsNotNone(location.coordinates)
        self.assertEqual(Visit.objects.filter(location=location).count(), 1)

    @patch('adventures.services.quick_add.lookup_reverse_geocode', return_value={})
    def test_confirming_a_new_place_creates_it_at_the_stop_coordinates(self, _geocode):
        # Given a pending stop
        stop = self.make_stop()

        # When the user names a new place there
        result = confirm_stop(self.user, stop, CHOICE_NEW, name='My New Spot')

        # Then the new Location sits at the stop's coordinates
        location = Location.objects.get(pk=result.location.id)
        self.assertEqual(location.name, 'My New Spot')
        self.assertAlmostEqual(location.coordinates.y, STOP_LAT, places=6)
        self.assertAlmostEqual(location.coordinates.x, STOP_LON, places=6)
        self.assertEqual(Visit.objects.filter(location=location).count(), 1)

    def test_skipping_a_stop_creates_nothing_and_hides_it(self):
        # Given a pending stop
        stop = self.make_stop()

        # When the user skips it
        result = confirm_stop(self.user, stop, CHOICE_SKIP)

        # Then no visit exists and the stop is not in the pending queue
        self.assertEqual(result.stop.status, DawarichStop.SKIPPED)
        self.assertEqual(Visit.objects.count(), 0)
        self.assertEqual(list_pending_stops(self.user), [])

    def test_confirming_twice_never_creates_a_second_visit(self):
        # Given a confirmed stop
        location = self.make_location('Once Only')
        stop = self.make_stop()
        first = confirm_stop(self.user, stop, CHOICE_LOCATION, location_id=location.id)

        # When the same confirmation is posted again
        second = confirm_stop(self.user, stop, CHOICE_LOCATION, location_id=location.id)

        # Then the visit is the same and there is only one
        self.assertEqual(Visit.objects.count(), 1)
        self.assertEqual(second.visit.id, first.visit.id)

    def test_ignoring_a_spot_suppresses_later_stops_inside_its_radius(self):
        # Given a stop the user marks as "always ignore this spot"
        stop = self.make_stop()
        confirm_stop(self.user, stop, CHOICE_IGNORE, radius_m=100)

        # When a later stop appears at the same place and another far away
        later = self.make_stop(start=START + timedelta(days=1), end=END + timedelta(days=1))
        far_lat, far_lon = offset(meters_north=500)
        far = self.make_stop(start=START + timedelta(days=2), end=END + timedelta(days=2),
                             lat=far_lat, lon=far_lon)

        # Then only the far stop is shown
        pending_ids = [row['id'] for row in list_pending_stops(self.user)]
        self.assertNotIn(str(later.id), pending_ids)
        self.assertIn(str(far.id), pending_ids)
        self.assertEqual(DawarichIgnoredSpot.objects.filter(user=self.user).count(), 1)

    def test_scanning_the_same_points_again_does_not_add_stops_or_duplicate_visits(self):
        # Given a trace that forms one cluster stop
        points = [
            TrackPoint(START + timedelta(minutes=i * 2), *offset(meters_north=(i % 2) * 15))
            for i in range(8)
        ]
        # The phone moved on afterwards, so the stop is closed and can be queued.
        points.append(TrackPoint(START + timedelta(minutes=35), *offset(meters_north=500)))
        integration = DawarichIntegration.objects.create(
            user=self.user, server_url='https://dawarich.example', api_key='key'
        )
        client = FakeDawarichClient(points)

        # When the integration is scanned twice
        first = scan_integration(integration, client)
        second = scan_integration(integration, client)

        # Then the stop is created once and a re-scan adds nothing
        self.assertEqual(first.new_stops, 1)
        self.assertEqual(second.new_stops, 0)
        self.assertEqual(DawarichStop.objects.filter(user=self.user).count(), 1)
        stop = DawarichStop.objects.get(user=self.user)
        location = self.make_location('Cluster Place')
        confirm_stop(self.user, stop, CHOICE_LOCATION, location_id=location.id)
        third = scan_integration(integration, client)
        self.assertEqual(third.new_stops, 0)
        self.assertEqual(Visit.objects.count(), 1)
        self.assertEqual(list_pending_stops(self.user), [])
