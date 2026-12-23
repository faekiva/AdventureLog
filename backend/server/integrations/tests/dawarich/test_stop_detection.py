"""Given raw Dawarich points, when stops are detected, then clusters and gaps become stops."""

from datetime import datetime, timedelta, timezone

from django.test import SimpleTestCase

from integrations.services.dawarich.stops import TrackPoint, detect_stops, distance_m

BASE = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
LAT = 41.8826
LON = -87.6226


def offset(lat=LAT, lon=LON, meters_north=0.0, meters_east=0.0):
    return lat + meters_north / 111320.0, lon + meters_east / (111320.0 * 0.7434)


def point(minutes, meters_north=0.0, meters_east=0.0, accuracy=None):
    lat, lon = offset(meters_north=meters_north, meters_east=meters_east)
    return TrackPoint(BASE + timedelta(minutes=minutes), lat, lon, accuracy)


class StopDetectionTests(SimpleTestCase):
    def test_a_cluster_of_points_at_one_place_for_ten_minutes_is_a_stop(self):
        # Given points jittering within 20 m of a place every 2 minutes for 14 minutes
        points = [point(i * 2, meters_north=(i % 3 - 1) * 12, meters_east=(i % 2) * 15) for i in range(8)]

        # When stops are detected
        stops = detect_stops(points)

        # Then one stop spans the cluster
        self.assertEqual(len(stops), 1)
        self.assertEqual(stops[0].start_at, points[0].timestamp)
        self.assertEqual(stops[0].end_at, points[-1].timestamp)
        self.assertLess(distance_m(stops[0].latitude, stops[0].longitude, LAT, LON), 30)

    def test_a_long_gap_between_nearby_points_is_a_stop(self):
        # Given two points 45 minutes apart, 40 m from each other
        points = [
            point(0),
            TrackPoint(BASE + timedelta(minutes=45), *offset(meters_north=40)),
        ]

        # When stops are detected
        stops = detect_stops(points)

        # Then the silence is one stop spanning the gap
        self.assertEqual(len(stops), 1)
        self.assertEqual(stops[0].start_at, points[0].timestamp)
        self.assertEqual(stops[0].end_at, points[1].timestamp)
        self.assertEqual(stops[0].duration_s, 45 * 60)

    def test_gps_jitter_inside_a_cluster_is_one_stop_not_several(self):
        # Given a 20-minute cluster with a single 300 m jitter spike in the middle
        points = [point(i * 2, meters_north=(i % 2) * 25, meters_east=(i % 2) * -20) for i in range(11)]
        points[5] = point(10, meters_north=300)

        # When stops are detected
        stops = detect_stops(points)

        # Then the whole visit is one stop at the real place
        self.assertEqual(len(stops), 1)
        self.assertEqual(stops[0].start_at, BASE)
        self.assertEqual(stops[0].end_at, BASE + timedelta(minutes=20))
        self.assertLess(abs(stops[0].latitude - LAT) * 111320, 40)

    def test_a_moving_trace_yields_no_stop(self):
        # Given points every 2 minutes moving 400 m north each time
        points = [point(i * 2, meters_north=i * 400) for i in range(20)]

        # When stops are detected
        stops = detect_stops(points)

        # Then there is no stop
        self.assertEqual(stops, [])

    def test_a_cluster_followed_by_silence_is_merged_into_one_stop(self):
        # Given a parked cluster then a 30-minute gap ending at the same place
        points = [point(i * 2) for i in range(6)]
        points.append(TrackPoint(BASE + timedelta(minutes=70), *offset(meters_north=20)))

        # When stops are detected
        stops = detect_stops(points)

        # Then one stop covers arrival through departure
        self.assertEqual(len(stops), 1)
        self.assertEqual(stops[0].start_at, BASE)
        self.assertEqual(stops[0].end_at, BASE + timedelta(minutes=70))

    def test_a_short_cluster_is_not_a_stop(self):
        # Given three points only 4 minutes apart
        points = [point(i * 2) for i in range(3)]

        # When stops are detected
        stops = detect_stops(points)

        # Then nothing is reported
        self.assertEqual(stops, [])

    def test_a_noisy_indoor_day_in_a_large_building_is_one_stop(self):
        # Given a day of fixes jittering up to 120 m around one building, each reporting
        # ~120 m accuracy (a phone indoors)
        points = [
            point(
                i * 30,
                meters_north=((i * 7) % 3 - 1) * 120,
                meters_east=((i * 5) % 3 - 1) * 120,
                accuracy=120.0,
            )
            for i in range(17)
        ]

        # When stops are detected
        stops = detect_stops(points)

        # Then the whole indoor day is one stop, not fragments
        self.assertEqual(len(stops), 1)
        self.assertEqual(stops[0].start_at, BASE)
        self.assertEqual(stops[0].end_at, BASE + timedelta(minutes=480))
        self.assertLess(distance_m(stops[0].latitude, stops[0].longitude, LAT, LON), 60)

    def test_two_noisy_readings_a_long_gap_apart_are_one_stop(self):
        # Given an arrival and a departure reading 7 hours apart, 160 m apart because
        # both are ~60 m off inside a building
        points = [
            point(0, meters_north=-80, accuracy=60.0),
            point(420, meters_north=80, accuracy=60.0),
        ]

        # When stops are detected
        stops = detect_stops(points)

        # Then the silence is one stop spanning arrival to departure
        self.assertEqual(len(stops), 1)
        self.assertEqual(stops[0].start_at, BASE)
        self.assertEqual(stops[0].end_at, BASE + timedelta(minutes=420))

    def test_two_ordinary_nearby_stops_stay_separate(self):
        # Given a 30-minute stop at a cafe and, after a 20-minute gap, another
        # 30-minute stop 150 m away, both with ordinary accurate fixes
        cafe = [point(i * 5, meters_north=(i % 2) * 10, accuracy=10.0) for i in range(7)]
        shop = [
            point(50 + i * 5, meters_north=150 + (i % 2) * 10, accuracy=10.0)
            for i in range(7)
        ]

        # When stops are detected
        stops = detect_stops(cafe + shop)

        # Then the two nearby places remain two stops
        self.assertEqual(len(stops), 2)
        self.assertEqual(stops[0].end_at, BASE + timedelta(minutes=30))
        self.assertEqual(stops[1].start_at, BASE + timedelta(minutes=50))
