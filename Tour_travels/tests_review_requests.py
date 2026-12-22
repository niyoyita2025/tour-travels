"""Automatic review requests: guests are asked once, after their tour has taken place."""

import io
from datetime import timedelta
from unittest import mock

from django.core import mail
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from .forms import NotificationSettingsForm
from .models import Booking, Notification, Review, SiteSettings, TourPackage
from .reminders import _LAST_RUN_KEY, run_if_due
from .review_requests import send_due_review_requests
from .tests import DataMixin


def yesterday():
    return timezone.localdate() - timedelta(days=1)


class ReviewRequestTests(DataMixin, TestCase):
    def setUp(self):
        cache.clear()

    def test_guest_is_asked_once_after_the_tour(self):
        booking = self.make_booking(status=Booking.Status.CONFIRMED, travel_date=yesterday())
        self.assertEqual(send_due_review_requests(), 1)
        self.assertEqual(mail.outbox[-1].to, ['amina@example.com'])
        self.assertEqual(mail.outbox[-1].subject, 'How was Kigali Highlights?')
        self.assertIn('Thank you for taking Kigali Highlights with us', mail.outbox[-1].body)
        self.assertTrue(Notification.objects.filter(
            recipient=self.user, link=f'{self.package.get_absolute_url()}#write-review').exists())
        booking.refresh_from_db()
        self.assertIsNotNone(booking.review_requested_at)
        self.assertEqual(send_due_review_requests(), 0)  # never twice

    def test_completed_tours_are_asked_too(self):
        self.make_booking(status=Booking.Status.COMPLETED, travel_date=yesterday())
        self.assertEqual(send_due_review_requests(), 1)

    def test_tours_not_yet_taken_place_are_not_asked(self):
        today = self.make_booking(status=Booking.Status.CONFIRMED, travel_date=timezone.localdate())
        later = self.make_booking(status=Booking.Status.CONFIRMED)
        self.assertEqual(send_due_review_requests(), 0)
        today.refresh_from_db()
        later.refresh_from_db()
        self.assertIsNone(today.review_requested_at)
        self.assertIsNone(later.review_requested_at)

    def test_old_tours_are_not_asked_so_going_live_sends_no_backlog(self):
        old = self.make_booking(status=Booking.Status.COMPLETED, travel_date=timezone.localdate() - timedelta(days=30))
        self.assertEqual(send_due_review_requests(), 0)
        old.refresh_from_db()
        self.assertIsNone(old.review_requested_at)

    def test_only_confirmed_or_completed_bookings_are_asked(self):
        self.make_booking(status=Booking.Status.PENDING, travel_date=yesterday())
        self.make_booking(status=Booking.Status.CANCELLED, travel_date=yesterday())
        self.make_booking(status=Booking.Status.EXPIRED, travel_date=yesterday())
        self.assertEqual(send_due_review_requests(), 0)
        self.assertEqual(len(mail.outbox), 0)

    def test_guest_who_already_reviewed_the_tour_is_not_asked(self):
        booking = self.make_booking(status=Booking.Status.CONFIRMED, travel_date=yesterday())
        Review.objects.create(package=self.package, user=self.user, rating=5, comment='Lovely day.')
        self.assertEqual(send_due_review_requests(), 0)
        booking.refresh_from_db()
        self.assertIsNotNone(booking.review_requested_at)  # checked once, not checked again

    def test_guest_is_asked_once_per_tour_even_with_two_bookings(self):
        self.make_booking(status=Booking.Status.CONFIRMED, travel_date=yesterday())
        self.make_booking(status=Booking.Status.COMPLETED, travel_date=yesterday() - timedelta(days=3))
        self.assertEqual(send_due_review_requests(), 1)
        self.assertEqual(len(mail.outbox), 1)

    def test_guest_is_asked_about_each_tour_they_took(self):
        evening = TourPackage.objects.create(
            title='Kigali Evening', summary='Evening tour', description='Evening.', price=self.package.price,
            max_guests=4, category=self.category)
        self.make_booking(status=Booking.Status.CONFIRMED, travel_date=yesterday())
        self.make_booking(status=Booking.Status.CONFIRMED, travel_date=yesterday(), package=evening)
        self.assertEqual(send_due_review_requests(), 2)

    def test_switched_off_requests_are_not_sent(self):
        self.make_booking(status=Booking.Status.CONFIRMED, travel_date=yesterday())
        site = SiteSettings.load()
        site.send_review_requests = False
        site.save()
        self.assertEqual(send_due_review_requests(), 0)
        self.assertEqual(len(mail.outbox), 0)

    def test_a_failed_email_is_tried_again(self):
        booking = self.make_booking(status=Booking.Status.CONFIRMED, travel_date=yesterday())
        with mock.patch('django.core.mail.EmailMultiAlternatives.send', side_effect=OSError('down')):
            self.assertEqual(send_due_review_requests(), 0)
        booking.refresh_from_db()
        self.assertIsNone(booking.review_requested_at)
        self.assertEqual(send_due_review_requests(), 1)

    def test_command_sends_review_requests(self):
        self.make_booking(status=Booking.Status.CONFIRMED, travel_date=yesterday())
        out = io.StringIO()
        call_command('send_review_requests', stdout=out)
        self.assertIn('Sent 1 review request(s).', out.getvalue())

    def test_a_visit_runs_the_requests_when_they_are_due(self):
        self.make_booking(status=Booking.Status.CONFIRMED, travel_date=yesterday())
        cache.delete(_LAST_RUN_KEY)
        run_if_due()
        self.assertEqual(len(mail.outbox), 1)

    def test_the_setting_is_on_the_email_settings_form(self):
        self.assertIn('send_review_requests', NotificationSettingsForm.Meta.fields)
