"""A place counts as visited when it has a visit that started, or a visit with no date at all."""

from datetime import timedelta

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APITestCase

from adventures.models import Location, Visit
from adventures.utils.get_is_visited import is_location_visited
from users.models import CustomUser


class VisitedWithoutDateRuleTests(TestCase):
    def setUp(self):
        self.user = CustomUser.objects.create_user(
            username='visited-rule-user', email='visited-rule@example.com', password='testpassword123'
        )
        self.now = timezone.now()

    def place(self, *visits):
        location = Location.objects.create(user=self.user, name='Place')
        for visit in visits:
            Visit.objects.create(location=location, **visit)
        return location

    def test_undated_visit_makes_the_place_visited(self):
        # given a place with a visit that has no dates
        location = self.place({'start_date': None, 'end_date': None})

        # when the visited rule is evaluated
        visited = is_location_visited(location)

        # then the place counts as visited
        self.assertTrue(visited)

    def test_only_a_future_visit_leaves_the_place_not_visited(self):
        # given a place whose only visit is still ahead
        location = self.place({
            'start_date': self.now + timedelta(days=10),
            'end_date': self.now + timedelta(days=11),
        })

        # when the visited rule is evaluated
        visited = is_location_visited(location)

        # then the place is not visited
        self.assertFalse(visited)

    def test_past_visit_still_makes_the_place_visited(self):
        # given a place with a dated visit in the past
        location = self.place({
            'start_date': self.now - timedelta(days=5),
            'end_date': self.now - timedelta(days=4),
        })

        # when the visited rule is evaluated
        visited = is_location_visited(location)

        # then the place counts as visited, as before
        self.assertTrue(visited)

    def test_visit_with_only_a_past_end_date_is_visited(self):
        # given a place with a visit that has an end date in the past and no start date
        location = self.place({'start_date': None, 'end_date': self.now - timedelta(days=5)})

        # when the visited rule is evaluated
        visited = is_location_visited(location)

        # then the place counts as visited
        self.assertTrue(visited)

    def test_visit_with_only_a_future_end_date_is_not_visited(self):
        # given a place with a visit that has an end date still ahead and no start date
        location = self.place({'start_date': None, 'end_date': self.now + timedelta(days=5)})

        # when the visited rule is evaluated
        visited = is_location_visited(location)

        # then the place is not visited
        self.assertFalse(visited)

    def test_place_without_visits_is_not_visited(self):
        # given a place with no visits
        location = self.place()

        # when the visited rule is evaluated
        visited = is_location_visited(location)

        # then the place is not visited
        self.assertFalse(visited)


class VisitedWithoutDateApiTests(APITestCase):
    def setUp(self):
        self.user = CustomUser.objects.create_user(
            username='visited-api-user', email='visited-api@example.com', password='testpassword123'
        )
        self.client.force_authenticate(user=self.user)
        self.now = timezone.now()

    def place(self, name, *visits):
        location = Location.objects.create(user=self.user, name=name)
        for visit in visits:
            Visit.objects.create(location=location, **visit)
        return location

    def list_names(self, query):
        response = self.client.get(f'/api/locations/?{query}')
        self.assertEqual(response.status_code, 200, response.content)
        return [row['name'] for row in response.json()['results']], response.json()

    def test_undated_visit_is_created_and_the_place_is_listed_as_visited(self):
        # given a place with no visits
        location = self.place('Date unknown place')

        # when an undated visit is created through the API
        response = self.client.post(
            '/api/visits/',
            {'location': str(location.id), 'start_date': None, 'end_date': None},
            format='json',
        )

        # then the visit is stored with no dates and the place is visited
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()['start_date'], None)
        self.assertEqual(response.json()['end_date'], None)
        visited_names, payload = self.list_names('is_visited=true')
        self.assertIn('Date unknown place', visited_names)
        self.assertEqual(payload['visited_count'], 1)

    def test_place_with_only_a_future_visit_is_listed_as_not_visited(self):
        # given a place whose only visit is still ahead
        self.place(
            'Future place',
            {'start_date': self.now + timedelta(days=10), 'end_date': self.now + timedelta(days=11)},
        )

        # when the locations list is filtered by visited status
        visited_names, _ = self.list_names('is_visited=true')
        not_visited_names, _ = self.list_names('is_visited=false')

        # then the place is only in the not visited list
        self.assertNotIn('Future place', visited_names)
        self.assertIn('Future place', not_visited_names)

    def test_undated_visit_counts_in_stats_and_dashboard(self):
        # given a place with an undated visit
        self.place('Date unknown place', {'start_date': None, 'end_date': None})

        # when the dashboard is read
        response = self.client.get('/api/dashboard/')

        # then the visited place count and the recent places include it
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()
        self.assertEqual(data['stats']['visited_location_count'], 1)
        self.assertEqual([row['name'] for row in data['recent_locations']], ['Date unknown place'])
