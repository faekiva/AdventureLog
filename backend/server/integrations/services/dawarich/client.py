"""HTTP client for Dawarich's points API.

The client takes its session factory as an argument so tests can inject a fake without
touching the network, and so every call goes through the self-hosted-server guard.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone as dt_timezone

import requests

from core.net import self_hosted_session
from integrations.errors import IntegrationError
from integrations.services import server_urls
from integrations.services.dawarich.stops import TrackPoint

logger = logging.getLogger(__name__)

POINTS_PATH = '/api/v1/points'
DEFAULT_PER_PAGE = 1000
MAX_PER_PAGE = 10000


def _iso(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=dt_timezone.utc)
        return value.astimezone(dt_timezone.utc).isoformat().replace('+00:00', 'Z')
    return str(value)


def normalize_server_url(server_url: str) -> str:
    """The cleaned-up base URL of a Dawarich server, or IntegrationError if it must not be used."""
    return server_urls.normalize_server_url(server_url, 'Dawarich', IntegrationError)


class DawarichClient:
    def __init__(self, server_url: str, api_key: str, *, session_factory=self_hosted_session, timeout: int = 30):
        self.server_url = normalize_server_url(server_url)
        self.api_key = (api_key or '').strip()
        self._session_factory = session_factory
        self.timeout = timeout

    def _headers(self) -> dict:
        if not self.api_key:
            raise IntegrationError('Dawarich API key is required.')
        return {'Authorization': f'Bearer {self.api_key}', 'Accept': 'application/json'}

    def _get(self, path: str, params: dict):
        url = f'{self.server_url}{path}'
        try:
            with self._session_factory() as session:
                response = session.get(url, headers=self._headers(), params=params, timeout=self.timeout)
        except requests.RequestException as exc:
            logger.warning('Dawarich request to %s failed: %s', url, exc)
            raise IntegrationError('Could not connect to Dawarich server.') from exc
        if response.status_code in (401, 403):
            raise IntegrationError('Invalid Dawarich API key.')
        if response.status_code >= 400:
            raise IntegrationError(
                f'Dawarich answered with an error (HTTP {response.status_code}).',
                status_code=response.status_code,
            )
        return response

    def list_points(self, *, start_at=None, end_at=None, per_page: int = DEFAULT_PER_PAGE, page: int = 1,
                    order: str = 'asc') -> list[dict]:
        params = {
            'per_page': max(1, min(int(per_page), MAX_PER_PAGE)),
            'page': page,
            'order': order,
        }
        start = _iso(start_at)
        end = _iso(end_at)
        if start:
            params['start_at'] = start
        if end:
            params['end_at'] = end
        response = self._get(POINTS_PATH, params)
        payload = response.json()
        if isinstance(payload, dict):
            # Newer builds may wrap the list; accept either shape.
            payload = payload.get('points') or payload.get('data') or []
        if not isinstance(payload, list):
            raise IntegrationError('Dawarich returned an unexpected points response.')
        return payload

    def iter_points(self, *, start_at=None, end_at=None, per_page: int = DEFAULT_PER_PAGE, order: str = 'asc'):
        """Yield every point in the window, following Dawarich's pagination."""
        page = 1
        while True:
            rows = self.list_points(
                start_at=start_at, end_at=end_at, per_page=per_page, page=page, order=order
            )
            if not rows:
                return
            for row in rows:
                point = normalize_point(row)
                if point is not None:
                    yield point
            if len(rows) < per_page:
                return
            page += 1
            if page > 10000:
                return


def normalize_point(row: dict) -> TrackPoint | None:
    if not isinstance(row, dict):
        return None
    timestamp = row.get('timestamp')
    try:
        if isinstance(timestamp, str):
            timestamp = float(timestamp)
        timestamp = int(timestamp)
    except (TypeError, ValueError):
        return None
    try:
        latitude = float(row.get('latitude'))
        longitude = float(row.get('longitude'))
    except (TypeError, ValueError):
        return None
    accuracy = row.get('accuracy')
    try:
        accuracy = float(accuracy) if accuracy is not None else None
    except (TypeError, ValueError):
        accuracy = None
    return TrackPoint(
        timestamp=datetime.fromtimestamp(timestamp, tz=dt_timezone.utc),
        latitude=latitude,
        longitude=longitude,
        accuracy=accuracy,
    )


def validate_dawarich_connection(server_url: str, api_key: str, *, client_factory=DawarichClient) -> str:
    """Check the address and key against Dawarich; return the normalized server URL."""
    normalized_url = normalize_server_url(server_url)
    client = client_factory(normalized_url, api_key)
    client.list_points(per_page=1, page=1)
    return normalized_url
