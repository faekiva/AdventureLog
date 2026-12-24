"""One local day as AdventureLog already knows it: its visits, and the stops that never became one.

A confirmed stop is represented by its Visit, so a visit the user later moved, edited or
deleted shows up here the way it is now. Nothing is read from Dawarich.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone as dt_timezone
from zoneinfo import ZoneInfo

from django.db.models import Q

from adventures.models import Visit
from core.dates import is_all_day_bound, is_midnight_utc
from integrations.models import DawarichStop
from integrations.services.dawarich.daily import DISPLAY_TIMEZONE
from integrations.services.dawarich.scan import is_stop_in_ignored_spot, ignored_spots_for

STATUS_VISITED = 'visited'


def day_window(day: date) -> tuple[datetime, datetime]:
    """The local day's first instant and the next day's (23 or 25 hours apart at a clock change)."""
    tz = ZoneInfo(DISPLAY_TIMEZONE)
    return (
        datetime.combine(day, time.min, tzinfo=tz).astimezone(dt_timezone.utc),
        datetime.combine(day + timedelta(days=1), time.min, tzinfo=tz).astimezone(dt_timezone.utc),
    )


def _is_all_day(visit: Visit) -> bool:
    return (
        not visit.timezone
        and is_midnight_utc(visit.start_date)
        and (visit.end_date is None or is_all_day_bound(visit.end_date))
    )


def _on_day(start: datetime, end: datetime | None, window: tuple[datetime, datetime]) -> bool:
    opens, closes = window
    if end is None or end <= start:
        return opens <= start < closes
    return start < closes and end > opens


def _visit_entry(visit: Visit, all_day: bool) -> dict:
    place = visit.location
    return {
        'key': f'visit:{visit.id}',
        'status': STATUS_VISITED,
        'stop_id': None,
        'location_id': place.id,
        'name': place.name,
        'start_at': visit.start_date,
        'end_at': visit.end_date,
        'all_day': all_day,
        'latitude': place.coordinates.y if place.coordinates else None,
        'longitude': place.coordinates.x if place.coordinates else None,
    }


def _stop_entry(stop: DawarichStop, status: str) -> dict:
    return {
        'key': f'stop:{stop.id}',
        'status': status,
        'stop_id': stop.id,
        'location_id': None,
        'name': '',
        'start_at': stop.start_at,
        'end_at': stop.end_at,
        'all_day': False,
        'latitude': stop.latitude,
        'longitude': stop.longitude,
    }


def day_entries(user, day: date) -> list[dict]:
    """Everything on one local day in time order, all-day visits first."""
    window = day_window(day)
    opens, closes = window

    # Read a day wider on both sides: all-day visits are kept at midnight UTC, not local midnight.
    margin = timedelta(days=1)
    visits = (
        Visit.objects.filter(location__user=user, start_date__lt=closes + margin)
        .filter(Q(end_date__gte=opens - margin) | Q(end_date__isnull=True, start_date__gte=opens - margin))
        .select_related('location')
    )
    entries = []
    for visit in visits:
        all_day = _is_all_day(visit)
        if all_day:
            last_day = (visit.end_date or visit.start_date).date()
            on_day = visit.start_date.date() <= day <= last_day
        else:
            on_day = _on_day(visit.start_date, visit.end_date, window)
        if on_day:
            entries.append(_visit_entry(visit, all_day))

    ignored_spots = ignored_spots_for(user)
    stops = DawarichStop.objects.filter(
        user=user, start_at__lt=closes, end_at__gt=opens
    ).exclude(status=DawarichStop.CONFIRMED)
    for stop in stops:
        status = stop.status
        if status == DawarichStop.PENDING and is_stop_in_ignored_spot(stop, ignored_spots):
            status = DawarichStop.IGNORED
        entries.append(_stop_entry(stop, status))

    entries.sort(key=lambda entry: (not entry['all_day'], entry['start_at'], entry['key']))
    return entries
