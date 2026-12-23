"""Merging two places into one."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from django.utils import timezone

from adventures.models import (
    Collection,
    CollectionItineraryItem,
    ContentAttachment,
    ContentImage,
    Location,
    Visit,
)
from integrations.models import DawarichStop


class LocationMergeError(Exception):
    """The two places cannot be merged."""

    def __init__(self, message, status_code=400):
        super().__init__(message)
        self.status_code = status_code


# What moves between the places, found from the models: the Location foreign keys
# (visits — with their activities — trails, and the collections join table), the
# generic relations that point at a place (images, attachments, itinerary items),
# and DawarichStop.location_id, which is a plain id rather than a foreign key.


def _to_uuid(value) -> UUID:
    try:
        return UUID(str(value))
    except (ValueError, AttributeError, TypeError):
        raise LocationMergeError('Place not found.', 404)


def _owned_pair(user, keep_id, merge_id) -> tuple[Location, Location]:
    """The two places the user owns, or the reason there is no pair to merge."""
    keep_id, merge_id = _to_uuid(keep_id), _to_uuid(merge_id)
    if keep_id == merge_id:
        raise LocationMergeError('A place cannot be merged into itself.')
    places = {place.id: place for place in Location.objects.filter(user=user, id__in=[keep_id, merge_id])}
    keep, merge = places.get(keep_id), places.get(merge_id)
    if keep is None or merge is None:
        raise LocationMergeError('Place not found.', 404)
    return keep, merge


def _fills_for(keep: Location, merge: Location) -> list[str]:
    """The kept place's empty fields that the merge would fill (its own values win)."""
    fills = []
    if not (keep.location or '').strip() and (merge.location or '').strip():
        fills.append('address')
    if not (keep.description or '').strip() and (merge.description or '').strip():
        fills.append('description')
    if keep.rating is None and merge.rating is not None:
        fills.append('rating')
    if keep.price is None and merge.price is not None:
        fills.append('price')
    if not keep.link and merge.link:
        fills.append('link')
    if not keep.tags and merge.tags:
        fills.append('tags')
    if keep.category_id is None and merge.category_id is not None:
        fills.append('category')
    if not keep.coordinates and merge.coordinates:
        fills.append('coordinates')
    if keep.city_id is None and merge.city_id is not None:
        fills.append('city')
    if keep.region_id is None and merge.region_id is not None:
        fills.append('region')
    if keep.country_id is None and merge.country_id is not None:
        fills.append('country')
    return fills


@dataclass(frozen=True)
class LocationMergePreview:
    keep: Location
    merge: Location
    visits: int
    trails: int
    collections: list[Collection]
    images: int
    attachments: int
    itinerary_items: int
    dawarich_stops: int
    fills: list[str]

    def to_dict(self) -> dict:
        return {
            'keep': {'id': str(self.keep.id), 'name': self.keep.name},
            'merge': {'id': str(self.merge.id), 'name': self.merge.name},
            'visits': self.visits,
            'trails': self.trails,
            'collections': [collection.name for collection in self.collections],
            'images': self.images,
            'attachments': self.attachments,
            'itinerary_items': self.itinerary_items,
            'dawarich_stops': self.dawarich_stops,
            'fills': self.fills,
        }


def preview_location_merge(user, *, keep_id, merge_id) -> LocationMergePreview:
    """What a merge would move and fill, without changing anything."""
    keep, merge = _owned_pair(user, keep_id, merge_id)
    location_type = ContentType.objects.get_for_model(Location)
    # The collections the kept place would join: those of the merged place it is not in
    # already. (A queryset exclude across the same join as the related manager reuses
    # that join and excludes nothing, so this is set arithmetic in Python.)
    kept_collection_ids = set(keep.collections.values_list('id', flat=True))
    new_collections = [
        collection for collection in merge.collections.all() if collection.id not in kept_collection_ids
    ]
    return LocationMergePreview(
        keep=keep,
        merge=merge,
        visits=Visit.objects.filter(location=merge).count(),
        trails=merge.trails.count(),
        collections=new_collections,
        images=ContentImage.objects.filter(content_type=location_type, object_id=merge.id).count(),
        attachments=ContentAttachment.objects.filter(content_type=location_type, object_id=merge.id).count(),
        itinerary_items=CollectionItineraryItem.objects.filter(
            content_type=location_type, object_id=merge.id
        ).count(),
        dawarich_stops=DawarichStop.objects.filter(user=user, location_id=merge.id).count(),
        fills=_fills_for(keep, merge),
    )


@transaction.atomic
def merge_locations(user, *, keep_id, merge_id) -> Location:
    """
    Merge one place into another the same user owns, and return the kept place.

    Everything that references the merged place moves to the kept one inside one
    transaction: visits (with their activities), trails, collections, images,
    attachments, itinerary items and Dawarich stop ids. The kept place's own
    fields win; its empty ones are filled from the merged place. Nothing is
    deleted unless everything moved.
    """
    keep, merge = _owned_pair(user, keep_id, merge_id)
    # Lock both rows for the whole transaction, in a stable order.
    locked = {
        place.id: place
        for place in Location.objects.select_for_update().filter(user=user, id__in=[keep.id, merge.id])
    }
    keep, merge = locked[keep.id], locked[merge.id]

    now = timezone.now()
    location_type = ContentType.objects.get_for_model(Location)

    Visit.objects.filter(location=merge).update(location=keep, updated_at=now)
    merge.trails.update(location_id=keep.id)  # Trail has no updated_at

    # Collections: the kept place joins every collection the merged one was in.
    for collection in merge.collections.all():
        keep.collections.add(collection)
    merge.collections.clear()

    # Generic relations: repoint instead of recreating, so rows keep their identity
    # and shared files are never touched (deleting a ContentImage would queue its
    # file for removal).
    ContentImage.objects.filter(content_type=location_type, object_id=merge.id).update(object_id=keep.id)
    ContentAttachment.objects.filter(content_type=location_type, object_id=merge.id).update(object_id=keep.id)
    # Itinerary items would be deleted by the post_delete signal once the merged
    # place goes away; point them at the kept place instead.
    CollectionItineraryItem.objects.filter(content_type=location_type, object_id=merge.id).update(
        object_id=keep.id
    )

    # A plain id, not a foreign key, so it moves by hand.
    DawarichStop.objects.filter(user=user, location_id=merge.id).update(location_id=keep.id, updated_at=now)

    # The kept place's fields win; fill only its empty ones. Geography comes across
    # as data, so the merge never needs the geocoder.
    filled = []
    for field, value in (
        ('location', merge.location),
        ('description', merge.description),
        ('rating', merge.rating),
        ('price', merge.price),
        ('link', merge.link),
        ('tags', merge.tags),
        ('category', merge.category),
        ('coordinates', merge.coordinates),
        ('city', merge.city),
        ('region', merge.region),
        ('country', merge.country),
    ):
        current = getattr(keep, field, None)
        if current in (None, '', []) and value not in (None, '', []):
            setattr(keep, field, value)
            filled.append(field)

    keep.save(_skip_geocode=True, update_fields=sorted(set(filled + ['updated_at'])))

    merge.delete()
    return keep
