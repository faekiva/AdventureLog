"""Given a day with visits and stops, when the user reviews it, then the day reads in order as it is known now."""

from datetime import datetime, timedelta, timezone

from django.contrib.gis.geos import Point
from rest_framework.test import APITestCase

from adventures.models import Location, Visit
from integrations.models import DawarichIgnoredSpot, DawarichStop
from integrations.services.dawarich import confirm_stop
from users.models import CustomUser

LAT = 41.8826
LON = -87.6226


def chicago(day, hour, minute=0):
    """A December wall clock time in Chicago (UTC-6)."""
    return datetime(2026, 12, day, hour, minute, tzinfo=timezone(timedelta(hours=-6)))


class DawarichDayTests(APITestCase):
    def setUp(self):
        self.user = CustomUser.objects.create_user(
            username='day-user', email='day@example.com', password='testpassword123'
        )
        self.client.force_authenticate(user=self.user)

    def place(self, name, user=None):
        return Location.objects.create(
            user=user or self.user, name=name, coordinates=Point(LON, LAT, srid=4326)
        )

    def stop(self, start, minutes=30, status=DawarichStop.PENDING, lat=LAT, user=None):
        return DawarichStop.objects.create(
            user=user or self.user, start_at=start, end_at=start + timedelta(minutes=minutes),
            latitude=lat, longitude=LON, status=status,
        )

    def entries(self, day='2026-12-19'):
        response = self.client.get(f'/api/integrations/dawarich/days/{day}/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['date'], day)
        return response.json()['entries']

    def summary(self, day='2026-12-19'):
        return [(entry['status'], entry['name']) for entry in self.entries(day)]

    def test_the_day_lists_visits_and_unconfirmed_stops_in_time_order(self):
        # Given a confirmed stop, a visit added by hand, a skipped stop and one still to review
        confirm_stop(self.user, self.stop(chicago(19, 9)), 'location', location_id=self.place('Cafe').id)
        self.stop(chicago(19, 11), status=DawarichStop.SKIPPED)
        pending = self.stop(chicago(19, 17))
        Visit.objects.create(
            location=self.place('Museum'), start_date=chicago(19, 13), end_date=chicago(19, 15)
        )

        # When the day is read
        entries = self.entries()

        # Then each shows once, in order, and the pending one can be opened by its stop id
        self.assertEqual(
            [(entry['status'], entry['name']) for entry in entries],
            [('visited', 'Cafe'), ('skipped', ''), ('visited', 'Museum'), ('pending', '')],
        )
        self.assertEqual(entries[3]['stop_id'], str(pending.id))
        self.assertAlmostEqual(entries[0]['latitude'], LAT)

    def test_the_day_follows_the_local_clock(self):
        # Given a stop at 11 pm Chicago time, already the next day in UTC, and one past midnight
        self.stop(chicago(19, 23))
        self.stop(chicago(20, 1))

        self.assertEqual(len(self.entries('2026-12-19')), 1)
        self.assertEqual(len(self.entries('2026-12-20')), 1)

    def test_a_stay_across_midnight_is_on_both_days_but_not_the_one_it_ends_before(self):
        self.stop(chicago(19, 22), minutes=180)
        self.stop(chicago(20, 22), minutes=120)

        self.assertEqual(len(self.entries('2026-12-19')), 1)
        self.assertEqual(len(self.entries('2026-12-20')), 2)
        self.assertEqual(self.entries('2026-12-21'), [])

    def test_all_day_visits_come_first_on_the_dates_they_cover(self):
        # Given a two-day visit saved as dates, which AdventureLog keeps at midnight UTC
        Visit.objects.create(
            location=self.place('Festival'),
            start_date=datetime(2026, 12, 19, tzinfo=timezone.utc),
            end_date=datetime(2026, 12, 20, tzinfo=timezone.utc),
        )
        self.stop(chicago(19, 8))

        self.assertEqual(self.entries('2026-12-18'), [])
        self.assertEqual(self.summary('2026-12-19'), [('visited', 'Festival'), ('pending', '')])
        self.assertTrue(self.entries('2026-12-19')[0]['all_day'])
        self.assertEqual(self.summary('2026-12-20'), [('visited', 'Festival')])
        self.assertEqual(self.entries('2026-12-21'), [])

    def test_a_pending_stop_inside_an_ignored_spot_reads_as_ignored(self):
        DawarichIgnoredSpot.objects.create(user=self.user, latitude=LAT, longitude=LON, radius_m=100)
        self.stop(chicago(19, 8))
        self.stop(chicago(19, 12), lat=LAT + 0.01)

        self.assertEqual(self.summary(), [('ignored', ''), ('pending', '')])

    def test_a_confirmed_stop_follows_what_happened_to_its_visit(self):
        # Given a confirmed stop whose visit was then deleted
        stop = self.stop(chicago(19, 9))
        confirm_stop(self.user, stop, 'location', location_id=self.place('Cafe').id).visit.delete()

        self.assertEqual(self.entries(), [])

    def test_undated_visits_and_other_people_stay_out(self):
        other = CustomUser.objects.create_user(
            username='someone-else', email='else@example.com', password='testpassword123'
        )
        self.stop(chicago(19, 9), user=other)
        Visit.objects.create(location=self.place('Theirs', user=other), start_date=chicago(19, 10))
        Visit.objects.create(location=self.place('Someday'))

        self.assertEqual(self.entries(), [])

    def test_something_that_is_not_a_date_is_refused(self):
        response = self.client.get('/api/integrations/dawarich/days/yesterday/')

        self.assertEqual(response.status_code, 400)
