"""Given a place marked as a daily place, when Dawarich is scanned, then its days become one automatic visit."""

from datetime import datetime, timedelta, timezone

from django.contrib.gis.geos import Point
from django.test import TestCase

from adventures.models import Location, Visit
from integrations.models import DawarichIntegration, DawarichStop
from integrations.services.dawarich import (
    TrackPoint,
    pending_stop_review_count,
    scan_integration,
)
from users.models import CustomUser

BASE = datetime(2026, 12, 1, 15, 0, tzinfo=timezone.utc)  # 09:00 in Chicago
LAT = 41.8826
LON = -87.6226
NEXT_DAY = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)


def offset(meters_north=0.0, meters_east=0.0):
    return (
        LAT + meters_north / 111320.0,
        LON + meters_east / (111320.0 * 0.7434),
    )


def at_place(minutes, meters_north=0.0, meters_east=0.0, accuracy=20.0):
    lat, lon = offset(meters_north, meters_east)
    return TrackPoint(BASE + timedelta(minutes=minutes), lat, lon, accuracy)


def away(minutes, meters_north=1500.0, accuracy=20.0):
    lat, lon = offset(meters_north=meters_north)
    return TrackPoint(BASE + timedelta(minutes=minutes), lat, lon, accuracy)


class FakeDawarichClient:
    def __init__(self, points):
        self.points = points

    def iter_points(self, **kwargs):
        return iter(self.points)


class DailyPlaceTests(TestCase):
    def setUp(self):
        self.user = CustomUser.objects.create_user(
            username='daily-place-user', email='daily@example.com', password='testpassword123'
        )
        self.place = Location.objects.create(
            user=self.user,
            name='Large Building',
            coordinates=Point(LON, LAT, srid=4326),
            is_daily_place=True,
        )
        self.integration = DawarichIntegration.objects.create(
            user=self.user, server_url='https://dawarich.example', api_key='key'
        )

    def scan(self, points, now=NEXT_DAY):
        return scan_integration(self.integration, FakeDawarichClient(points), now=now)

    def test_a_noisy_indoor_day_at_a_daily_place_is_one_automatic_visit(self):
        # Given a workday of noisy indoor fixes spread 150 m around the place
        points = [
            at_place(
                i * 30,
                meters_north=((i * 7) % 3 - 1) * 100,
                meters_east=((i * 5) % 3 - 1) * 100,
                accuracy=100.0,
            )
            for i in range(17)
        ]

        # When the integration is scanned after the day is over
        result = self.scan(points)

        # Then there is one automatic visit for the whole day and nothing to review
        self.assertEqual(result.new_visits, 1)
        self.assertEqual(result.new_stops, 0)
        self.assertEqual(Visit.objects.filter(location=self.place).count(), 1)
        visit = Visit.objects.get(location=self.place)
        self.assertEqual(visit.start_date, BASE)
        self.assertEqual(visit.end_date, BASE + timedelta(minutes=480))
        self.assertEqual(visit.timezone, 'America/Chicago')
        self.assertEqual(pending_stop_review_count(self.user), 0)
        auto = DawarichStop.objects.get(user=self.user)
        self.assertEqual(auto.status, DawarichStop.CONFIRMED)
        self.assertEqual(auto.location_id, self.place.id)
        self.assertEqual(auto.visit_id, visit.id)
        self.assertEqual(auto.daily_date.isoformat(), '2026-12-01')

        # And scanning the same points again creates nothing new
        second = self.scan(points)
        self.assertEqual(second.new_visits, 0)
        self.assertEqual(Visit.objects.filter(location=self.place).count(), 1)

    def test_a_sparse_arrival_and_departure_day_is_one_visit(self):
        # Given only an arrival reading and a departure reading 8 hours apart
        points = [
            at_place(0, meters_north=100, accuracy=80.0),
            at_place(480, meters_north=-100, accuracy=80.0),
        ]

        # When the day is scanned after it ended
        result = self.scan(points)

        # Then the two readings make one visit from arrival to departure
        self.assertEqual(result.new_visits, 1)
        visit = Visit.objects.get(location=self.place)
        self.assertEqual(visit.start_date, BASE)
        self.assertEqual(visit.end_date, BASE + timedelta(minutes=480))
        self.assertEqual(pending_stop_review_count(self.user), 0)

    def test_a_silent_day_ends_at_the_first_reading_after_the_silence(self):
        # Given a short arrival cluster at the place, then silence until a reading far
        # away at 17:00 (the phone was quiet while parked inside the building)
        points = [at_place(0), at_place(2), at_place(4), away(480, meters_north=900)]

        # When the day is scanned
        result = self.scan(points)

        # Then the visit runs from arrival to that departure reading, not 4 minutes
        self.assertEqual(result.new_visits, 1)
        visit = Visit.objects.get(location=self.place)
        self.assertEqual(visit.start_date, BASE)
        self.assertEqual(visit.end_date, BASE + timedelta(minutes=480))

    def test_a_lunch_trip_away_does_not_split_the_day_and_elsewhere_still_reviews(self):
        # Given morning presence, a 30-minute lunch stop 1.5 km away, then afternoon presence
        points = (
            [at_place(0), at_place(120)]
            + [away(180 + i * 10, meters_north=1500) for i in range(4)]
            + [at_place(300), at_place(480)]
        )

        # When the day is scanned
        result = self.scan(points)

        # Then the place's whole day is one visit
        self.assertEqual(result.new_visits, 1)
        visit = Visit.objects.get(location=self.place)
        self.assertEqual(visit.start_date, BASE)
        self.assertEqual(visit.end_date, BASE + timedelta(minutes=480))

        # And the lunch stop elsewhere still comes up for review
        self.assertEqual(pending_stop_review_count(self.user), 1)
        pending = DawarichStop.objects.get(user=self.user, status=DawarichStop.PENDING)
        self.assertGreater(pending.latitude, LAT + 1000 / 111320.0)

        # And a second scan neither duplicates the visit nor re-queues the lunch stop
        second = self.scan(points)
        self.assertEqual(second.new_visits, 0)
        self.assertEqual(second.new_stops, 0)
        self.assertEqual(pending_stop_review_count(self.user), 1)
        self.assertEqual(Visit.objects.filter(location=self.place).count(), 1)

    def test_a_brief_pass_by_makes_no_visit(self):
        # Given three readings over three minutes while passing the place
        points = [at_place(0), at_place(2), at_place(3), away(10, meters_north=1000)]

        # When the day is scanned after it ended
        result = self.scan(points)

        # Then there is no visit and nothing queued
        self.assertEqual(result.new_visits, 0)
        self.assertEqual(result.new_stops, 0)
        self.assertEqual(Visit.objects.count(), 0)
        self.assertEqual(DawarichStop.objects.count(), 0)

    def test_two_brief_passes_on_one_day_make_no_visit(self):
        # Given two short passes of the place an hour apart, with readings away in between
        points = [
            at_place(0),
            at_place(1),
            away(30, meters_north=1500),
            at_place(70),
            at_place(71),
            away(100, meters_north=1500),
        ]

        # When the day is scanned
        result = self.scan(points)

        # Then neither pass is long enough to make a visit
        self.assertEqual(result.new_visits, 0)
        self.assertEqual(Visit.objects.count(), 0)

    def test_a_single_reading_day_makes_no_visit(self):
        # Given one reading at the place on a day
        points = [at_place(0), away(480, meters_north=1500)]

        # When the day is scanned
        result = self.scan(points)

        # Then it is too thin to be a visit
        self.assertEqual(result.new_visits, 0)
        self.assertEqual(Visit.objects.count(), 0)

    def test_a_day_in_progress_is_not_closed_early_and_is_created_once_when_it_ends(self):
        # Given a day with presence so far, and it is still that local day
        points = [at_place(0), at_place(180), at_place(360)]
        in_progress = datetime(2026, 12, 1, 22, 0, tzinfo=timezone.utc)  # 16:00 in Chicago

        # When the scan runs during the day
        first = self.scan(points, now=in_progress)

        # Then no visit is created and the cursor is held at the start of the day's presence
        self.assertEqual(first.new_visits, 0)
        self.assertEqual(Visit.objects.count(), 0)
        self.integration.refresh_from_db()
        self.assertEqual(self.integration.last_scanned_point_at, BASE)

        # When the scan runs again later that day with more presence
        points = points + [at_place(450)]
        second = self.scan(points, now=datetime(2026, 12, 1, 23, 30, tzinfo=timezone.utc))
        self.assertEqual(second.new_visits, 0)
        self.assertEqual(Visit.objects.count(), 0)
        self.integration.refresh_from_db()
        self.assertEqual(self.integration.last_scanned_point_at, BASE)

        # When the next day's scan sees the day is over
        third = self.scan(points, now=NEXT_DAY)

        # Then one visit is created spanning arrival to the last reading
        self.assertEqual(third.new_visits, 1)
        self.assertEqual(Visit.objects.filter(location=self.place).count(), 1)
        visit = Visit.objects.get(location=self.place)
        self.assertEqual(visit.start_date, BASE)
        self.assertEqual(visit.end_date, BASE + timedelta(minutes=450))

        # And scanning again does not create a second visit
        fourth = self.scan(points, now=NEXT_DAY)
        self.assertEqual(fourth.new_visits, 0)
        self.assertEqual(Visit.objects.filter(location=self.place).count(), 1)

    def test_a_place_not_marked_as_a_daily_place_still_goes_to_review(self):
        # Given a place that is not marked as a daily place
        Location.objects.filter(pk=self.place.pk).update(is_daily_place=False)
        points = [
            at_place(0, meters_north=100, accuracy=80.0),
            at_place(480, meters_north=-100, accuracy=80.0),
            away(500, meters_north=1500),
        ]

        # When the day is scanned
        result = self.scan(points)

        # Then no automatic visit is created and the detected stop waits for review
        self.assertEqual(result.new_visits, 0)
        self.assertEqual(Visit.objects.count(), 0)
        self.assertEqual(pending_stop_review_count(self.user), 1)
