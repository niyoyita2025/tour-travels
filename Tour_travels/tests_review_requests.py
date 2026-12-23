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
from .models import Booking, Notification, Review, SiteSettings, Destination
from .reminders import _LAST_RUN_KEY, run_if_due
from .review_requests import send_due_review_requests
from .tests import DataMixin


def yesterday():
    return timezone.localdate() - timedelta(days=1)


class ReviewRequestTests(DataMixin, TestCase):
    def setUp(self):
        cache.clear()

    def test_guest_is_asked_once_after_the_visit(self):
        booking = self.make_booking(status=Booking.Status.CONFIRMED, travel_date=yesterday())
        self.assertEqual(send_due_review_requests(), 1)
        self.assertEqual(mail.outbox[-1].to, ['amina@example.com'])
        self.assertEqual(mail.outbox[-1].subject, 'How was Kimironko Market?')
        self.assertIn('Thank you for visiting Kimironko Market with us', mail.outbox[-1].body)
        self.assertTrue(Notification.objects.filter(
            recipient=self.user, link=f'{self.destination.get_absolute_url()}#write-review').exists())
        booking.refresh_from_db()
        self.assertIsNotNone(booking.review_requested_at)
        self.assertEqual(send_due_review_requests(), 0)  # never twice

    def test_completed_tours_are_asked_too(self):
        self.make_booking(status=Booking.Status.COMPLETED, travel_date=yesterday())
        self.assertEqual(send_due_review_requests(), 1)

    def test_tours_not_yet_taken_place_are_not_asked(self):
        today = self.make_booking(status=Booking.Status.CONFIRMED, travel_date=timezone.localdate())
        later = self.make_booking(status=Booking.Status.CONFIRMED)
        morning = timezone.make_aware(timezone.datetime.combine(timezone.localdate(), timezone.datetime.min.time())
                                      + timedelta(hours=10))  # today's 09:00 visit is still going on
        self.assertEqual(send_due_review_requests(now=morning), 0)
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
        Review.objects.create(destination=self.destination, user=self.user, rating=5, comment='Lovely day.')
        self.assertEqual(send_due_review_requests(), 0)
        booking.refresh_from_db()
        self.assertIsNotNone(booking.review_requested_at)  # checked once, not checked again

    def test_guest_is_asked_once_per_place_even_with_two_bookings(self):
        self.make_booking(status=Booking.Status.CONFIRMED, travel_date=yesterday())
        self.make_booking(status=Booking.Status.COMPLETED, travel_date=yesterday() - timedelta(days=3))
        self.assertEqual(send_due_review_requests(), 1)
        self.assertEqual(len(mail.outbox), 1)

    def test_guest_is_asked_about_each_place_they_took(self):
        evening = Destination.objects.create(
            name='Kigali Evening', description='Evening.', max_guests=4)
        self.make_booking(status=Booking.Status.CONFIRMED, travel_date=yesterday())
        self.make_booking(status=Booking.Status.CONFIRMED, travel_date=yesterday(), destination=evening)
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


class AutomaticReviewTests(DataMixin, TestCase):
    """Visits finish on their own, guests are asked to review as soon as the visit ends, and extra places count."""

    def setUp(self):
        cache.clear()
        from datetime import time as clock
        from .models import TourSchedule
        self.today = timezone.localdate()
        self.nine = TourSchedule.objects.create(destination=self.destination, date=self.today,
                                                start_time=clock(9, 0), capacity=10)

    def at(self, hour):
        return timezone.make_aware(timezone.datetime.combine(self.today, timezone.datetime.min.time())
                                   + timedelta(hours=hour))

    def test_a_visit_becomes_completed_and_is_asked_about_once_it_ends(self):
        from .review_requests import complete_finished_visits
        booking = self.make_booking(status=Booking.Status.CONFIRMED, travel_date=self.today)
        booking.schedule = self.nine
        booking.save()
        self.assertEqual(complete_finished_visits(now=self.at(11)), 0)       # 09:00 to 12:00: still visiting
        self.assertEqual(send_due_review_requests(now=self.at(11)), 0)
        self.assertEqual(complete_finished_visits(now=self.at(12)), 1)       # the visit has ended
        booking.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.COMPLETED)
        self.assertEqual(send_due_review_requests(now=self.at(12)), 1)       # asked the same day
        self.assertEqual(mail.outbox[-1].subject, 'How was Kimironko Market?')

    def test_cancelled_and_pending_visits_are_not_completed(self):
        from .review_requests import complete_finished_visits
        self.make_booking(status=Booking.Status.CANCELLED, travel_date=yesterday())
        self.make_booking(status=Booking.Status.PENDING, travel_date=yesterday())
        self.assertEqual(complete_finished_visits(), 0)

    def test_the_site_does_it_by_itself_on_a_visit(self):
        booking = self.make_booking(status=Booking.Status.CONFIRMED, travel_date=yesterday())
        with self.settings(BOOKING_REMINDERS_ON_VISIT=True):
            self.client.get('/healthz/')
        booking.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.COMPLETED)
        self.assertIsNotNone(booking.review_requested_at)

    def test_extra_places_can_be_reviewed_and_are_named_in_the_email(self):
        from django.urls import reverse
        booking = self.make_booking(status=Booking.Status.CONFIRMED, travel_date=yesterday())
        booking.extra_places.add(self.place)
        self.assertEqual(send_due_review_requests(), 1)
        self.assertIn(f'You also visited {self.place.name}', mail.outbox[-1].body)
        self.client.force_login(self.user)
        self.assertContains(self.client.get(self.place.get_absolute_url()), 'id="write-review"')
        self.client.post(reverse('review_create', args=[self.place.slug]), {'rating': 4, 'comment': 'Great extra stop'})
        self.assertTrue(Review.objects.filter(destination=self.place, user=self.user, rating=4).exists())
        page = self.client.get(self.place.get_absolute_url())
        self.assertContains(page, 'Great extra stop')
        self.assertContains(page, '1 review')

    def test_a_visit_still_to_come_cannot_be_reviewed_yet(self):
        from django.urls import reverse
        self.make_booking(status=Booking.Status.CONFIRMED)  # a future visit
        self.client.force_login(self.user)
        page = self.client.get(self.destination.get_absolute_url())
        self.assertNotContains(page, 'id="write-review"')
        self.assertContains(page, 'No reviews yet')
        self.client.post(reverse('review_create', args=[self.destination.slug]), {'rating': 5, 'comment': 'Too early'})
        self.assertFalse(Review.objects.exists())
