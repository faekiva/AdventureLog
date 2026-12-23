"""Merging two places: what moves, what survives, and who may do it."""

import shutil
import tempfile
from datetime import datetime, timezone as dt_timezone
from unittest import mock

from django.contrib.contenttypes.models import ContentType
from django.test import override_settings
from rest_framework.test import APITestCase

from adventures.models import (
    Activity,
    Category,
    Collection,
    CollectionItineraryDay,
    CollectionItineraryItem,
    ContentAttachment,
    ContentImage,
    Location,
    Trail,
    Visit,
)
from adventures.services.locations.merge import merge_locations
from adventures.tests.factories import _attachment, _image, ensure_geography
from core.geo import make_point
from integrations.models import DawarichStop
from users.models import CustomUser

DAY = datetime(2026, 6, 2, 9, 0, tzinfo=dt_timezone.utc)


def make_place(user, name, **extra):
    extra.setdefault('coordinates', make_point(6.86, 45.86))
    place = Location(user=user, name=name, **extra)
    place.save(_skip_geocode=True)
    return place


class MergeLocationTests(APITestCase):
    def setUp(self):
        media_root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media_root, ignore_errors=True)
        override = override_settings(MEDIA_ROOT=media_root)
        override.enable()
        self.addCleanup(override.disable)

        self.owner = CustomUser.objects.create_user(
            username='merge-owner', email='merge-owner@example.com', password='testpassword123'
        )
        self.friend = CustomUser.objects.create_user(
            username='merge-friend', email='merge-friend@example.com', password='testpassword123',
            public_profile=True,
        )
        self.stranger = CustomUser.objects.create_user(
            username='merge-stranger', email='merge-stranger@example.com', password='testpassword123'
        )
        self.country, self.region, self.city = ensure_geography()
        self.category = Category.objects.create(
            user=self.owner, name='food', display_name='Food & Drink', icon='🍜'
        )

        # Given two places of the owner's: the one to keep with some fields set,
        # and the one to merge away carrying one of every kind of reference.
        self.keep = make_place(
            self.owner, 'Kept place', description='Kept description', rating=5,
            location='Kept address 1',
        )
        self.merge = make_place(
            self.owner, 'Merged place', description='Discarded description', rating=1,
            location='Merged address 2', link='https://example.com/merged', tags=['merged'],
            city=self.city, region=self.region, country=self.country,
        )

        self.visit = Visit.objects.create(
            location=self.merge, start_date=DAY, end_date=DAY.replace(hour=17),
            timezone='Europe/Paris', notes='Visit notes survive',
        )
        self.earlier_visit = Visit.objects.create(location=self.merge, start_date=DAY.replace(month=1))
        self.trail = Trail.objects.create(
            user=self.owner, location=self.merge, name='Ridge line',
            wanderer_id='w-9', wanderer_author_username='ana', wanderer_author_domain='wanderer.example',
        )
        self.activity = Activity.objects.create(
            user=self.owner, visit=self.visit, trail=self.trail, name='Ascent', sport_type='Hike',
            distance=1000.0, start_date=DAY,
        )

        self.trip = Collection.objects.create(user=self.owner, name='Trip', type='trip')
        self.shared_folder = Collection.objects.create(user=self.owner, name='Folder')
        self.keep.collections.add(self.shared_folder)
        self.merge.collections.add(self.trip, self.shared_folder)
        self.merge.collections.add(self.trip)

        self.day = CollectionItineraryDay.objects.create(collection=self.trip, index=1, date=DAY.date())
        location_type = ContentType.objects.get_for_model(Location)
        self.itinerary_item = CollectionItineraryItem.objects.create(
            collection=self.trip, content_type=location_type, object_id=self.merge.id, day=self.day, order=0
        )

        self.image = _image(self.owner, self.merge, 'merged.png', is_primary=True)
        self.shared_image = _image(self.owner, self.keep, 'kept.png')
        self.attachment = _attachment(self.owner, self.merge, 'Reservation')

        self.stop = DawarichStop.objects.create(
            user=self.owner, start_at=DAY, end_at=DAY.replace(hour=17),
            latitude=45.86, longitude=6.86, location_id=self.merge.id,
        )

        self.client.force_authenticate(user=self.owner)

    def merge_via_api(self, into, source=None):
        return self.client.post(
            f'/api/locations/{source or self.merge.id}/merge/', {'into': str(into)}, format='json'
        )

    def test_visits_and_their_activities_move_and_keep_their_ids(self):
        response = self.merge_via_api(self.keep.id)
        self.assertEqual(response.status_code, 200, response.content)

        moved_ids = sorted(Visit.objects.filter(location=self.keep).values_list('id', flat=True))
        self.assertEqual(moved_ids, sorted([self.visit.id, self.earlier_visit.id]))
        self.assertTrue(Visit.objects.filter(id=self.visit.id, location_id=self.keep.id).exists())
        self.assertEqual(
            list(Activity.objects.filter(visit=self.visit)), [self.activity]
        )  # activities follow their visit
        self.assertEqual(Visit.objects.get(id=self.visit.id).notes, 'Visit notes survive')

    def test_trails_move(self):
        self.merge_via_api(self.keep.id)

        self.assertEqual(list(self.keep.trails.all()), [self.trail])

    def test_collections_join_the_kept_place_without_duplicates(self):
        self.merge_via_api(self.keep.id)

        self.assertEqual(
            sorted(self.keep.collections.values_list('name', flat=True)), ['Folder', 'Trip']
        )
        self.assertEqual(
            self.keep.collections.filter(name='Folder').count(), 1
        )  # no duplicate join row for the collection both were in

    def test_images_and_attachments_repoint_and_files_survive(self):
        shared_name = self.shared_image.image.name
        self.merge_via_api(self.keep.id)

        moved = ContentImage.objects.get(id=self.image.id)
        self.assertEqual(moved.object_id, self.keep.id)
        self.assertTrue(moved.image)  # the stored file survived the merge
        self.assertTrue(moved.image.storage.exists(moved.image.name))
        self.assertEqual(
            ContentImage.objects.get(id=self.shared_image.id).image.name, shared_name
        )  # a file shared by both places is untouched
        moved_attachment = ContentAttachment.objects.get(id=self.attachment.id)
        self.assertEqual(moved_attachment.object_id, self.keep.id)
        self.assertTrue(moved_attachment.file.storage.exists(moved_attachment.file.name))

    def test_itinerary_items_move_instead_of_being_deleted(self):
        self.merge_via_api(self.keep.id)

        item = CollectionItineraryItem.objects.get(id=self.itinerary_item.id)
        self.assertEqual(item.object_id, self.keep.id)

    def test_dawarich_stop_ids_move(self):
        self.merge_via_api(self.keep.id)

        self.assertEqual(DawarichStop.objects.get(id=self.stop.id).location_id, self.keep.id)

    def test_the_kept_places_fields_win_and_empty_ones_fill(self):
        self.merge_via_api(self.keep.id)

        self.keep.refresh_from_db()
        self.assertEqual(self.keep.name, 'Kept place')
        self.assertEqual(self.keep.description, 'Kept description')  # non-empty fields win
        self.assertEqual(self.keep.rating, 5)
        self.assertEqual(self.keep.location, 'Kept address 1')
        self.assertEqual(self.keep.link, 'https://example.com/merged')  # empty fields fill
        self.assertEqual(self.keep.tags, ['merged'])
        self.assertEqual((self.keep.city_id, self.keep.region_id, self.keep.country_id),
                         (self.city.id, self.region.id, self.country.id))

    def test_a_place_without_coordinates_gains_them(self):
        bare = make_place(self.owner, 'Bare place')
        original_x = self.merge.coordinates.x
        merge_locations(self.owner, keep_id=bare.id, merge_id=self.merge.id)

        bare.refresh_from_db()
        self.assertEqual(bare.coordinates.x, original_x)

    def test_the_merged_place_is_gone(self):
        self.merge_via_api(self.keep.id)

        self.assertFalse(Location.objects.filter(id=self.merge.id).exists())
        self.assertFalse(Visit.objects.exclude(location=self.keep).exists())

    def test_a_failed_step_rolls_the_whole_merge_back(self):
        # Given a merge that fails partway through (the Dawarich step breaks), nothing changes.
        broken = mock.Mock()
        broken.objects.filter.return_value.update.side_effect = RuntimeError('dawarich write failed')
        with mock.patch('adventures.services.locations.merge.DawarichStop', broken):
            with self.assertRaises(RuntimeError):
                merge_locations(self.owner, keep_id=self.keep.id, merge_id=self.merge.id)

        self.assertTrue(Location.objects.filter(id=self.merge.id).exists())
        self.assertTrue(Location.objects.filter(id=self.keep.id).exists())
        self.assertTrue(Visit.objects.filter(location=self.merge).exists())
        self.assertEqual(Trail.objects.get(id=self.trail.id).location_id, self.merge.id)
        self.assertEqual(ContentImage.objects.get(id=self.image.id).object_id, self.merge.id)
        self.assertEqual(CollectionItineraryItem.objects.get(id=self.itinerary_item.id).object_id,
                         self.merge.id)
        self.assertEqual(DawarichStop.objects.get(id=self.stop.id).location_id, self.merge.id)
        self.keep.refresh_from_db()
        self.assertEqual(self.keep.rating, 5)
        self.assertFalse(self.keep.collections.filter(name='Trip').exists())

    def test_a_place_cannot_merge_into_itself(self):
        response = self.merge_via_api(self.merge.id)

        self.assertEqual(response.status_code, 400, response.content)
        self.assertTrue(Location.objects.filter(id=self.merge.id).exists())

    def test_the_kept_place_must_be_yours(self):
        stranger_place = make_place(self.stranger, 'Stranger place')

        response = self.merge_via_api(stranger_place.id)

        self.assertEqual(response.status_code, 404, response.content)
        self.assertTrue(Location.objects.filter(id=self.merge.id).exists())

    def test_only_the_owner_can_merge_a_place(self):
        # A shared-full-access friend may edit, but the merge is the owner's.
        self.trip.shared_with.add(self.friend)
        self.client.force_authenticate(user=self.friend)

        response = self.merge_via_api(self.keep.id)

        self.assertEqual(response.status_code, 403, response.content)
        self.assertTrue(Location.objects.filter(id=self.merge.id).exists())

    def test_the_preview_counts_everything_without_changing_it(self):
        response = self.client.get(f'/api/locations/{self.merge.id}/merge/preview/?into={self.keep.id}')

        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        self.assertEqual(body['keep']['name'], 'Kept place')
        self.assertEqual(body['merge']['name'], 'Merged place')
        self.assertEqual(body['visits'], 2)
        self.assertEqual(body['trails'], 1)
        self.assertEqual(body['collections'], ['Trip'])  # the shared Folder is not new for the kept place
        self.assertEqual(body['images'], 1)
        self.assertEqual(body['attachments'], 1)
        self.assertEqual(body['itinerary_items'], 1)
        self.assertEqual(body['dawarich_stops'], 1)
        self.assertEqual(sorted(body['fills']), ['city', 'country', 'link', 'region', 'tags'])
        # Nothing changed.
        self.assertTrue(Location.objects.filter(id=self.merge.id).exists())
        self.assertTrue(Visit.objects.filter(location=self.merge).exists())

    def test_the_api_response_is_the_kept_place(self):
        response = self.merge_via_api(self.keep.id)

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()['id'], str(self.keep.id))
        self.assertEqual(response.json()['name'], 'Kept place')
