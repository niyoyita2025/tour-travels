"""
Hourly start times: a destination can be booked every hour from 08:00 to 17:00. A visit lasts 3 hours, so once a
group books an hour, the hours of its visit show as Booked and the next guest is offered the next free hour.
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

    def test_every_hour_from_8_to_17_is_open_for_one_group(self):
        rule = ScheduleRule.objects.get(destination=self.destination)
        self.assertEqual((rule.interval_hours, rule.tour_hours), (1, 3))
        hours = TourSchedule.objects.filter(destination=self.destination, date=self.day).order_by('start_time')
        self.assertEqual([slot.start_time.hour for slot in hours], list(range(8, 18)))
        self.assertTrue(all(slot.group_only for slot in hours))

    def test_a_booked_hour_is_shown_as_booked_and_the_next_hour_is_offered(self):
        self.book(8)
        entry = self.day_entry()
        states = {item['slot'].start_time.hour: item['state'] for item in entry['hours']}
        self.assertEqual([states[h] for h in (8, 9, 10, 11)], ['taken', 'taken', 'taken', 'free'])  # a 3-hour visit
        self.assertEqual(entry['next_free']['slot'].start_time, clock(11, 0))

    def test_a_second_group_cannot_take_an_hour_already_booked(self):
        self.book(10)
        with self.assertRaises(BookingUnavailable):
            self.book(10, user=self.other)
        with self.assertRaises(BookingUnavailable):
            self.book(12, user=self.other)  # the first group is still visiting
        self.book(13, user=self.other)  # their three hours are over
        self.assertEqual(Booking.objects.filter(travel_date=self.day).count(), 2)

    def test_the_page_greys_out_booked_hours_and_links_free_ones(self):
        self.book(8)
        page = self.client.get(self.destination.get_absolute_url())
        self.assertContains(page, 'Pick a date, then an hour')
        self.assertContains(page, 'hour-chip is-taken')
        self.assertContains(page, f"{reverse('book_destination', args=[self.destination.slug])}?schedule={self.hour(11).pk}")
        self.assertNotContains(page, f"?schedule={self.hour(8).pk}\"")

    def test_the_page_has_a_booking_calendar_marking_free_and_full_dates(self):
        for hour in range(8, 18, 3):  # 08:00, 11:00, 14:00, 17:00 cover the whole day
            self.book(hour, user=self.user if hour % 2 else self.other)
        page = self.client.get(self.destination.get_absolute_url())
        self.assertContains(page, 'data-book-cal')
        full = self.day.isoformat()
        self.assertContains(page, 'book-cal-day is-full')
        self.assertNotContains(page, f'data-pick="{full}"')  # a fully booked date cannot be picked
        free_day = self.day + timedelta(days=1)
        self.assertContains(page, f'data-pick="{free_day.isoformat()}"')
        self.assertContains(page, f'id="day-{free_day.isoformat()}"')  # its hours, shown when it is picked
        months = page.context['booking_months']
        self.assertEqual(months[0]['label'], timezone.localdate().strftime('%B %Y'))
        self.assertGreaterEqual(sum(month['free_days'] for month in months), 28)

    def test_a_booked_visit_closes_its_hours_at_every_place(self):
        scheduling.use_hourly_timetable(self.place)
        self.book(8)  # 08:00 to 11:00 at the first place
        other = lambda hour: TourSchedule.objects.get(destination=self.place, date=self.day,  # noqa: E731
                                                      start_time=clock(hour, 0))
        with self.assertRaises(BookingUnavailable):
            create_booking(user=self.other, schedule=other(9), guests=2, duration_hours=3,
                           status=Booking.Status.CONFIRMED, **GUEST)
        entry = next(day for day in hours_by_day(self.place, days=10) if day['date'] == self.day)
        states = {item['slot'].start_time.hour: item['state'] for item in entry['hours']}
        self.assertEqual([states[h] for h in (8, 9, 10, 11)], ['taken', 'taken', 'taken', 'free'])
        page = self.client.get(self.place.get_absolute_url())
        self.assertNotContains(page, f'?schedule={other(8).pk}"')
        create_booking(user=self.other, schedule=other(11), guests=2, duration_hours=3,
                       status=Booking.Status.CONFIRMED, **GUEST)  # the guide is free again at 11:00

    def test_a_cancelled_visit_frees_its_hours_again(self):
        booking = self.book(8)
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
        self.assertGreater(count, 200)
        call_command('open_destination_times', stdout=out)
        self.assertEqual(TourSchedule.objects.filter(destination=self.destination).count(), count)

    def test_a_place_whose_timetable_staff_stopped_stays_stopped(self):
        call_command('open_destination_times', stdout=StringIO())
        self.assertFalse(ScheduleRule.objects.filter(destination=self.place).exists())
        self.assertFalse(TourSchedule.objects.filter(destination=self.place).exists())
