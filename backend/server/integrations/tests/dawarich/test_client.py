"""Given a Dawarich client, when it talks to the points API, then requests are shaped correctly."""

from unittest.mock import MagicMock

import requests
from django.test import SimpleTestCase

from integrations.errors import IntegrationError
from integrations.services.dawarich.client import (
    DawarichClient,
    normalize_point,
    validate_dawarich_connection,
)


class FakeResponse:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.responses.pop(0)


class FakeClient:
    instances = []

    def __init__(self, server_url, api_key):
        self.server_url = server_url
        self.api_key = api_key
        self.calls = []
        FakeClient.instances.append(self)

    def list_points(self, **kwargs):
        self.calls.append(kwargs)
        return [{'id': 1}]


class DawarichClientTests(SimpleTestCase):
    def test_points_request_uses_bearer_key_and_window_params(self):
        # Given a Dawarich that answers a short page of points
        session = FakeSession([FakeResponse(200, [
            {'timestamp': 1796254329, 'latitude': '41.9', 'longitude': '-87.6'},
        ])])
        client = DawarichClient('http://127.0.0.1:3000', 'secret-key', session_factory=lambda: session)

        # When points are iterated
        points = list(client.iter_points(per_page=2))

        # Then the key is a Bearer token and the window params are sent
        url, kwargs = session.calls[0]
        self.assertEqual(url, 'http://127.0.0.1:3000/api/v1/points')
        self.assertEqual(kwargs['headers']['Authorization'], 'Bearer secret-key')
        self.assertEqual(kwargs['params']['per_page'], 2)
        self.assertEqual(kwargs['params']['page'], 1)
        self.assertEqual(kwargs['params']['order'], 'asc')
        self.assertEqual(len(points), 1)
        self.assertEqual(points[0].latitude, 41.9)

    def test_iter_points_follows_pagination(self):
        # Given a full first page and a short second page
        session = FakeSession([
            FakeResponse(200, [
                {'timestamp': 1, 'latitude': 41.9, 'longitude': -87.6},
                {'timestamp': 2, 'latitude': 41.9, 'longitude': -87.6},
            ]),
            FakeResponse(200, [{'timestamp': 3, 'latitude': 41.9, 'longitude': -87.6}]),
        ])
        client = DawarichClient('http://127.0.0.1:3000', 'secret-key', session_factory=lambda: session)

        # When points are iterated with two per page
        points = list(client.iter_points(per_page=2))

        # Then both pages were read
        self.assertEqual(len(points), 3)
        self.assertEqual([call[1]['params']['page'] for call in session.calls], [1, 2])

    def test_an_invalid_key_is_reported_as_an_integration_error(self):
        # Given Dawarich answers 401
        session = FakeSession([FakeResponse(401, {'error': 'unauthorized'})])
        client = DawarichClient('http://127.0.0.1:3000', 'bad-key', session_factory=lambda: session)

        # When points are requested
        with self.assertRaises(IntegrationError) as ctx:
            client.list_points(per_page=1)

        # Then the message tells the user the key is wrong
        self.assertEqual(ctx.exception.user_message, 'Invalid Dawarich API key.')

    def test_network_failures_are_reported_as_a_connection_error(self):
        # Given the session raises a transport error
        def failing_get(url, **kwargs):
            raise requests.ConnectionError('down')

        session = MagicMock()
        session.__enter__.return_value = session
        session.get.side_effect = failing_get
        client = DawarichClient('http://127.0.0.1:3000', 'key', session_factory=lambda: session)

        # When points are requested
        with self.assertRaises(IntegrationError) as ctx:
            client.list_points(per_page=1)

        # Then the user sees a connection error
        self.assertEqual(ctx.exception.user_message, 'Could not connect to Dawarich server.')

    def test_validate_uses_the_injected_client_factory(self):
        # Given an injected fake client
        FakeClient.instances = []

        # When a connection is validated
        url = validate_dawarich_connection('http://127.0.0.1:3000/', 'key', client_factory=FakeClient)

        # Then the URL is normalized and the fake was called with the key
        self.assertEqual(url, 'http://127.0.0.1:3000')
        self.assertEqual(FakeClient.instances[0].api_key, 'key')
        self.assertEqual(FakeClient.instances[0].calls, [{'per_page': 1, 'page': 1}])

    def test_normalize_point_reads_dawarich_string_coordinates(self):
        point = normalize_point({'timestamp': 1796254329, 'latitude': '41.8817', 'longitude': '-87.6217', 'accuracy': 9})
        self.assertAlmostEqual(point.latitude, 41.8817)
        self.assertAlmostEqual(point.longitude, -87.6217)
        self.assertEqual(point.accuracy, 9.0)
