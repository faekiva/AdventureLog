"""Read Dawarich points, detect stops, remember them, and list the pending queue."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import timedelta, timezone as dt_timezone
from zoneinfo import ZoneInfo

from django.utils import timezone as dj_timezone

from integrations.errors import IntegrationError
from integrations.models import DawarichIgnoredSpot, DawarichIntegration, DawarichStop
from integrations.services.dawarich.client import DawarichClient
from integrations.services.dawarich.places import (
    DEFAULT_RADIUS_M,
    candidates_response,
    clamp_radius,
    pick_initial_guess,
    nearby_candidates,
)
from integrations.services.dawarich.stops import detect_stops, distance_m

logger = logging.getLogger(__name__)

SCAN_OVERLAP = timedelta(hours=48)
DISPLAY_TIMEZONE = 'America/Chicago'
# A stop is closed once a later point is this far from it: the phone has moved on.
STOP_CLOSED_RADIUS_M = 100.0


@dataclass
class ScanResult:
    scanned_points: int
    new_stops: int


@dataclass
class SyncResult:
    scanned_points: int = 0
    new_stops: int = 0
    error: str = ''


def _point_is_ignored(lat: float, lon: float, ignored_spots) -> bool:
    for spot in ignored_spots:
        if distance_m(lat, lon, spot.latitude, spot.longitude) <= spot.radius_m:
            return True
    return False


def ignored_spots_for(user):
    return list(DawarichIgnoredSpot.objects.filter(user=user))


def is_point_ignored(user, lat: float, lon: float) -> bool:
    return _point_is_ignored(lat, lon, ignored_spots_for(user))


def is_stop_closed(stop, points, *, move_away_radius_m: float = STOP_CLOSED_RADIUS_M) -> bool:
    """True once a point after the stop has moved away from where the stop was."""
    for point in points:
        if point.timestamp <= stop.end_at:
            continue
        if distance_m(stop.latitude, stop.longitude, point.latitude, point.longitude) > move_away_radius_m:
            return True
    return False


def scan_integration(integration, client) -> ScanResult:
    start_at = None
    if integration.last_scanned_point_at:
        start_at = integration.last_scanned_point_at - SCAN_OVERLAP
    points = list(client.iter_points(start_at=start_at))
    detected = detect_stops(points)
    closed = [stop for stop in detected if is_stop_closed(stop, points)]
    open_stops = [stop for stop in detected if not is_stop_closed(stop, points)]

    new_stops = 0
    for stop in closed:
        _, created = DawarichStop.objects.get_or_create(
            user_id=integration.user_id,
            start_at=stop.start_at,
            end_at=stop.end_at,
            defaults={'latitude': stop.latitude, 'longitude': stop.longitude},
        )
        if created:
            new_stops += 1

    # Hold the cursor at the earliest open stop until it closes, so the next scan sees it
    # again with its full extent. Otherwise advance to the newest point read.
    cursor = integration.last_scanned_point_at
    if open_stops:
        earliest_open = min(stop.start_at for stop in open_stops)
        target = earliest_open if cursor is None else min(cursor, earliest_open)
    elif points:
        newest_point = max(point.timestamp for point in points)
        target = newest_point if cursor is None else max(cursor, newest_point)
    else:
        target = cursor

    if target is not None and target != cursor:
        integration.last_scanned_point_at = target
        integration.save(update_fields=['last_scanned_point_at', 'updated_at'])

    return ScanResult(scanned_points=len(points), new_stops=new_stops)


def sync_integration(integration, client) -> SyncResult:
    """Run one integration's scan, recording when it last succeeded and any error."""
    try:
        result = scan_integration(integration, client)
    except IntegrationError as exc:
        message = exc.user_message
        logger.warning('Dawarich sync failed for %s: %s', integration.user_id, message)
        integration.last_sync_error = message
        integration.save(update_fields=['last_sync_error', 'updated_at'])
        return SyncResult(error=message)
    except Exception:
        logger.exception('Dawarich sync failed for %s', integration.user_id)
        integration.last_sync_error = 'Dawarich sync failed.'
        integration.save(update_fields=['last_sync_error', 'updated_at'])
        return SyncResult(error='Dawarich sync failed.')
    integration.last_synced_at = dj_timezone.now()
    integration.last_sync_error = ''
    integration.save(update_fields=['last_synced_at', 'last_sync_error', 'updated_at'])
    return SyncResult(scanned_points=result.scanned_points, new_stops=result.new_stops)


def sync_connected_integrations(client_factory=DawarichClient) -> dict:
    """Hourly job body: scan every connected Dawarich account."""
    integrations = list(DawarichIntegration.objects.select_related('user').all())
    totals = {'integrations': len(integrations), 'synced': 0, 'failed': 0, 'new_stops': 0}
    for integration in integrations:
        try:
            client = client_factory(integration.server_url, integration.api_key)
            result = sync_integration(integration, client)
        except IntegrationError as exc:
            integration.last_sync_error = exc.user_message
            integration.save(update_fields=['last_sync_error', 'updated_at'])
            result = SyncResult(error=exc.user_message)
        if result.error:
            totals['failed'] += 1
        else:
            totals['synced'] += 1
            totals['new_stops'] += result.new_stops
    return totals


def _local_date(start_at) -> str:
    value = start_at
    if value.tzinfo is None:
        value = value.replace(tzinfo=dt_timezone.utc)
    return value.astimezone(ZoneInfo(DISPLAY_TIMEZONE)).date().isoformat()


def serialize_stop(stop: DawarichStop, candidates: list[dict], preselected_key: str | None,
                   radius_m: float) -> dict:
    return {
        'id': str(stop.id),
        'start_at': stop.start_at.astimezone(dt_timezone.utc).isoformat().replace('+00:00', 'Z')
        if stop.start_at.tzinfo else stop.start_at.isoformat(),
        'end_at': stop.end_at.astimezone(dt_timezone.utc).isoformat().replace('+00:00', 'Z')
        if stop.end_at.tzinfo else stop.end_at.isoformat(),
        'date': _local_date(stop.start_at),
        'duration_seconds': int((stop.end_at - stop.start_at).total_seconds()),
        'latitude': stop.latitude,
        'longitude': stop.longitude,
        'radius_m': radius_m,
        'candidates': candidates,
        'preselected_key': preselected_key,
        'status': stop.status,
    }


def pending_stops_for_user(user, radius_m=DEFAULT_RADIUS_M) -> list[DawarichStop]:
    radius_m = clamp_radius(radius_m)
    ignored = ignored_spots_for(user)
    stops = DawarichStop.objects.filter(user=user, status=DawarichStop.PENDING).order_by('start_at')
    return [stop for stop in stops if not _point_is_ignored(stop.latitude, stop.longitude, ignored)]


def pending_stop_review_count(user) -> int:
    """How many stops are waiting for the user to pick a place, excluding ignored spots."""
    return len(pending_stops_for_user(user))


def list_pending_stops(user, radius_m=DEFAULT_RADIUS_M) -> list[dict]:
    radius_m = clamp_radius(radius_m)
    rows = []
    for stop in pending_stops_for_user(user, radius_m):
        response = candidates_response(user, stop, radius_m=radius_m)
        rows.append(serialize_stop(stop, response['candidates'], response['preselected_key'], radius_m))
    return rows


def confirm_all_preselected(user, radius_m=DEFAULT_RADIUS_M):
    from integrations.services.dawarich.confirm import (
        CHOICE_LOCAL, CHOICE_LOCATION, confirm_stop,
    )

    radius_m = clamp_radius(radius_m)
    confirmed = 0
    skipped = 0
    for stop in pending_stops_for_user(user, radius_m):
        candidates = nearby_candidates(user, stop.latitude, stop.longitude, radius_m)
        key = pick_initial_guess(candidates, stop.latitude, stop.longitude)
        if not key:
            skipped += 1
            continue
        source, value = key.split(':', 1)
        if source == 'location':
            confirm_stop(user, stop, CHOICE_LOCATION, location_id=value)
        elif source == 'local':
            confirm_stop(user, stop, CHOICE_LOCAL, place_id=value)
        else:
            skipped += 1
            continue
        confirmed += 1
    return {'confirmed': confirmed, 'skipped': skipped}
