"""Given pending and ignored stops, when the navbar count is asked for, then only reviewable stops count."""

from datetime import datetime, timedelta, timezone

from rest_framework.test import APITestCase

from integrations.models import DawarichIgnoredSpot, DawarichStop
from integrations.services.dawarich import pending_stop_review_count
from users.models import CustomUser

START = datetime(2026, 12, 1, 15, 0, tzinfo=timezone.utc)
LAT = 41.8826
LON = -87.6226


class BadgeCountTests(APITestCase):
    def setUp(self):
        self.user = CustomUser.objects.create_user(
            username='dawarich-badge-user', email='badge@example.com', password='testpassword123'
        )
        self.client.force_authenticate(user=self.user)

    def make_stop(self, offset_minutes=0, lat=LAT, lon=LON, status=DawarichStop.PENDING):
        start = START + timedelta(hours=offset_minutes)
        return DawarichStop.objects.create(
            user=self.user,
            start_at=start,
            end_at=start + timedelta(minutes=30),
            latitude=lat,
            longitude=lon,
            status=status,
        )

    def test_badge_counts_open_stops_outside_ignored_spots_only(self):
        # Given two pending stops, one inside an ignored spot, plus confirmed and skipped stops
        self.make_stop(offset_minutes=0, lat=LAT + 0.01)
        self.make_stop(offset_minutes=1, lat=LAT + 0.01)
        self.make_stop(offset_minutes=2)
        self.make_stop(offset_minutes=5, lat=LAT + 0.01, status=DawarichStop.CONFIRMED)
        self.make_stop(offset_minutes=6, lat=LAT + 0.01, status=DawarichStop.SKIPPED)
        DawarichIgnoredSpot.objects.create(user=self.user, latitude=LAT, longitude=LON, radius_m=100)

        # When the count is computed and the account payload is loaded
        count = pending_stop_review_count(self.user)
        payload = self.client.get('/api/account/').json()

        # Then only the two stops outside the ignored spot count
        self.assertEqual(count, 2)
        self.assertEqual(payload['dawarich_review_count'], 2)
