"""Given connected Dawarich accounts, when the hourly sync runs, then only new closed stops are queued."""

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from django.test import TestCase

from integrations.errors import IntegrationError
from integrations.models import DawarichIntegration, DawarichStop
from integrations.services.dawarich import (
    SCAN_OVERLAP,
    TrackPoint,
    pending_stop_review_count,
    sync_connected_integrations,
)
from users.models import CustomUser

START = datetime(2026, 12, 1, 15, 0, tzinfo=timezone.utc)
LAT = 41.8826
LON = -87.6226


def offset(meters_north=0.0):
    return LAT + meters_north / 111320.0, LON


def cluster(start=START, count=8, meters_north=0.0):
    return [
        TrackPoint(start + timedelta(minutes=i * 2), *offset(meters_north + (i % 2) * 15))
        for i in range(count)
    ]


class FakeSyncClient:
    instances = []
    points_by_url = {}
    fail_urls = set()

    def __init__(self, server_url, api_key):
        self.server_url = server_url
        self.api_key = api_key
        self.calls = []
        FakeSyncClient.instances.append(self)

    def iter_points(self, **kwargs):
        self.calls.append(kwargs)
        if self.server_url in FakeSyncClient.fail_urls:
            raise IntegrationError('Could not connect to Dawarich server.')
        return iter(FakeSyncClient.points_by_url.get(self.server_url, []))


class SyncJobTests(TestCase):
    def setUp(self):
        FakeSyncClient.instances = []
        FakeSyncClient.points_by_url = {}
        FakeSyncClient.fail_urls = set()
        self.user = CustomUser.objects.create_user(
            username='dawarich-sync-user', email='sync@example.com', password='testpassword123'
        )
        self.other = CustomUser.objects.create_user(
            username='dawarich-other-user', email='other@example.com', password='testpassword123'
        )

    def make_integration(self, user=None, url='http://127.0.0.1:3000', cursor=None):
        return DawarichIntegration.objects.create(
            user=user or self.user,
            server_url=url,
            api_key='key',
            last_scanned_point_at=cursor,
        )

    def test_periodic_sync_only_calls_connected_users_and_records_success(self):
        # Given one user with a Dawarich connection and one without
        self.make_integration(self.user)
        FakeSyncClient.points_by_url['http://127.0.0.1:3000'] = []

        # When the hourly sync runs
        totals = sync_connected_integrations(client_factory=FakeSyncClient)

        # Then only the connected account was synced and its last-sync time recorded
        self.assertEqual(totals['integrations'], 1)
        self.assertEqual(totals['synced'], 1)
        self.assertEqual(len(FakeSyncClient.instances), 1)
        self.assertEqual(FakeSyncClient.instances[0].server_url, 'http://127.0.0.1:3000')
        integration = DawarichIntegration.objects.get(user=self.user)
        self.assertIsNotNone(integration.last_synced_at)
        self.assertEqual(integration.last_sync_error, '')

    def test_sync_failure_is_recorded_per_account(self):
        # Given a connected account whose Dawarich is unreachable
        integration = self.make_integration(self.user)
        FakeSyncClient.fail_urls.add('http://127.0.0.1:3000')

        # When the hourly sync runs
        totals = sync_connected_integrations(client_factory=FakeSyncClient)

        # Then the failure is stored and the run continues
        self.assertEqual(totals['failed'], 1)
        integration.refresh_from_db()
        self.assertEqual(integration.last_sync_error, 'Could not connect to Dawarich server.')
        self.assertIsNone(integration.last_synced_at)

    def test_sync_fetches_only_new_points_and_queues_only_closed_stops(self):
        # Given an integration last scanned at START, and new points that form a closed stop
        self.make_integration(cursor=START)
        FakeSyncClient.points_by_url['http://127.0.0.1:3000'] = cluster(start=START + timedelta(minutes=15)) + [
            TrackPoint(START + timedelta(minutes=60), *offset(500))
        ]

        # When the hourly sync runs
        totals = sync_connected_integrations(client_factory=FakeSyncClient)

        # Then it asked for points from the overlap around the cursor and queued one stop
        self.assertEqual(FakeSyncClient.instances[0].calls[0]['start_at'], START - SCAN_OVERLAP)
        self.assertEqual(totals['new_stops'], 1)
        self.assertEqual(DawarichStop.objects.filter(user=self.user, status=DawarichStop.PENDING).count(), 1)

    def test_an_open_stop_is_held_then_queued_once_the_phone_moves_away(self):
        # Given a cluster at the latest points with nothing after it: the user may still be there
        integration = self.make_integration(cursor=START)
        FakeSyncClient.points_by_url['http://127.0.0.1:3000'] = cluster(start=START + timedelta(minutes=10))

        # When the sync runs
        first = sync_connected_integrations(client_factory=FakeSyncClient)

        # Then nothing is queued and the cursor is held at the open stop
        self.assertEqual(first['new_stops'], 0)
        self.assertEqual(pending_stop_review_count(self.user), 0)
        integration.refresh_from_db()
        self.assertEqual(integration.last_scanned_point_at, START)

        # When the next sync sees the phone has moved away
        FakeSyncClient.points_by_url['http://127.0.0.1:3000'] = cluster(start=START + timedelta(minutes=10)) + [
            TrackPoint(START + timedelta(minutes=45), *offset(500))
        ]
        second = sync_connected_integrations(client_factory=FakeSyncClient)

        # Then the now-closed stop is queued
        self.assertEqual(second['new_stops'], 1)
        self.assertEqual(pending_stop_review_count(self.user), 1)
        integration.refresh_from_db()
        self.assertEqual(integration.last_scanned_point_at, START + timedelta(minutes=45))

    @patch('integrations.services.dawarich.sync_connected_integrations')
    def test_the_periodic_task_runs_the_sync(self, sync_mock):
        # Given the hourly periodic task body
        sync_mock.return_value = {'integrations': 0, 'synced': 0, 'failed': 0, 'new_stops': 0}
        from jobs.tasks import sync_dawarich

        # When Procrastinate invokes it
        sync_dawarich(None)

        # Then it calls the sync service
        sync_mock.assert_called_once()
