"""Turning a detected stop into a Visit, reusing or creating its Location."""

from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace

from django.conf import settings
from django.db import transaction

from adventures.models import LocalPlace, Location, Visit
from adventures.serializers import LocationSerializer
from adventures.services.geocoding.assignment import apply_reverse_geocode_result
from adventures.services.locations.matching import (
    NEAR_METERS,
    find_duplicate_locations,
    name_similarity,
    token_containment,
)
from adventures.services.quick_add import prepare_location_quick_add
from core.errors import ServiceError
from integrations.models import DawarichIgnoredSpot, DawarichStop
from integrations.services.dawarich.places import find_existing_location_for_place

DEFAULT_TIMEZONE = getattr(settings, 'DAWARICH_DEFAULT_TIMEZONE', 'America/Chicago')
DEFAULT_IGNORE_RADIUS_M = 100.0

CHOICE_LOCATION = 'location'
CHOICE_LOCAL = 'local'
CHOICE_NEW = 'new'
CHOICE_SKIP = 'skip'
CHOICE_IGNORE = 'ignore'
CHOICES = (CHOICE_LOCATION, CHOICE_LOCAL, CHOICE_NEW, CHOICE_SKIP, CHOICE_IGNORE)


class StopConfirmError(ServiceError):
    _CODES = {404: 'not_found'}

    def __init__(self, message, status_code=400):
        super().__init__(message, code=self._CODES.get(status_code, 'invalid'), status=status_code)
        self.status_code = status_code


class StopDuplicateError(StopConfirmError):
    """Creating a new place at a stop found one the user already has right there."""

    def __init__(self, duplicate):
        super().__init__('A place like this already exists nearby.', 409)
        self.duplicate = duplicate


@dataclass
class ConfirmResult:
    stop: DawarichStop
    location: Location | None = None
    visit: Visit | None = None
    location_created: bool = False


def create_location_via_quick_add(user, payload: dict) -> Location:
    """Create a place through the same quick-add path the map uses (address, category, geocode)."""
    prepared = prepare_location_quick_add(
        user,
        payload,
        can_add_to_collection=lambda collection: False,
    )
    serializer = LocationSerializer(
        data=prepared.serializer_payload,
        context={'request': SimpleNamespace(user=user)},
    )
    serializer.is_valid(raise_exception=True)
    location = serializer.save(user=user)
    apply_reverse_geocode_result(location, prepared.reverse_data, prepared.location_label)
    return location


def _quick_add_payload_for_local_place(place: LocalPlace) -> dict:
    payload = {
        'name': place.name.strip(),
        'latitude': place.latitude,
        'longitude': place.longitude,
        'location': (place.address or '').strip() or None,
    }
    category = (place.category or place.category_group or '').strip()
    if category:
        payload['category'] = {'name': category.lower(), 'display_name': category}
    if place.website:
        payload['link'] = place.website
    tags = [t for t in (place.category_group, place.category) if t]
    if tags:
        payload['types'] = tags
    return payload


def find_creation_duplicate(user, *, name: str, latitude: float, longitude: float):
    """
    The user's own place that a "new place" at this stop would duplicate, if any.

    ``find_duplicate_locations`` matches anything within 150 m whatever its name,
    which is too eager when the user has typed a name for a new place (two different
    businesses share a block): here the name has to agree as well. Only a near match
    is offered — the same name further away is a different branch, not a duplicate.
    """
    for match in find_duplicate_locations(user, name=name, latitude=latitude, longitude=longitude):
        if match.distance_meters is None or match.distance_meters > NEAR_METERS:
            continue
        similarity = max(
            name_similarity(name, match.location.name),
            token_containment(name, match.location.name),
        )
        if similarity >= 0.7:
            return match
    return None


def _visit_for_stop(user, stop: DawarichStop, location: Location, timezone: str | None) -> Visit:
    return Visit.objects.create(
        location=location,
        start_date=stop.start_at,
        end_date=stop.end_at,
        timezone=timezone or DEFAULT_TIMEZONE,
    )


def confirm_stop(
    user,
    stop: DawarichStop,
    choice: str,
    *,
    location_id=None,
    place_id: str | None = None,
    name: str | None = None,
    radius_m=None,
    timezone: str | None = None,
    create_anyway: bool = False,
) -> ConfirmResult:
    """Apply the user's choice to a stop. Repeating the call never creates a second visit."""
    if choice not in CHOICES:
        raise StopConfirmError('Unknown choice.')

    with transaction.atomic():
        locked = DawarichStop.objects.select_for_update().filter(pk=stop.pk, user=user).first()
        if locked is None:
            raise StopConfirmError('Stop not found.', 404)
        if locked.status != DawarichStop.PENDING:
            location = Location.objects.filter(pk=locked.location_id, user=user).first() if locked.location_id else None
            visit = Visit.objects.filter(pk=locked.visit_id).first() if locked.visit_id else None
            return ConfirmResult(stop=locked, location=location, visit=visit)

        location = None
        location_created = False
        visit = None

        if choice == CHOICE_SKIP:
            locked.status = DawarichStop.SKIPPED
            locked.save(update_fields=['status', 'updated_at'])
            return ConfirmResult(stop=locked)

        if choice == CHOICE_IGNORE:
            try:
                radius = float(radius_m) if radius_m is not None else DEFAULT_IGNORE_RADIUS_M
            except (TypeError, ValueError):
                radius = DEFAULT_IGNORE_RADIUS_M
            if radius <= 0:
                radius = DEFAULT_IGNORE_RADIUS_M
            DawarichIgnoredSpot.objects.create(
                user=user,
                latitude=locked.latitude,
                longitude=locked.longitude,
                radius_m=radius,
            )
            locked.status = DawarichStop.IGNORED
            locked.save(update_fields=['status', 'updated_at'])
            return ConfirmResult(stop=locked)

        if choice == CHOICE_LOCATION:
            location = Location.objects.filter(pk=location_id, user=user).first() if location_id else None
            if location is None:
                raise StopConfirmError('Location not found.', 404)
        elif choice == CHOICE_LOCAL:
            place = LocalPlace.objects.filter(place_id=place_id).first() if place_id else None
            if place is None:
                raise StopConfirmError('Place not found.', 404)
            location = find_existing_location_for_place(user, place)
            if location is None:
                location = create_location_via_quick_add(user, _quick_add_payload_for_local_place(place))
                location_created = True
        elif choice == CHOICE_NEW:
            clean_name = (name or '').strip()
            if not clean_name:
                raise StopConfirmError('A name is required for a new place.')
            if not create_anyway:
                duplicate = find_creation_duplicate(
                    user, name=clean_name, latitude=locked.latitude, longitude=locked.longitude
                )
                if duplicate is not None:
                    raise StopDuplicateError(duplicate)
            location = create_location_via_quick_add(user, {
                'name': clean_name,
                'latitude': locked.latitude,
                'longitude': locked.longitude,
            })
            location_created = True

        visit = _visit_for_stop(user, locked, location, timezone)
        locked.status = DawarichStop.CONFIRMED
        locked.location_id = location.id
        locked.visit_id = visit.id
        locked.save(update_fields=['status', 'location_id', 'visit_id', 'updated_at'])
        return ConfirmResult(stop=locked, location=location, visit=visit, location_created=location_created)
