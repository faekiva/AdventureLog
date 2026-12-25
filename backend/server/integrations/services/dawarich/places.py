"""Candidate places for a stop, and the initial guess.

Two sources: the user's own AdventureLog Locations (with visit counts) and the
``LocalPlace`` dataset (businesses + POIs). Everyday dataset places (offices, clinics,
errands) are listed after everything else. The guess prefers a place the user has been to
before within 100 m, then the nearest place that is not everyday within 100 m, then the
nearest candidate.
"""

from __future__ import annotations

import math
from datetime import datetime, timezone as dt_timezone

from django.contrib.gis.geos import Polygon
from django.db.models import Count, F, Max, Q

from adventures.models import LocalPlace, Location
from adventures.services.places.local_source import normalize_query
from adventures.services.places.place_kinds import is_everyday_place
from integrations.services.dawarich.stops import distance_m

DEFAULT_RADIUS_M = 250.0
WIDENED_RADIUS_M = 500.0
MAX_RADIUS_M = 2000.0
VISITED_GUESS_RADIUS_M = 100.0
# Past this, an everyday place right at the stop is a likelier answer than a restaurant down the road.
TRIP_GUESS_RADIUS_M = 100.0
REUSE_LOCATION_RADIUS_M = 50.0
MAX_SEARCH_RESULTS = 30
# A stop's place is where the user was, and the table holds millions of rows across regions.
LOCAL_SEARCH_RADIUS_M = 10_000.0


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


def parse_limit(limit) -> int | None:
    """How many places to read; anything that is not a positive whole number means all of them."""
    try:
        value = int(limit)
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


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
        'everyday': False,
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
        'everyday': is_everyday_place(place.category_group, place.category),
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


def _nearest_local_places(lat: float, lon: float, radius_m: float):
    """Local places in the box around the point, nearest first, so a slice keeps the closest."""
    lat_min, lat_max, lon_min, lon_max = _bbox(lat, lon, radius_m)
    north = F('latitude') - lat
    east = (F('longitude') - lon) * math.cos(math.radians(lat))
    return LocalPlace.objects.filter(
        latitude__range=(lat_min, lat_max),
        longitude__range=(lon_min, lon_max),
    ).order_by(north * north + east * east, 'place_id')


def local_place_candidates(lat: float, lon: float, radius_m: float, limit: int | None = None) -> list[dict]:
    """Local places in the circle; with ``limit``, only that many of them, the closest."""
    rows = _nearest_local_places(lat, lon, radius_m)[:limit]
    candidates = []
    for place in rows:
        if distance_m(lat, lon, place.latitude, place.longitude) > radius_m:
            continue
        candidates.append(local_place_candidate(place, lat, lon))
    return candidates


def nearby_candidates(user, lat: float, lon: float, radius_m: float, limit: int | None = None) -> list[dict]:
    """The user's own places and local places in the circle; ``limit`` cuts only the local ones."""
    candidates = (
        own_location_candidates(user, lat, lon, radius_m)
        + local_place_candidates(lat, lon, radius_m, limit)
    )
    candidates.sort(key=lambda c: (
        c['everyday'],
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
    """Name matches near the stop, nearest first; address matches when no name matches."""
    tokens = normalize_query(query).split()
    if not tokens:
        return []
    nearby = _nearest_local_places(stop_lat, stop_lon, LOCAL_SEARCH_RADIUS_M)
    for lookup in ('name_normalized__contains', 'address__icontains'):
        matches = nearby
        for token in tokens:
            matches = matches.filter(**{lookup: token})
        # Ids first: `localplace_search_idx` answers this without reading the table, which is
        # what keeps a search fast where a city's rows are spread over the whole table.
        ids = list(matches.values_list('place_id', flat=True)[:MAX_SEARCH_RESULTS])
        if ids:
            rows = LocalPlace.objects.filter(place_id__in=ids)
            return [local_place_candidate(place, stop_lat, stop_lon) for place in rows]
    return []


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
    """The candidate to preselect: a visited own place within 100 m, else the nearest
    place within 100 m that is not everyday, else the nearest."""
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
    trip = [
        c for c in candidates
        if not c.get('everyday') and c.get('distance_m') is not None and c['distance_m'] <= TRIP_GUESS_RADIUS_M
    ]
    nearest = min(
        trip or candidates,
        key=lambda c: (
            c['distance_m'] if c.get('distance_m') is not None else float('inf'),
            c.get('source') != 'location',
            c.get('name', '').lower(),
        ),
    )
    if nearest.get('distance_m') is None:
        return None
    return nearest['key']


def _candidate_by_key(candidates: list[dict], key: str | None) -> dict | None:
    return next((c for c in candidates if c['key'] == key), None)


def initial_guess(user, lat: float, lon: float, radius_m: float) -> dict | None:
    """The guess for a stop, without reading every place in its circle.

    Anything within the guess radius beats everything past it, so the rest of the circle only
    matters when that is empty.
    """
    # A meter over: candidate distances are rounded before they are compared with the radius.
    close_m = min(radius_m, max(VISITED_GUESS_RADIUS_M, TRIP_GUESS_RADIUS_M) + 1)
    candidates = nearby_candidates(user, lat, lon, close_m)
    if not candidates and close_m < radius_m:
        candidates = nearby_candidates(user, lat, lon, radius_m)
    return _candidate_by_key(candidates, pick_initial_guess(candidates, lat, lon))


def candidates_response(user, stop, radius_m=DEFAULT_RADIUS_M, query: str | None = None,
                        limit: int | None = None) -> dict:
    radius_m = clamp_radius(radius_m)
    lat, lon = stop.latitude, stop.longitude
    has_more = False
    if query:
        shown = search_candidates(user, lat, lon, query)
    else:
        shown = nearby_candidates(user, lat, lon, radius_m, limit)
        has_more = limit is not None and sum(c['source'] == 'local' for c in shown) >= limit
    if query or has_more:
        guess = initial_guess(user, lat, lon, radius_m)
    else:
        guess = _candidate_by_key(shown, pick_initial_guess(shown, lat, lon))
    return {
        'candidates': shown,
        'guess': guess,
        'has_more': has_more,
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
