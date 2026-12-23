"""
Two visits a day at every place: 09:00 and 14:00. A visit lasts 3 hours, and there is one guide, so once a group
books a time it shows as Booked at every place and the next guest takes the other visit of the day.
"""

from datetime import time as clock
from datetime import timedelta
from io import StringIO

from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from . import scheduling
from .bookings import BookingUnavailable, create_booking
from .calendar_service import hours_by_day
from .models import Booking, Destination, ScheduleRule, TourSchedule
from .tests import DataMixin

GUEST = {'full_name': 'Amina K', 'email': 'amina@example.com', 'phone': '+250700000000', 'country': 'Rwanda'}


class HourlyTimetableTests(DataMixin, TestCase):
    def setUp(self):
        cache.clear()
        scheduling.use_hourly_timetable(self.destination)
        self.day = timezone.localdate() + timedelta(days=3)

    def hour(self, hour):
        return TourSchedule.objects.get(destination=self.destination, date=self.day, start_time=clock(hour, 0))

    def book(self, hour, user=None):
        return create_booking(user=user or self.user, schedule=self.hour(hour), guests=2, duration_hours=3,
                              status=Booking.Status.CONFIRMED, **GUEST)

    def day_entry(self):
        return next(day for day in hours_by_day(self.destination, days=10) if day['date'] == self.day)

    def test_each_day_has_two_visits_at_9_and_14(self):
        rule = ScheduleRule.objects.get(destination=self.destination)
        self.assertEqual((rule.interval_hours, rule.tour_hours), (5, 3))
        hours = TourSchedule.objects.filter(destination=self.destination, date=self.day).order_by('start_time')
        self.assertEqual([slot.start_time for slot in hours], [clock(9, 0), clock(14, 0)])
        self.assertTrue(all(slot.group_only for slot in hours))

    def test_a_booked_visit_is_shown_as_booked_and_the_other_is_offered(self):
        self.book(9)
        entry = self.day_entry()
        states = {item['slot'].start_time.hour: item['state'] for item in entry['hours']}
        self.assertEqual(states, {9: 'taken', 14: 'free'})
        self.assertEqual(entry['next_free']['slot'].start_time, clock(14, 0))

    def test_a_second_group_cannot_take_a_visit_already_booked(self):
        self.book(9)
        with self.assertRaises(BookingUnavailable):
            self.book(9, user=self.other)
        self.book(14, user=self.other)
        self.assertEqual(Booking.objects.filter(travel_date=self.day).count(), 2)

    def test_the_page_greys_out_booked_times_and_links_free_ones(self):
        self.book(9)
        page = self.client.get(self.destination.get_absolute_url())
        self.assertContains(page, 'Pick a date, then 09:00 or 14:00')
        self.assertContains(page, 'hour-chip is-taken')
        self.assertContains(page, f"{reverse('book_destination', args=[self.destination.slug])}?schedule={self.hour(14).pk}")
        self.assertNotContains(page, f"?schedule={self.hour(9).pk}\"")

    def test_the_calendars_count_visits_left_out_of_two(self):
        self.book(9)
        page = self.client.get(self.destination.get_absolute_url())
        cell = f'data-pick="{self.day.isoformat()}"'
        self.assertContains(page, cell)
        html = page.content.decode()
        self.assertIn('<small>1 left</small>', html[html.index(cell):html.index(cell) + 400])
        self.assertContains(page, '<small>2 left</small>')
        month = self.client.get(reverse('visit_calendar', args=[self.destination.slug]),
                                {'month': self.day.strftime('%Y-%m'), 'date': self.day.isoformat()})
        self.assertContains(month, '1 of 2 visits left')
        self.assertNotContains(month, 'seats left')

    def test_the_page_has_a_booking_calendar_marking_free_and_full_dates(self):
        self.book(9)
        self.book(14, user=self.other)
        page = self.client.get(self.destination.get_absolute_url())
        self.assertContains(page, 'data-book-cal')
        self.assertContains(page, 'book-cal-day is-full')
        self.assertNotContains(page, f'data-pick="{self.day.isoformat()}"')  # a fully booked date cannot be picked
        free_day = self.day + timedelta(days=1)
        self.assertContains(page, f'data-pick="{free_day.isoformat()}"')
        self.assertContains(page, f'id="day-{free_day.isoformat()}"')  # its times, shown when it is picked
        months = page.context['booking_months']
        self.assertEqual(months[0]['label'], timezone.localdate().strftime('%B %Y'))
        self.assertGreaterEqual(sum(month['free_days'] for month in months), 28)

    def test_a_booked_visit_closes_that_time_at_every_place(self):
        scheduling.use_hourly_timetable(self.place)
        self.book(9)
        other = lambda hour: TourSchedule.objects.get(destination=self.place, date=self.day,  # noqa: E731
                                                      start_time=clock(hour, 0))
        with self.assertRaises(BookingUnavailable):
            create_booking(user=self.other, schedule=other(9), guests=2, duration_hours=3,
                           status=Booking.Status.CONFIRMED, **GUEST)
        entry = next(day for day in hours_by_day(self.place, days=10) if day['date'] == self.day)
        states = {item['slot'].start_time.hour: item['state'] for item in entry['hours']}
        self.assertEqual(states, {9: 'taken', 14: 'free'})
        page = self.client.get(self.place.get_absolute_url())
        self.assertNotContains(page, f'?schedule={other(9).pk}"')
        create_booking(user=self.other, schedule=other(14), guests=2, duration_hours=3,
                       status=Booking.Status.CONFIRMED, **GUEST)  # the guide is free again in the afternoon

    def test_a_cancelled_visit_frees_its_time_again(self):
        booking = self.book(9)
        from .bookings import set_booking_status
        set_booking_status(booking, Booking.Status.CANCELLED)
        self.book(9, user=self.other)

    def test_shared_sessions_without_bookings_are_replaced(self):
        tour = Destination.objects.create(name='Old style', summary='s', description='d', max_guests=4)
        TourSchedule.objects.create(destination=tour, date=self.day, start_time=clock(9, 0), capacity=2)
        booked = TourSchedule.objects.create(destination=tour, date=self.day, start_time=clock(17, 0), capacity=2)
        create_booking(user=self.user, schedule=booked, guests=2, duration_hours=1,
                       status=Booking.Status.CONFIRMED, **GUEST)
        self.assertTrue(scheduling.use_hourly_timetable(tour))
        self.assertTrue(TourSchedule.objects.filter(pk=booked.pk).exists())  # a booked session is kept
        nine = TourSchedule.objects.get(destination=tour, date=self.day, start_time=clock(9, 0))
        self.assertTrue(nine.group_only)

    def test_a_tour_with_its_own_timetable_is_left_alone(self):
        self.assertFalse(scheduling.use_hourly_timetable(self.destination))


class OpenTimesCommandTests(DataMixin, TestCase):
    def test_the_deploy_command_opens_times_and_repeats_safely(self):
        scheduling.use_hourly_timetable(self.destination)
        TourSchedule.objects.all().delete()
        out = StringIO()
        call_command('open_destination_times', stdout=out)
        count = TourSchedule.objects.filter(destination=self.destination).count()
        self.assertGreater(count, 50)  # 09:00 and 14:00 on about 30 days
        call_command('open_destination_times', stdout=out)
        self.assertEqual(TourSchedule.objects.filter(destination=self.destination).count(), count)

    def test_a_place_whose_timetable_staff_stopped_stays_stopped(self):
        call_command('open_destination_times', stdout=StringIO())
        self.assertFalse(ScheduleRule.objects.filter(destination=self.place).exists())
        self.assertFalse(TourSchedule.objects.filter(destination=self.place).exists())
