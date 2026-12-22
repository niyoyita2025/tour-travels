"""
Prices are agreed directly between each client and the host. The website therefore shows no price to
visitors or clients (pages, emails, the travel assistant and filters). The host still sees amounts in the
control panel. Every tour takes at least 2 guests, and each open date has a morning and an evening session.
"""

import importlib
from datetime import time, timedelta

from django.apps import apps as django_apps
from django.core import mail
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Booking, SiteSettings, TourPackage, TourSchedule
from .tests import DataMixin

MIGRATION = 'Tour_travels.migrations.0016_morning_evening_sessions'


class PricesHiddenFromClientsTests(DataMixin, TestCase):
    def setUp(self):
        cache.clear()
        self.morning = self.slot(capacity=10, days=7)
        TourSchedule.objects.get_or_create(package=self.package, date=self.morning.date, start_time=time(17, 0),
                                           defaults={'capacity': 10})

    def test_public_and_client_pages_never_show_a_price(self):
        self.client.force_login(self.user)
        booking = self.make_booking(user=self.user, status=Booking.Status.CONFIRMED, guests=2)
        pages = [
            reverse('home'), reverse('packages'), self.package.get_absolute_url(),
            self.destination.get_absolute_url(), reverse('tour_calendar', args=[self.package.slug]),
            reverse('dashboard'), reverse('booking_history'), reverse('my_payments'), booking.get_absolute_url(),
        ]
        for url in pages:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                self.assertNotContains(response, 'USD')

    def test_the_tour_page_shows_no_price_block(self):
        response = self.client.get(self.package.get_absolute_url())
        self.assertNotContains(response, 'Price on request')
        self.assertNotContains(response, 'We agree the price, availability')
        self.assertNotContains(response, '35.00')

    def test_the_tours_page_cannot_filter_or_sort_by_price(self):
        response = self.client.get(reverse('packages'), {'min_price': '500', 'sort': 'price'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.package.title)  # the price filter is ignored, nothing is hidden by it

    def test_the_host_still_sees_amounts_in_the_control_panel(self):
        booking = self.make_booking(user=self.user, status=Booking.Status.CONFIRMED, guests=2)  # 2 x 35.00
        self.client.force_login(self.staff)
        self.assertContains(self.client.get(booking.get_absolute_url()), 'USD 70.00')
        self.assertContains(self.client.get(reverse('admin_dashboard')), 'USD')

    def test_client_emails_carry_no_price(self):
        self.client.force_login(self.user)
        self.client.post(reverse('book_package', args=[self.package.slug]),
                         self.booking_form_data(schedule=self.morning.pk, confirm='1'))
        self.assertTrue(Booking.objects.filter(user=self.user).exists())
        client_mail = [m for m in mail.outbox if 'amina@example.com' in m.to]
        self.assertTrue(client_mail)
        for message in client_mail:
            with self.subTest(subject=message.subject):
                self.assertNotIn('USD', message.body)
                self.assertNotIn('Total', message.body)

    def test_staff_alert_emails_carry_no_price(self):
        site = SiteSettings.load()
        site.staff_notification_email = 'desk@example.com'
        site.email_staff_on_booking = True
        site.save()
        self.client.force_login(self.user)
        self.client.post(reverse('book_package', args=[self.package.slug]),
                         self.booking_form_data(schedule=self.morning.pk, confirm='1'))
        staff_mail = [m for m in mail.outbox if 'desk@example.com' in m.to]
        self.assertTrue(staff_mail)
        for message in staff_mail:
            with self.subTest(subject=message.subject):
                self.assertNotIn('USD', message.body)
                self.assertNotIn('Total', message.body)

    def test_the_summary_before_booking_has_no_price(self):
        self.client.force_login(self.user)
        response = self.client.post(reverse('book_package', args=[self.package.slug]),
                                    self.booking_form_data(schedule=self.morning.pk, confirm=''))
        self.assertContains(response, 'Review your booking')
        self.assertNotContains(response, 'USD')


class MorningEveningSessionTests(DataMixin, TestCase):
    def setUp(self):
        cache.clear()
        self.day = self.slot(capacity=10, days=7).date
        TourSchedule.objects.get_or_create(package=self.package, date=self.day, start_time=time(17, 0),
                                           defaults={'capacity': 10})

    def test_the_calendar_offers_a_morning_and_an_evening_session(self):
        response = self.client.get(reverse('tour_calendar', args=[self.package.slug]),
                                   {'date': self.day.isoformat(), 'guests': 2})
        self.assertContains(response, '09:00')
        self.assertContains(response, '17:00')

    def test_guest_numbers_start_at_two(self):
        response = self.client.get(reverse('tour_calendar', args=[self.package.slug]), {'date': self.day.isoformat()})
        self.assertEqual(list(response.context['guest_options'])[0], 2)

    def test_a_single_guest_is_refused(self):
        self.client.force_login(self.user)
        schedule = TourSchedule.objects.get(package=self.package, date=self.day, start_time=time(9, 0))
        response = self.client.post(reverse('book_package', args=[self.package.slug]),
                                    self.booking_form_data(schedule=schedule.pk, guests=1))
        self.assertContains(response, 'at least 2 guests')
        self.assertFalse(Booking.objects.exists())

    def test_the_upgrade_gives_existing_tours_two_guests_and_both_sessions(self):
        migration = importlib.import_module(MIGRATION)
        TourPackage.objects.filter(pk=self.package.pk).update(min_guests=1, max_guests=4)
        day = timezone.localdate() + timedelta(days=5)
        TourSchedule.objects.filter(package=self.package).delete()
        TourSchedule.objects.create(package=self.package, date=day, start_time=time(9, 0), capacity=1)

        migration.morning_and_evening(django_apps, None)

        self.package.refresh_from_db()
        self.assertEqual(self.package.min_guests, 2)
        sessions = TourSchedule.objects.filter(package=self.package, date=day)
        self.assertEqual({s.start_time for s in sessions}, {time(9, 0), time(17, 0)})
        self.assertTrue(all(s.capacity >= 2 for s in sessions))

    def test_the_upgrade_gives_each_morning_and_evening_session_two_seats(self):
        migration = importlib.import_module('Tour_travels.migrations.0017_two_seats_per_session')
        day = timezone.localdate() + timedelta(days=5)
        TourSchedule.objects.filter(package=self.package).delete()
        free = TourSchedule.objects.create(package=self.package, date=day, start_time=time(9, 0), capacity=8)
        busy = TourSchedule.objects.create(package=self.package, date=day, start_time=time(17, 0), capacity=8)
        TourSchedule.objects.filter(pk=busy.pk).update(seats_booked=3)

        migration.two_seats_per_session(django_apps, None)

        free.refresh_from_db()
        busy.refresh_from_db()
        self.assertEqual(free.capacity, 2)
        self.assertEqual(busy.capacity, 3)  # keeps its 3 booked guests and is now full

    def test_the_upgrade_leaves_tours_with_an_automatic_timetable_alone(self):
        from .models import ScheduleRule
        migration = importlib.import_module(MIGRATION)
        TourSchedule.objects.filter(package=self.package).delete()
        ScheduleRule.objects.create(package=self.package, default_start=time(8, 0), last_start=time(17, 0))
        day = timezone.localdate() + timedelta(days=5)
        TourSchedule.objects.create(package=self.package, date=day, start_time=time(11, 0), capacity=4,
                                    group_only=True)

        migration.morning_and_evening(django_apps, None)

        self.assertFalse(TourSchedule.objects.filter(package=self.package, date=day, start_time=time(9, 0)).exists())
