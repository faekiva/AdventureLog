"""Given a place, when its owner marks it as a daily place, then the flag is saved and returned."""

from rest_framework.test import APITestCase

from adventures.models import Location
from users.models import CustomUser


class LocationDailyPlaceTests(APITestCase):
    def setUp(self):
        self.owner = CustomUser.objects.create_user(
            username='daily-place-owner', email='daily-owner@example.com', password='testpassword123'
        )
        self.location = Location.objects.create(user=self.owner, name='Large Building')
        self.url = f'/api/locations/{self.location.id}/'
        self.client.force_authenticate(user=self.owner)

    def test_the_owner_marks_a_place_as_a_daily_place_and_reads_it_back(self):
        # Given a place that is not a daily place
        self.assertFalse(self.location.is_daily_place)

        # When the owner marks it as a daily place
        response = self.client.patch(self.url, {'is_daily_place': True}, format='json')

        # Then the flag is saved and returned by the API
        self.assertEqual(response.status_code, 200, response.content)
        self.location.refresh_from_db()
        self.assertTrue(self.location.is_daily_place)
        self.assertTrue(response.json()['is_daily_place'])
        retrieved = self.client.get(self.url)
        self.assertTrue(retrieved.json()['is_daily_place'])

    def test_another_user_cannot_mark_someone_elses_place_as_a_daily_place(self):
        # Given another user
        other = CustomUser.objects.create_user(
            username='daily-place-other', email='daily-other@example.com', password='testpassword123'
        )
        self.client.force_authenticate(user=other)

        # When they try to mark the place
        response = self.client.patch(self.url, {'is_daily_place': True}, format='json')

        # Then it is refused and the place is unchanged
        self.assertIn(response.status_code, (403, 404))
        self.location.refresh_from_db()
        self.assertFalse(self.location.is_daily_place)
