"""
Visits are free: guests tip their guide if they wish. No page, email or form shows a price or a payment, and tour
pages no longer exist. Also checks the migration that moved bookings, reviews and enquiries from tours.
"""

import io
import re
from datetime import time, timedelta
from pathlib import Path

from django.apps import apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from .models import Booking, SiteSettings
from .tests import DataMixin

MONEY = re.compile(r'\bUSD\b|\bprices?\b|\bpayments?\b|\bunpaid\b', re.I)


class NoPricesOrPaymentsTests(DataMixin, TestCase):
    def setUp(self):
        cache.clear()
        self.morning = self.slot(capacity=10, days=7)
        self.booking = self.make_booking(status=Booking.Status.CONFIRMED)

    def assert_no_money(self, urls):
        for url in urls:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                found = MONEY.search(response.content.decode())
                self.assertIsNone(found, found and found.group())

    def test_public_and_client_pages(self):
        public = [reverse(name) for name in ('home', 'destinations', 'about', 'details', 'faq', 'contact', 'login',
                                             'register')]
        public += [self.destination.get_absolute_url(), reverse('visit_calendar', args=[self.destination.slug])]
        self.assert_no_money(public)
        self.client.force_login(self.user)
        book = f"{reverse('book_destination', args=[self.destination.slug])}?schedule={self.morning.pk}"
        self.assert_no_money([reverse('dashboard'), reverse('booking_history'), reverse('my_reviews'),
                              reverse('notifications'), self.booking.get_absolute_url(), book])

    def test_control_panel_pages(self):
        self.client.force_login(self.staff)
        names = ['admin_dashboard', 'admin_bookings', 'admin_calendar', 'admin_schedules', 'admin_scheduling',
                 'admin_customers', 'admin_inquiries', 'admin_activity', 'site_settings', 'contact_manage',
                 'email_center', 'content_index', 'policies_manage', 'notifications', 'ai_analytics']
        urls = [reverse(name) for name in names]
        urls += [reverse('admin_booking_edit', args=[self.booking.pk]), self.booking.get_absolute_url(),
                 reverse('content_new', args=['destinations'])]
        self.assert_no_money(urls)

    def test_booking_emails_say_the_visit_is_free(self):
        site = SiteSettings.load()
        site.staff_notification_email = 'desk@example.com'
        site.save()
        self.client.force_login(self.other)
        self.client.post(reverse('book_destination', args=[self.destination.slug]),
                         self.booking_form_data(schedule=self.morning.pk))
        self.assertGreaterEqual(len(mail.outbox), 2)
        for message in mail.outbox:
            self.assertIsNone(MONEY.search(message.body), message.subject)
        client_mail = [m for m in mail.outbox if 'amina@example.com' in m.to]
        self.assertIn('The visit is free', client_mail[0].body)

    def test_the_models_and_templates_are_gone(self):
        names = {model.__name__ for model in apps.get_app_config('Tour_travels').get_models()}
        self.assertFalse(names & {'TourPackage', 'TourPhoto', 'Category', 'Payment'})
        fields = {field.name for field in Booking._meta.get_fields()}
        self.assertFalse(fields & {'package', 'total_price', 'payment_status', 'payments'})
        for template in (Path(settings.BASE_DIR) / 'Tour_travels' / 'templates').rglob('*.html'):
            found = MONEY.search(io.open(template, encoding='utf-8').read())
            self.assertIsNone(found, f'{template.name}: {found and found.group()}')

    def test_payment_addresses_are_gone(self):
        self.client.force_login(self.staff)
        for url in ['/payments/', '/manage/payments/', f'/manage/bookings/{self.booking.pk}/payments/']:
            self.assertEqual(self.client.get(url).status_code, 404)


class MoveToursToDestinationsTests(TransactionTestCase):
    """Runs the real migrations on old data: tours become destinations and nothing guests made is lost."""

    BEFORE = [('Tour_travels', '0019_storedfile')]
    AFTER = [('Tour_travels', '0025_two_visits_a_day')]

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_bookings_reviews_and_enquiries_move(self):
        executor = MigrationExecutor(connection)
        executor.migrate(self.BEFORE)  # back to the tour tables (the test database is empty)
        old = executor.loader.project_state(self.BEFORE).apps
        get = lambda name: old.get_model('Tour_travels', name)  # noqa: E731
        user = get_user_model().objects.create_user('amina', 'amina@example.com', 'x')
        user_id = user.pk
        market = get('Destination').objects.create(name='Market', slug='market', description='d')
        lake = get('Destination').objects.create(name='Lake', slug='lake', description='d')
        tour = get('TourPackage').objects
        auto = tour.create(title='Visit Market', slug='visit-market', summary='s', description='d', price=20,
                           auto_for=market, min_guests=3, max_guests=6, start_location='Main gate')
        auto.destinations.add(market)
        both = tour.create(title='Two places', slug='two-places', summary='s', description='d', price=30)
        both.destinations.add(market, lake)
        alone = tour.create(title='No places', slug='no-places', summary='s', description='d', price=5)
        get('ScheduleRule').objects.create(package=auto, default_start=time(8), last_start=time(17),
                                           interval_hours=1, tour_hours=1)
        day = timezone.localdate() + timedelta(days=4)

        def book(package, hour, guests, reference):
            slot, _ = get('TourSchedule').objects.get_or_create(
                package=package, date=day, start_time=time(hour), defaults={'capacity': 6, 'group_only': True})
            slot.seats_booked += guests
            slot.save()
            return get('Booking').objects.create(
                reference=reference, user_id=user_id, package=package, schedule=slot, travel_date=day, guests=guests,
                total_price=1, full_name='A', email='a@example.com', phone='1', country='RW', status='confirmed')

        book(auto, 9, 3, 'ER000001')
        book(both, 9, 2, 'ER000002')   # the same guest, the same hour: both bookings stay
        book(both, 11, 2, 'ER000003')
        book(alone, 10, 2, 'ER000004')
        get('Review').objects.create(package=auto, user_id=user_id, rating=4, comment='first')
        get('Review').objects.create(package=both, user_id=user_id, rating=5, comment='second')
        get('Inquiry').objects.create(name='Q', email='q@example.com', message='m', package=both)
        get('Notification').objects.create(recipient_id=user_id, title='Payment status: Paid', message='Paid.')
        get('Notification').objects.create(recipient_id=user_id, title='Booking confirmed', message='See you.')

        executor = MigrationExecutor(connection)
        executor.migrate(self.AFTER)
        new = executor.loader.project_state(self.AFTER).apps
        get = lambda name: new.get_model('Tour_travels', name)  # noqa: E731

        bookings = {b.reference: b for b in get('Booking').objects.select_related('destination', 'schedule')}
        self.assertEqual({ref: b.destination.name for ref, b in bookings.items()},
                         {'ER000001': 'Market', 'ER000002': 'Market', 'ER000003': 'Market', 'ER000004': 'No places'})
        self.assertEqual([p.name for p in bookings['ER000003'].extra_places.all()], ['Lake'])
        self.assertIsNone(bookings['ER000002'].schedule)
        self.assertIn('Start time: 09:00', bookings['ER000002'].special_requests)
        for booking in bookings.values():
            if booking.schedule:
                self.assertEqual(booking.schedule.destination_id, booking.destination_id)
                self.assertEqual(booking.schedule.seats_booked, booking.guests)
        market = get('Destination').objects.get(slug='market')
        self.assertEqual((market.min_guests, market.max_guests, market.meeting_point), (3, 6, 'Main gate'))
        self.assertEqual(get('ScheduleRule').objects.get(destination=market).tour_hours, 3)
        self.assertTrue(get('ScheduleRule').objects.filter(destination__slug='lake').exists())
        self.assertFalse(get('Destination').objects.get(name='No places').is_active)
        review = get('Review').objects.get()
        self.assertEqual((review.destination_id, review.rating, review.comment), (market.pk, 5, 'second\n\nfirst'))
        self.assertEqual(get('Inquiry').objects.get().destination_id, market.pk)
        self.assertEqual([n.title for n in get('Notification').objects.all()], ['Booking confirmed'])
