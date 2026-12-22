"""Candidate places for a stop, and the initial guess.

Two sources: the user's own AdventureLog Locations (with visit counts) and the
``LocalPlace`` dataset (businesses + POIs). The guess prefers a place the user has been
to before within 100 m, then the nearest candidate.
"""

from __future__ import annotations

import math
from datetime import datetime, timezone as dt_timezone

from django.contrib.gis.geos import Polygon
from django.db.models import Count, Max, Q

from adventures.models import LocalPlace, Location
from adventures.services.places.local_source import normalize_query
from integrations.services.dawarich.stops import distance_m

DEFAULT_RADIUS_M = 250.0
WIDENED_RADIUS_M = 500.0
MAX_RADIUS_M = 2000.0
VISITED_GUESS_RADIUS_M = 100.0
REUSE_LOCATION_RADIUS_M = 50.0
MAX_LOCAL_SCAN = 500
MAX_SEARCH_RESULTS = 30


def _bbox(lat: float, lon: float, radius_m: float):
    dlat = radius_m / 111320.0
    dlon = radius_m / (111320.0 * max(0.1, math.cos(math.radians(lat))))
    return lat - dlat, lat + dlat, lon - dlon, lon + dlon


def _bbox_polygon(lat: float, lon: float, radius_m: float) -> Polygon:
    lat_min, lat_max, lon_min, lon_max = _bbox(lat, lon, radius_m)
    polygon = Polygon.from_bbox((lon_min, lat_min, lon_max, lat_max))
    polygon.srid = 4326
    return polygon


def clamp_radius(radius) -> float:
    try:
        value = float(radius)
    except (TypeError, ValueError):
        return DEFAULT_RADIUS_M
    if value <= 0:
        return DEFAULT_RADIUS_M
    return min(value, MAX_RADIUS_M)


def _iso(value):
    if value is None:
        return None
    if isinstance(value, str):
        return value
    if value.tzinfo is None:
        value = value.replace(tzinfo=dt_timezone.utc)
    return value.astimezone(dt_timezone.utc).isoformat().replace('+00:00', 'Z')


def _category_name(category) -> str:
    if category is None:
        return ''
    return getattr(category, 'display_name', '') or getattr(category, 'name', '') or ''


def location_candidate(location, stop_lat: float, stop_lon: float, *, visit_count: int,
                       last_visited_at) -> dict:
    lat = location.coordinates.y if location.coordinates else None
    lon = location.coordinates.x if location.coordinates else None
    distance = None
    if lat is not None and lon is not None:
        distance = round(distance_m(stop_lat, stop_lon, lat, lon), 1)
    return {
        'key': f'location:{location.id}',
        'source': 'location',
        'id': str(location.id),
        'name': location.name,
        'category': _category_name(location.category),
        'address': location.location or '',
        'latitude': lat,
        'longitude': lon,
        'distance_m': distance,
        'visit_count': visit_count,
        'last_visited_at': _iso(last_visited_at),
    }


def local_place_candidate(place: LocalPlace, stop_lat: float, stop_lon: float) -> dict:
    distance = round(distance_m(stop_lat, stop_lon, place.latitude, place.longitude), 1)
    return {
        'key': f'local:{place.place_id}',
        'source': 'local',
        'id': place.place_id,
        'name': place.name,
        'category': place.category or place.category_group or place.layer or '',
        'category_group': place.category_group or '',
        'address': place.address or '',
        'latitude': place.latitude,
        'longitude': place.longitude,
        'distance_m': distance,
        'visit_count': 0,
        'last_visited_at': None,
    }


def _own_locations_queryset(user):
    return (
        Location.objects.filter(user=user, coordinates__isnull=False)
        .select_related('category')
        .annotate(visit_count=Count('visits', distinct=True), last_visited_at=Max('visits__start_date'))
    )


def own_location_candidates(user, lat: float, lon: float, radius_m: float) -> list[dict]:
    polygon = _bbox_polygon(lat, lon, radius_m)
    rows = _own_locations_queryset(user).filter(coordinates__intersects=polygon)
    candidates = []
    for location in rows:
        loc_lat, loc_lon = location.coordinates.y, location.coordinates.x
        if distance_m(lat, lon, loc_lat, loc_lon) > radius_m:
            continue
        candidates.append(
            location_candidate(
                location, lat, lon,
                visit_count=getattr(location, 'visit_count', 0) or 0,
                last_visited_at=getattr(location, 'last_visited_at', None),
            )
        )
    return candidates


def local_place_candidates(lat: float, lon: float, radius_m: float) -> list[dict]:
    lat_min, lat_max, lon_min, lon_max = _bbox(lat, lon, radius_m)
    rows = list(
        LocalPlace.objects.filter(
            latitude__range=(lat_min, lat_max),
            longitude__range=(lon_min, lon_max),
        )[:MAX_LOCAL_SCAN]
    )
    candidates = []
    for place in rows:
        if distance_m(lat, lon, place.latitude, place.longitude) > radius_m:
            continue
        candidates.append(local_place_candidate(place, lat, lon))
    return candidates


def nearby_candidates(user, lat: float, lon: float, radius_m: float) -> list[dict]:
    candidates = own_location_candidates(user, lat, lon, radius_m) + local_place_candidates(lat, lon, radius_m)
    candidates.sort(key=lambda c: (
        c['distance_m'] if c['distance_m'] is not None else float('inf'),
        c['source'] != 'location',
        c['name'].lower(),
    ))
    return candidates


def _search_own_locations(user, query: str, stop_lat: float, stop_lon: float) -> list[dict]:
    rows = (
        _own_locations_queryset(user)
        .filter(Q(name__icontains=query) | Q(location__icontains=query))
        .order_by('name')[:MAX_SEARCH_RESULTS]
    )
    return [
        location_candidate(
            location, stop_lat, stop_lon,
            visit_count=getattr(location, 'visit_count', 0) or 0,
            last_visited_at=getattr(location, 'last_visited_at', None),
        )
        for location in rows
    ]


def _search_local_places(query: str, stop_lat: float, stop_lon: float) -> list[dict]:
    normalized = normalize_query(query)
    if not normalized:
        return []
    tokens = [token for token in normalized.split() if token]
    qs = LocalPlace.objects.all()
    for token in tokens:
        qs = qs.filter(name_normalized__contains=token)
    rows = list(qs[:MAX_LOCAL_SCAN])
    if not rows:
        qs = LocalPlace.objects.all()
        for token in tokens:
            qs = qs.filter(address__icontains=token)
        rows = list(qs[:MAX_LOCAL_SCAN])
    candidates = [local_place_candidate(place, stop_lat, stop_lon) for place in rows]
    candidates.sort(key=lambda c: (c['distance_m'] if c['distance_m'] is not None else float('inf'), c['name'].lower()))
    return candidates[:MAX_SEARCH_RESULTS]


def search_candidates(user, lat: float, lon: float, query: str) -> list[dict]:
    query = (query or '').strip()
    if not query:
        return []
    combined = _search_own_locations(user, query, lat, lon) + _search_local_places(query, lat, lon)
    combined.sort(key=lambda c: (
        c['distance_m'] if c['distance_m'] is not None else float('inf'),
        c['source'] != 'location',
        c['name'].lower(),
    ))
    return combined[:MAX_SEARCH_RESULTS]


def _visited_sort_key(candidate: dict):
    last = candidate.get('last_visited_at')
    if last:
        try:
            parsed = datetime.fromisoformat(last.replace('Z', '+00:00'))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=dt_timezone.utc)
            last_ts = parsed.timestamp()
        except (ValueError, AttributeError):
            last_ts = 0.0
    else:
        last_ts = 0.0
    distance = candidate.get('distance_m')
    return (
        -(candidate.get('visit_count') or 0),
        -last_ts,
        distance if distance is not None else float('inf'),
    )


def pick_initial_guess(candidates: list[dict], stop_lat: float | None = None,
                       stop_lon: float | None = None) -> str | None:
    """The candidate to preselect: a visited own place within 100 m, else the nearest."""
    if not candidates:
        return None
    visited = []
    for candidate in candidates:
        if candidate.get('source') != 'location':
            continue
        if (candidate.get('visit_count') or 0) < 1:
            continue
        distance = candidate.get('distance_m')
        if distance is None and stop_lat is not None and stop_lon is not None:
            lat, lon = candidate.get('latitude'), candidate.get('longitude')
            if lat is not None and lon is not None:
                distance = distance_m(stop_lat, stop_lon, lat, lon)
        if distance is not None and distance <= VISITED_GUESS_RADIUS_M:
            visited.append(candidate)
    if visited:
        visited.sort(key=_visited_sort_key)
        return visited[0]['key']
    nearest = min(
        candidates,
        key=lambda c: (
            c['distance_m'] if c.get('distance_m') is not None else float('inf'),
            c.get('source') != 'location',
            c.get('name', '').lower(),
        ),
    )
    if nearest.get('distance_m') is None:
        return None
    return nearest['key']


def candidates_response(user, stop, radius_m=DEFAULT_RADIUS_M, query: str | None = None) -> dict:
    radius_m = clamp_radius(radius_m)
    base = nearby_candidates(user, stop.latitude, stop.longitude, radius_m)
    preselected_key = pick_initial_guess(base, stop.latitude, stop.longitude)
    if query:
        shown = search_candidates(user, stop.latitude, stop.longitude, query)
    else:
        shown = base
    return {
        'candidates': shown,
        'preselected_key': preselected_key,
        'radius_m': radius_m,
        'query': query or '',
    }


def find_existing_location_for_place(user, place: LocalPlace) -> Location | None:
    """The user's own Location for the same place: same name within ~50 m."""
    polygon = _bbox_polygon(place.latitude, place.longitude, REUSE_LOCATION_RADIUS_M)
    rows = Location.objects.filter(
        user=user, coordinates__isnull=False, coordinates__intersects=polygon
    ).select_related('category')
    wanted = normalize_query(place.name)
    matches = []
    for location in rows:
        distance = distance_m(place.latitude, place.longitude, location.coordinates.y, location.coordinates.x)
        if distance > REUSE_LOCATION_RADIUS_M:
            continue
        if wanted and normalize_query(location.name) == wanted:
            matches.append((distance, location))
    if not matches:
        return None
    matches.sort(key=lambda item: item[0])
    return matches[0][1]
