"""The server's own places table: Nearby recommendations and Places search without Google,
Nominatim or Overpass.

Rows come from an out-of-band dataset load into ``LocalPlace`` and are read only when
``LOCAL_PLACES_ENABLED`` is true. Every row carries ``rec_categories`` (the category keys in
``adventures.services.recommendations.categories``) so Nearby can filter without a provider.
"""

import math
import unicodedata
import re
from typing import Any, Dict, List, Optional

from django.conf import settings

from adventures.models import LocalPlace
from adventures.services.places.local_queries import (
    address_contains,
    bounds_around,
    name_contains,
    name_index_finds,
    nearest_first,
    places_in,
)

MAX_NEARBY_SCAN = 4000
EARTH_RADIUS_M = 6371000.0
# Local search answers only for a point inside the dataset's coverage; beyond that the caller
# falls through to Nominatim/Google as it does when the table has no match.
LOCAL_SEARCH_RADIUS_M = 50_000.0

APOSTROPHES = "'\u2019\u02bc\uff07`"


def enabled() -> bool:
    return bool(getattr(settings, 'LOCAL_PLACES_ENABLED', False))


def _is_word_char(ch: str) -> bool:
    return unicodedata.category(ch)[0] in ('L', 'N')


def normalize_query(text: str) -> str:
    """The dataset's normalization, identical to the pipeline's ``norm_text()``.

    NFKD, drop Latin combining marks only (so Japanese voicing marks survive), NFKC, casefold,
    delete apostrophes, everything that is not a letter or number becomes a space, collapse.
    """
    s = unicodedata.normalize('NFKD', text or '')
    s = ''.join(ch for ch in s if not ('\u0300' <= ch <= '\u036f'))
    s = unicodedata.normalize('NFKC', s).casefold()
    s = ''.join(ch for ch in s if ch not in APOSTROPHES)
    s = ''.join(ch if _is_word_char(ch) else ' ' for ch in s)
    return re.sub(r'\s+', ' ', s).strip()


def _distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(a))


def _nearby_score(place: LocalPlace, distance_m: float, radius_m: float) -> float:
    """Rank by distance and how much a card can show about the place (same idea as the
    google/osm scoring: proximity 0-30, completeness up to 10)."""
    ratio = min(1.0, max(0.0, distance_m / max(radius_m, 1.0)))
    score = 30.0 * (1.0 - ratio) ** 0.7
    if place.opening_hours:
        score += 6.0
    if place.website:
        score += 8.0
    if place.phone:
        score += 3.0
    if place.layer == 'business':
        score += 4.0
    if place.unverified:
        score -= 6.0
    return score


def _to_recommendation(place: LocalPlace, distance_m: float, category: str) -> Dict[str, Any]:
    return {
        'id': 'local:' + place.place_id,
        'external_id': place.place_id,
        'place_id': None,
        'source': 'local',
        'category': category,
        'name': place.name,
        'description': None,
        'latitude': place.latitude,
        'longitude': place.longitude,
        'address': place.address or None,
        'distance_km': round(distance_m / 1000.0, 2),
        'rating': None,
        'review_count': None,
        'price_level': None,
        'types': [t for t in (place.category, place.cuisine) if t],
        'primary_type': place.category or None,
        'business_status': None,
        'is_open_now': None,
        'opening_hours': [place.opening_hours] if place.opening_hours else None,
        'phone_number': place.phone or None,
        'website': place.website or None,
        'google_maps_url': None,
        'photos': [],
        'is_verified': not place.unverified,
        'cuisine': place.cuisine or None,
        'wheelchair': place.wheelchair or None,
    }


def nearby(lat: float, lon: float, radius_m: float, category: str, limit: int = 30) -> List[Dict[str, Any]]:
    """Places of ``category`` within ``radius_m`` of the point, best first."""
    in_category = places_in(bounds_around(lat, lon, radius_m)).filter(rec_categories__contains=[category])
    rows = list(nearest_first(in_category, lat, lon)[:MAX_NEARBY_SCAN])
    scored = []
    for place in rows:
        distance = _distance_m(lat, lon, place.latitude, place.longitude)
        if distance > radius_m:
            continue
        scored.append((_nearby_score(place, distance, radius_m), distance, place))
    scored.sort(key=lambda item: (-item[0], item[1], item[2].name))
    return [_to_recommendation(place, distance, category) for _, distance, place in scored[:limit]]


def _display_name(place: LocalPlace) -> str:
    address = (place.address or '').strip()
    region = (place.region or '').strip()
    # Rows loaded before the region column carry '' and are the Chicago dataset.
    if region in ('', 'chicago'):
        if address:
            return address if 'Chicago' in address else f'{address}, Chicago, IL'
        return 'Chicago, IL'
    return address


def _search_score(place: LocalPlace, query: str) -> float:
    score = 0.0
    if place.name_normalized.startswith(query):
        score += 6.0
    elif query in place.name_normalized:
        score += 3.0
    score -= 0.02 * max(0, len(place.name_normalized) - len(query))
    if place.layer == 'business':
        score += 1.0
    if not place.unverified:
        score += 1.0
    if place.website:
        score += 0.5
    if place.opening_hours:
        score += 0.5
    if place.phone:
        score += 0.3
    return score


def _to_search_result(place: LocalPlace, score: float) -> Dict[str, Any]:
    return {
        'lat': place.latitude,
        'lon': place.longitude,
        'name': place.name,
        'display_name': _display_name(place),
        'place_id': None,
        'type': place.category or None,
        'types': [place.category] if place.category else [],
        'category': place.category or None,
        'description': None,
        'website': place.website or None,
        'phone_number': place.phone or None,
        'google_maps_url': None,
        'importance': round(score, 2),
        'rating': None,
        'review_count': None,
        'photos': [],
        'addresstype': 'poi',
        'provider': 'local',
        'powered_by': 'local',
    }


def _matching_rows(tokens: List[str], near=None) -> List[LocalPlace]:
    """The nearest name matches, or address matches when no name matches.

    With no ``near`` only the name index narrows the table, so a text it cannot look up is left to
    the map providers, and so is every address: they know more of them (``search_addresses``).
    """
    if near is None:
        if not any(name_index_finds(token) for token in tokens):
            return []
        return list(name_contains(LocalPlace.objects.all(), tokens)[:400])
    places = nearest_first(places_in(bounds_around(*near, LOCAL_SEARCH_RADIUS_M)), *near)
    rows = list(name_contains(places, tokens)[:400])
    if rows:
        return rows
    return list(address_contains(places, tokens)[:200])


def search_places(
    query: str,
    limit: int = 20,
    latitude: Optional[float] = None,
    longitude: Optional[float] = None,
) -> List[Dict[str, Any]]:
    """Name matches first (diacritic-insensitive), then address matches.

    With a point, only rows within ``LOCAL_SEARCH_RADIUS_M`` can answer and they are ranked by
    text score, then distance from the point; nothing in range means no local answer, so the
    caller falls through to its other providers. Without a point only names answer.
    """
    normalized = normalize_query(query)
    if not normalized:
        return []
    tokens = [t for t in normalized.split() if t]
    has_point = latitude is not None and longitude is not None
    rows = _matching_rows(tokens, (latitude, longitude) if has_point else None)
    if has_point:
        scored = [
            (place, _distance_m(latitude, longitude, place.latitude, place.longitude)) for place in rows
        ]
        scored = [item for item in scored if item[1] <= LOCAL_SEARCH_RADIUS_M]
        scored.sort(
            key=lambda item: (-_search_score(item[0], normalized), item[1], item[0].name)
        )
        return [
            _to_search_result(place, _search_score(place, normalized)) for place, _ in scored[:limit]
        ]
    rows.sort(key=lambda p: (-_search_score(p, normalized), p.name))
    return [_to_search_result(place, _search_score(place, normalized)) for place in rows[:limit]]


def search_addresses(query: str, limit: int = 20) -> List[Dict[str, Any]]:
    """Places anywhere whose address holds every word, for a query the map providers cannot answer."""
    normalized = normalize_query(query)
    tokens = normalized.split()
    if not any(name_index_finds(token) for token in tokens):
        return []
    rows = list(address_contains(LocalPlace.objects.all(), tokens)[:200])
    rows.sort(key=lambda place: (-_search_score(place, normalized), place.name))
    return [_to_search_result(place, _search_score(place, normalized)) for place in rows[:limit]]
