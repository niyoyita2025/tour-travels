"""
Hourly start times: every tour runs every hour from 08:00 to 17:00, and each hour is taken by the first group
that books it. The next guest sees that hour as Booked and is offered the next free hour.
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
from .models import ActivityLog, Booking, ScheduleRule, TourPackage, TourSchedule
from .tests import DataMixin

GUEST = {'full_name': 'Amina K', 'email': 'amina@example.com', 'phone': '+250700000000', 'country': 'Rwanda'}


class HourlyTimetableTests(DataMixin, TestCase):
    def setUp(self):
        cache.clear()
        scheduling.use_hourly_timetable(self.package)
        self.day = timezone.localdate() + timedelta(days=3)

    def hour(self, hour):
        return TourSchedule.objects.get(package=self.package, date=self.day, start_time=clock(hour, 0))

    def book(self, hour, user=None):
        return create_booking(user=user or self.user, schedule=self.hour(hour), guests=2, duration_hours=1,
                              status=Booking.Status.CONFIRMED, **GUEST)

    def day_entry(self):
        return next(day for day in hours_by_day(self.package, days=10) if day['date'] == self.day)

    def test_every_hour_from_8_to_17_is_open_for_one_group(self):
        rule = ScheduleRule.objects.get(package=self.package)
        self.assertEqual((rule.interval_hours, rule.tour_hours), (1, 1))
        hours = TourSchedule.objects.filter(package=self.package, date=self.day).order_by('start_time')
        self.assertEqual([slot.start_time.hour for slot in hours], list(range(8, 18)))
        self.assertTrue(all(slot.group_only for slot in hours))

    def test_a_booked_hour_is_shown_as_booked_and_the_next_hour_is_offered(self):
        self.book(8)
        entry = self.day_entry()
        states = {item['slot'].start_time.hour: item['state'] for item in entry['hours']}
        self.assertEqual(states[8], 'taken')
        self.assertEqual(states[9], 'free')
        self.assertEqual(entry['next_free']['slot'].start_time, clock(9, 0))

    def test_a_second_group_cannot_take_an_hour_already_booked(self):
        self.book(10)
        with self.assertRaises(BookingUnavailable):
            self.book(10, user=self.other)
        self.book(11, user=self.other)  # the next hour is fine
        self.assertEqual(Booking.objects.filter(travel_date=self.day).count(), 2)

    def test_the_tour_page_greys_out_booked_hours_and_links_free_ones(self):
        self.book(8)
        page = self.client.get(self.package.get_absolute_url())
        self.assertContains(page, 'Choose your day and hour')
        self.assertContains(page, 'hour-chip is-taken')
        self.assertContains(page, f"{reverse('book_package', args=[self.package.slug])}?schedule={self.hour(9).pk}")
        self.assertNotContains(page, f"?schedule={self.hour(8).pk}\"")

    def test_shared_sessions_without_bookings_are_replaced(self):
        tour = TourPackage.objects.create(title='Old style', summary='s', description='d', price=10, max_guests=4)
        TourSchedule.objects.create(package=tour, date=self.day, start_time=clock(9, 0), capacity=2)
        booked = TourSchedule.objects.create(package=tour, date=self.day, start_time=clock(17, 0), capacity=2)
        create_booking(user=self.user, schedule=booked, guests=2, duration_hours=1,
                       status=Booking.Status.CONFIRMED, **GUEST)
        self.assertTrue(scheduling.use_hourly_timetable(tour))
        self.assertTrue(TourSchedule.objects.filter(pk=booked.pk).exists())  # a booked session is kept
        nine = TourSchedule.objects.get(package=tour, date=self.day, start_time=clock(9, 0))
        self.assertTrue(nine.group_only)

    def test_a_tour_with_its_own_timetable_is_left_alone(self):
        self.assertFalse(scheduling.use_hourly_timetable(self.package))


class HourlyCommandTests(DataMixin, TestCase):
    def test_the_command_runs_once(self):
        out = StringIO()
        call_command('use_hourly_start_times', stdout=out)
        self.assertIn('1 tour(s)', out.getvalue())
        self.assertTrue(ScheduleRule.objects.filter(package=self.package).exists())
        self.assertTrue(ActivityLog.objects.filter(action='timetable.hourly').exists())

        ScheduleRule.objects.filter(package=self.package).delete()  # staff turned the timetable off
        again = StringIO()
        call_command('use_hourly_start_times', stdout=again)
        self.assertIn('already', again.getvalue())
        self.assertFalse(ScheduleRule.objects.filter(package=self.package).exists())


class NewTourTests(DataMixin, TestCase):
    def test_a_tour_added_in_the_control_panel_opens_hourly_start_times(self):
        self.client.force_login(self.staff)
        response = self.client.get(reverse('content_new', args=['tours']))
        form = response.context['form']
        data = {}
        for name, field in form.fields.items():
            value = form.initial.get(name, field.initial)
            if value is None or value is False:
                continue
            data[name] = value.pk if hasattr(value, 'pk') else value
        data.update({'title': 'Sunset walk', 'summary': 'Evening walk', 'description': 'A walk.',
                     'price': '20', 'min_guests': 2, 'max_guests': 6, 'duration_days': 1, 'action': 'publish'})
        response = self.client.post(reverse('content_new', args=['tours']), data, follow=True)
        tour = TourPackage.objects.filter(title='Sunset walk').first()
        self.assertIsNotNone(tour, response.content.decode()[:3000])
        self.assertTrue(ScheduleRule.objects.filter(package=tour).exists())
        self.assertTrue(TourSchedule.objects.filter(package=tour, group_only=True).exists())
