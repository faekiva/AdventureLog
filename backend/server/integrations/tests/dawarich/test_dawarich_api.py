"""Given the Dawarich integration API, when a user connects and reviews stops, then the responses carry no key."""

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from django.contrib.gis.geos import Point
from rest_framework.test import APITestCase

from adventures.models import Location, Visit
from integrations.models import DawarichIntegration, DawarichStop
from integrations.services.dawarich import TrackPoint
from users.models import CustomUser

START = datetime(2026, 12, 1, 15, 0, tzinfo=timezone.utc)
LAT = 41.8826
LON = -87.6226


class FakeClient:
    instances = []

    def __init__(self, server_url, api_key):
        self.server_url = server_url
        self.api_key = api_key
        FakeClient.instances.append(self)

    def iter_points(self, **kwargs):
        return iter(self.points)


class DawarichApiTests(APITestCase):
    def setUp(self):
        self.user = CustomUser.objects.create_user(
            username='dawarich-api-user', email='dawarich-api@example.com', password='testpassword123'
        )
        self.client.force_authenticate(user=self.user)
        FakeClient.instances = []
        FakeClient.points = []

    @patch('integrations.views.dawarich.validate_dawarich_connection', return_value='https://dawarich.example')
    def test_connecting_stores_the_existing_key_and_never_returns_it(self, validate):
        # When the user connects Dawarich with their API key
        response = self.client.post(
            '/api/integrations/dawarich/',
            {'server_url': 'https://dawarich.example/', 'api_key': 'existing-dawarich-key'},
            format='json',
        )

        # Then the connection is saved and the key is not echoed
        self.assertEqual(response.status_code, 201)
        self.assertNotIn('api_key', response.json())
        self.assertNotIn('existing-dawarich-key', response.content.decode())
        integration = DawarichIntegration.objects.get(user=self.user)
        self.assertEqual(integration.api_key, 'existing-dawarich-key')
        self.assertEqual(integration.server_url, 'https://dawarich.example')
        validate.assert_called_once_with('https://dawarich.example/', 'existing-dawarich-key')

        retrieve = self.client.get('/api/integrations/dawarich/')
        self.assertEqual(retrieve.status_code, 200)
        self.assertNotIn('existing-dawarich-key', retrieve.content.decode())

    def test_connecting_requires_a_key(self):
        response = self.client.post(
            '/api/integrations/dawarich/',
            {'server_url': 'https://dawarich.example', 'api_key': '  '},
            format='json',
        )
        self.assertEqual(response.status_code, 400)

    @patch('integrations.views.dawarich.validate_dawarich_connection', return_value='https://dawarich.example')
    def test_update_without_a_key_keeps_the_saved_key(self, validate):
        DawarichIntegration.objects.create(
            user=self.user, server_url='https://dawarich.example', api_key='saved-key'
        )

        response = self.client.patch(
            '/api/integrations/dawarich/',
            {'server_url': 'https://dawarich.example/'},
            format='json',
        )

        self.assertEqual(response.status_code, 200)
        validate.assert_called_once_with('https://dawarich.example/', 'saved-key')
        self.assertEqual(DawarichIntegration.objects.get(user=self.user).api_key, 'saved-key')

    def test_status_reports_connection(self):
        before = self.client.get('/api/integrations/').json()
        self.assertFalse(before['dawarich']['exists'])

        DawarichIntegration.objects.create(
            user=self.user, server_url='https://dawarich.example', api_key='key'
        )
        after = self.client.get('/api/integrations/').json()
        self.assertTrue(after['dawarich']['exists'])

    @patch('integrations.views.dawarich.DawarichViewSet.client_class', FakeClient)
    def test_stops_endpoint_lists_detected_stops_with_candidates_and_guess(self):
        # Given a connected Dawarich whose points form a stop, and a visited place nearby
        DawarichIntegration.objects.create(
            user=self.user, server_url='https://dawarich.example', api_key='key'
        )
        location = Location.objects.create(
            user=self.user,
            name='Favorite Cafe',
            coordinates=Point(LON + 0.0003, LAT + 0.0003, srid=4326),
        )
        Visit.objects.create(location=location, start_date=datetime(2026, 11, 1, tzinfo=timezone.utc))
        FakeClient.points = [
            TrackPoint(START + timedelta(minutes=i * 2), LAT + (i % 2) * 0.0001, LON)
            for i in range(8)
        ]
        FakeClient.points.append(TrackPoint(START + timedelta(minutes=35), LAT + 0.01, LON))

        # When the user syncs and loads the review queue
        sync_response = self.client.post('/api/integrations/dawarich/sync/', {}, format='json')
        response = self.client.get('/api/integrations/dawarich/stops/')

        # Then the sync queued one stop, with its candidates and the visited place preselected
        self.assertEqual(sync_response.status_code, 200)
        self.assertEqual(sync_response.json()['new_stops'], 1)
        self.assertIsNotNone(sync_response.json()['last_synced_at'])
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(len(data['stops']), 1)
        stop = data['stops'][0]
        self.assertEqual(stop['preselected_key'], f'location:{location.id}')
        self.assertTrue(any(c['key'] == f'location:{location.id}' for c in stop['candidates']))
        self.assertEqual(stop['date'], '2026-12-01')

    @patch('integrations.views.dawarich.DawarichViewSet.client_class', FakeClient)
    def test_confirm_endpoint_creates_a_visit_and_is_idempotent(self):
        # Given a pending stop and an existing Location
        DawarichIntegration.objects.create(
            user=self.user, server_url='https://dawarich.example', api_key='key'
        )
        stop = DawarichStop.objects.create(
            user=self.user, start_at=START, end_at=START + timedelta(minutes=30), latitude=LAT, longitude=LON
        )
        location = Location.objects.create(
            user=self.user, name='Place', coordinates=Point(LON, LAT, srid=4326)
        )
        url = f'/api/integrations/dawarich/stops/{stop.id}/confirm/'

        # When the same choice is confirmed twice
        first = self.client.post(url, {'choice': 'location', 'location_id': str(location.id)}, format='json')
        second = self.client.post(url, {'choice': 'location', 'location_id': str(location.id)}, format='json')

        # Then one visit exists and both answer 200
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(Visit.objects.filter(location=location).count(), 1)
        self.assertEqual(first.json()['visit']['id'], second.json()['visit']['id'])

    def test_candidates_endpoint_widens_and_searches(self):
        # Given a pending stop and a place 400 m away
        stop = DawarichStop.objects.create(
            user=self.user, start_at=START, end_at=START + timedelta(minutes=30), latitude=LAT, longitude=LON
        )
        far = Location.objects.create(
            user=self.user, name='Far Coffee', coordinates=Point(LON + 0.002, LAT + 0.002, srid=4326)
        )

        narrow = self.client.get(f'/api/integrations/dawarich/stops/{stop.id}/candidates/?radius=250').json()
        wide = self.client.get(f'/api/integrations/dawarich/stops/{stop.id}/candidates/?radius=500').json()
        search = self.client.get(f'/api/integrations/dawarich/stops/{stop.id}/candidates/?q=coffee').json()

        self.assertEqual(narrow['candidates'], [])
        self.assertIn(f'location:{far.id}', [c['key'] for c in wide['candidates']])
        self.assertIn(f'location:{far.id}', [c['key'] for c in search['candidates']])
