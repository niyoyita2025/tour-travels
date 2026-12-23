"""
The administrator booking calendar: adding many dates in one step, opening and closing start times, and what
the calendar shows. Client contact details never appear on the calendar.
"""

from datetime import time, timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .bookings import create_booking
from .forms import matching_dates
from .models import TourSchedule
from .tests import DataMixin

ALL_DAYS = ['0', '1', '2', '3', '4', '5', '6']


def soon(days):
    return timezone.localdate() + timedelta(days=days)


class MatchingDatesTests(TestCase):
    def test_every_chosen_weekday_inside_the_range_is_returned_once(self):
        start = soon(1)
        dates = list(matching_dates(start, start + timedelta(days=13), ['0', '2']))  # Monday and Wednesday
        self.assertEqual(len(dates), 4)
        self.assertEqual(len(set(dates)), 4)
        self.assertTrue(all(day.weekday() in (0, 2) for day in dates))


class AddManyDatesTests(DataMixin, TestCase):
    def setUp(self):
        self.client.force_login(self.staff)
        self.start = soon(1)

    def post_dates(self, **overrides):
        data = {
            'destination': self.destination.pk,
            'start_date': self.start.isoformat(),
            'end_date': (self.start + timedelta(days=13)).isoformat(),
            'weekdays': ALL_DAYS,
            'start_times': ['09:00', '12:00'],
            'capacity': 8,
            'is_open': 'on',
        }
        data.update(overrides)
        return self.client.post(reverse('admin_schedule_bulk'), data)

    def test_every_date_is_created_at_every_chosen_start_time(self):
        response = self.post_dates()
        self.assertEqual(TourSchedule.objects.filter(destination=self.destination).count(), 14 * 2)
        self.assertEqual(TourSchedule.objects.filter(destination=self.destination, start_time=time(12, 0)).count(), 14)
        self.assertRedirects(response, f"{reverse('admin_calendar')}?place={self.destination.pk}&month={self.start:%Y-%m}",
                             fetch_redirect_response=False)

    def test_dates_that_already_exist_are_kept_and_reported(self):
        existing = TourSchedule.objects.create(destination=self.destination, date=self.start, start_time=time(9, 0), capacity=3)
        response = self.post_dates(end_date=self.start.isoformat(), start_times=['09:00'])
        self.assertContains(self.client.get(response.url), 'already existed')
        existing.refresh_from_db()
        self.assertEqual(existing.capacity, 3)  # left unchanged

    def test_a_range_with_no_days_chosen_creates_nothing(self):
        response = self.post_dates(weekdays=[])
        self.assertTemplateUsed(response, 'admin/calendar.html')
        self.assertContains(response, 'No dates were added')
        self.assertFalse(TourSchedule.objects.exists())

    def test_at_least_one_start_time_is_required(self):
        response = self.post_dates(start_times=[])
        self.assertEqual(response.status_code, 200)
        self.assertFalse(TourSchedule.objects.exists())

    def test_more_than_a_thousand_dates_at_once_is_refused(self):
        response = self.post_dates(
            end_date=(self.start + timedelta(days=300)).isoformat(),
            start_times=['06:00', '07:00', '08:00', '09:00', '10:00', '11:00', '12:00'])
        self.assertContains(response, 'Create at most 1000 at a time')
        self.assertFalse(TourSchedule.objects.exists())

    def test_a_start_date_in_the_past_is_refused(self):
        response = self.post_dates(start_date=(timezone.localdate() - timedelta(days=3)).isoformat())
        self.assertContains(response, 'today or later')
        self.assertFalse(TourSchedule.objects.exists())

    def test_the_end_date_must_not_be_before_the_start_date(self):
        response = self.post_dates(end_date=(self.start - timedelta(days=1)).isoformat())
        self.assertContains(response, 'must be after the start date')
        self.assertFalse(TourSchedule.objects.exists())

    def test_clients_cannot_add_dates(self):
        self.client.force_login(self.user)
        self.assertEqual(self.post_dates().status_code, 403)
        self.assertFalse(TourSchedule.objects.exists())


class CalendarPageTests(DataMixin, TestCase):
    def setUp(self):
        self.client.force_login(self.staff)
        self.day = soon(2)
        self.schedule = TourSchedule.objects.create(destination=self.destination, date=self.day, start_time=time(10, 0),
                                                    capacity=5)
        self.booking = create_booking(user=self.user, schedule=self.schedule, guests=2, duration_hours=3,
                                      full_name='Amina Test', email='amina-private@example.com',
                                      phone='+250788111222', country='Rwanda')

    def day_page(self):
        return self.client.get(reverse('admin_calendar'), {'month': self.day.strftime('%Y-%m'),
                                                           'date': self.day.isoformat()})

    def test_the_day_shows_the_booking_and_its_time_but_not_private_contact_details(self):
        response = self.day_page()
        self.assertContains(response, self.booking.reference)
        self.assertContains(response, '10:00')
        self.assertContains(response, 'Amina Test')
        self.assertNotContains(response, 'amina-private@example.com')
        self.assertNotContains(response, '+250788111222')

    def test_the_add_dates_form_is_on_the_calendar_page(self):
        response = self.day_page()
        self.assertContains(response, 'Add many dates')
        self.assertContains(response, 'name="start_times"')
        self.assertContains(response, 'name="weekdays"')
        self.assertContains(response, 'acal-form')

    def test_an_unknown_tour_filter_is_not_found(self):
        response = self.client.get(reverse('admin_calendar'), {'place': '999999'})
        self.assertEqual(response.status_code, 404)


class OpenCloseStartTimeTests(DataMixin, TestCase):
    def setUp(self):
        self.client.force_login(self.staff)
        self.schedule = TourSchedule.objects.create(destination=self.destination, date=soon(3), start_time=time(9, 0),
                                                    capacity=4)
        self.url = reverse('admin_schedule_toggle', args=[self.schedule.pk])
        self.calendar = f"{reverse('admin_calendar')}?place={self.destination.pk}"

    def test_closing_and_reopening_a_start_time_returns_to_the_calendar(self):
        response = self.client.post(self.url, {'next': self.calendar})
        self.assertRedirects(response, self.calendar, fetch_redirect_response=False)
        self.schedule.refresh_from_db()
        self.assertFalse(self.schedule.is_open)
        self.client.post(self.url, {'next': self.calendar})
        self.schedule.refresh_from_db()
        self.assertTrue(self.schedule.is_open)

    def test_a_next_address_on_another_site_is_ignored(self):
        response = self.client.post(self.url, {'next': 'https://example.com/steal'})
        self.assertRedirects(response, reverse('admin_calendar'), fetch_redirect_response=False)

    def test_only_administrators_can_change_it_and_only_by_post(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.post(self.url).status_code, 403)
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(self.url).status_code, 405)
        self.schedule.refresh_from_db()
        self.assertTrue(self.schedule.is_open)
