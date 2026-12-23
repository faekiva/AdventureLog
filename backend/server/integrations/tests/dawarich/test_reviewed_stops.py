"""Given a stop the user already reviewed, when a rescan detects a shifted window, then it does not come back."""

from datetime import datetime, timedelta, timezone

from django.contrib.gis.geos import Point
from django.test import TestCase

from adventures.models import Location, Visit
from integrations.models import DawarichIntegration, DawarichStop
from integrations.services.dawarich import (
    CHOICE_IGNORE,
    CHOICE_LOCATION,
    CHOICE_SKIP,
    TrackPoint,
    confirm_stop,
    pending_stop_review_count,
    scan_integration,
)
from users.models import CustomUser

START = datetime(2026, 12, 1, 15, 0, tzinfo=timezone.utc)
LAT = 41.8826
LON = -87.6226


def offset(meters_north=0.0):
    return LAT + meters_north / 111320.0, LON


class FakeDawarichClient:
    def __init__(self, points):
        self.points = points

    def iter_points(self, **kwargs):
        return iter(self.points)


def trace(cluster_start_minutes, cluster_count=8):
    """A 14-minute cluster at the place, then a reading 500 m away that closes it."""
    points = [
        TrackPoint(
            START + timedelta(minutes=cluster_start_minutes + i * 2),
            *offset((i % 2) * 15),
        )
        for i in range(cluster_count)
    ]
    points.append(
        TrackPoint(
            START + timedelta(minutes=cluster_start_minutes + 40),
            *offset(500),
        )
    )
    return points


class ReviewedStopTests(TestCase):
    def setUp(self):
        self.user = CustomUser.objects.create_user(
            username='rescan-user', email='rescan@example.com', password='testpassword123'
        )
        self.location = Location.objects.create(
            user=self.user, name='Cafe', coordinates=Point(LON, LAT, srid=4326)
        )

    def make_integration(self):
        return DawarichIntegration.objects.create(
            user=self.user, server_url='https://dawarich.example', api_key='key'
        )

    def test_a_shifted_stop_window_does_not_duplicate_a_pending_stop(self):
        # Given one scan queued a pending stop
        integration = self.make_integration()
        scan_integration(integration, FakeDawarichClient(trace(0)))
        first = DawarichStop.objects.get(user=self.user)
        self.assertEqual(first.status, DawarichStop.PENDING)

        # When a later scan detects the same presence with a shifted window
        second = scan_integration(self.make_integration(), FakeDawarichClient(trace(3)))

        # Then nothing new is queued
        self.assertEqual(second.new_stops, 0)
        self.assertEqual(DawarichStop.objects.filter(user=self.user).count(), 1)
        self.assertEqual(pending_stop_review_count(self.user), 1)

    def test_reviewed_stops_do_not_return_on_a_rescan(self):
        for choice in (CHOICE_LOCATION, CHOICE_SKIP, CHOICE_IGNORE):
            with self.subTest(choice=choice):
                DawarichStop.objects.filter(user=self.user).delete()
                Visit.objects.filter(location=self.location).delete()
                integration = self.make_integration()
                scan_integration(integration, FakeDawarichClient(trace(0)))
                stop = DawarichStop.objects.get(user=self.user)
                if choice == CHOICE_LOCATION:
                    confirm_stop(self.user, stop, CHOICE_LOCATION, location_id=self.location.id)
                elif choice == CHOICE_SKIP:
                    confirm_stop(self.user, stop, CHOICE_SKIP)
                else:
                    confirm_stop(self.user, stop, CHOICE_IGNORE, radius_m=100)

                # When a full rescan (cursor reset) detects a slightly shifted window
                rescan = scan_integration(self.make_integration(), FakeDawarichClient(trace(3)))

                # Then the reviewed stop does not come back as a new pending stop
                self.assertEqual(rescan.new_stops, 0)
                self.assertEqual(DawarichStop.objects.filter(user=self.user).count(), 1)
                self.assertEqual(pending_stop_review_count(self.user), 0)
                if choice == CHOICE_LOCATION:
                    self.assertEqual(Visit.objects.filter(location=self.location).count(), 1)
                else:
                    self.assertEqual(Visit.objects.filter(location=self.location).count(), 0)
