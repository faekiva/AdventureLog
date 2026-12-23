"""Presence at a daily place: one automatic visit per local day.

A place marked ``Location.is_daily_place`` turns all of one local day's presence near it
into a single Visit, from the first arrival reading to the last departure reading, with
no review step. The phone is often quiet while parked inside a building, so a long
silence between readings at the place counts as staying there until the next reading of
that day. A day is only closed once the local day is over, and a brief pass-by (less
than the minimum presence) is not a visit. Stops elsewhere are unaffected and still go
to the review queue.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timezone as dt_timezone
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone as dj_timezone

from adventures.models import Location, Visit
from integrations.models import DawarichStop
from integrations.services.dawarich.stops import (
    TrackPoint,
    accuracy_margin,
    distance_m,
    ordered_points,
)

DAILY_PLACE_RADIUS_M = 250.0
DAILY_PLACE_MIN_PRESENCE_S = 600
DAILY_PLACE_SILENCE_BRIDGE_S = 7200
DISPLAY_TIMEZONE = getattr(settings, 'DAWARICH_DEFAULT_TIMEZONE', 'America/Chicago')


@dataclass
class DailyPlaceDay:
    place: Location
    day: date
    start_at: datetime
    end_at: datetime
    point_count: int
    closed: bool


@dataclass
class DailyVisitResult:
    created: int = 0
    visits: list = field(default_factory=list)


def _tz():
    return ZoneInfo(DISPLAY_TIMEZONE)


def local_date(value: datetime) -> date:
    if value.tzinfo is None:
        value = value.replace(tzinfo=dt_timezone.utc)
    return value.astimezone(_tz()).date()


def _place_coords(place):
    if not place.coordinates:
        return None
    return place.coordinates.y, place.coordinates.x


def daily_places_for(user_id) -> list[Location]:
    places = Location.objects.filter(
        user_id=user_id, is_daily_place=True, coordinates__isnull=False
    )
    return [place for place in places if _place_coords(place) is not None]


def daily_place_for_point(places, point: TrackPoint):
    """The nearest daily place whose reach covers this point, or None."""
    nearest = None
    best = None
    reach_extra = accuracy_margin(point.accuracy)
    for place in places:
        coords = _place_coords(place)
        if coords is None:
            continue
        lat, lon = coords
        distance = distance_m(lat, lon, point.latitude, point.longitude)
        if distance <= DAILY_PLACE_RADIUS_M + reach_extra and (best is None or distance < best):
            best = distance
            nearest = place
    return nearest


def daily_place_days(places, points, *, now=None) -> list[DailyPlaceDay]:
    """Group the points at each daily place into one entry per local day that counts."""
    if not places:
        return []
    ordered = ordered_points(points)
    if not ordered:
        return []
    now = now or dj_timezone.now()
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt_timezone.utc)
    today_local = now.astimezone(_tz()).date()
    newest_local_date = local_date(ordered[-1].timestamp)

    grouped: dict[tuple, list[tuple[int, TrackPoint]]] = {}
    place_by_id = {}
    for index, point in enumerate(ordered):
        place = daily_place_for_point(places, point)
        if place is None:
            continue
        key = (place.id, local_date(point.timestamp))
        grouped.setdefault(key, []).append((index, point))
        place_by_id[place.id] = place

    days: list[DailyPlaceDay] = []
    for (place_id, day), indexed in sorted(
        grouped.items(), key=lambda item: (item[0][1], str(item[0][0]))
    ):
        if len(indexed) < 2:
            continue
        episodes = _episodes(indexed, ordered, day)
        if not any(
            (episode_end - episode_start).total_seconds() >= DAILY_PLACE_MIN_PRESENCE_S
            for episode_start, episode_end in episodes
        ):
            continue
        start_at = indexed[0][1].timestamp
        end_at = max(episode_end for _, episode_end in episodes)
        closed = day < today_local or day < newest_local_date
        days.append(
            DailyPlaceDay(
                place=place_by_id[place_id],
                day=day,
                start_at=start_at,
                end_at=end_at,
                point_count=len(indexed),
                closed=closed,
            )
        )
    return days


def _episodes(indexed, ordered, day):
    """Split a day's presence into stays: a break is a reading away from the place.

    Two readings in a row inside the place are one stay even across a long silence:
    the phone was parked there. A long silence before the next reading extends the stay
    until that reading, the first evidence the user had left.
    """
    episodes = []
    block = [indexed[0]]
    for item in indexed[1:]:
        if item[0] == block[-1][0] + 1:
            block.append(item)
        else:
            episodes.append(block)
            block = [item]
    episodes.append(block)

    spans = []
    for block in episodes:
        episode_start = block[0][1].timestamp
        episode_end = block[-1][1].timestamp
        last_index = block[-1][0]
        if last_index + 1 < len(ordered):
            nxt = ordered[last_index + 1]
            if local_date(nxt.timestamp) == day:
                gap = (nxt.timestamp - episode_end).total_seconds()
                if gap >= DAILY_PLACE_SILENCE_BRIDGE_S:
                    episode_end = nxt.timestamp
        spans.append((episode_start, episode_end))
    return spans


def create_daily_place_visits(user_id, days) -> DailyVisitResult:
    """Create the automatic Visit and its confirmed stop row for every closed day."""
    result = DailyVisitResult()
    for item in days:
        if not item.closed:
            continue
        if DawarichStop.objects.filter(
            user_id=user_id, location_id=item.place.id, daily_date=item.day
        ).exists():
            continue
        coords = _place_coords(item.place)
        if coords is None:
            continue
        lat, lon = coords
        try:
            with transaction.atomic():
                if DawarichStop.objects.filter(
                    user_id=user_id, start_at=item.start_at, end_at=item.end_at
                ).exists():
                    continue
                visit = Visit.objects.create(
                    location=item.place,
                    start_date=item.start_at,
                    end_date=item.end_at,
                    timezone=DISPLAY_TIMEZONE,
                )
                DawarichStop.objects.create(
                    user_id=user_id,
                    start_at=item.start_at,
                    end_at=item.end_at,
                    latitude=lat,
                    longitude=lon,
                    status=DawarichStop.CONFIRMED,
                    location_id=item.place.id,
                    visit_id=visit.id,
                    daily_date=item.day,
                )
                result.visits.append(visit)
        except IntegrityError:
            continue
        result.created += 1
    return result


def claims_for_scan(user_id, days, first_day=None, last_day=None):
    """The (place, day) pairs this scan may absorb stops for, plus the places involved."""
    keys = {(item.place.id, item.day) for item in days}
    places = {item.place.id: item.place for item in days}
    rows = DawarichStop.objects.filter(
        user_id=user_id, daily_date__isnull=False, location_id__isnull=False
    )
    if first_day is not None:
        rows = rows.filter(daily_date__gte=first_day)
    if last_day is not None:
        rows = rows.filter(daily_date__lte=last_day)
    existing = list(rows.values_list('location_id', 'daily_date'))
    for location_id, day in existing:
        keys.add((location_id, day))
    missing_ids = {location_id for location_id, _ in existing if location_id not in places}
    if missing_ids:
        for place in Location.objects.filter(id__in=missing_ids, coordinates__isnull=False):
            if _place_coords(place) is not None:
                places[place.id] = place
    return list(places.values()), keys


def absorbed_by_daily_place(latitude, longitude, start_at, places, claim_keys) -> bool:
    """True when this presence falls inside a daily place on a day that place claims."""
    day = local_date(start_at)
    for place in places:
        if (place.id, day) not in claim_keys:
            continue
        coords = _place_coords(place)
        if coords is None:
            continue
        lat, lon = coords
        if distance_m(latitude, longitude, lat, lon) <= DAILY_PLACE_RADIUS_M:
            return True
    return False
