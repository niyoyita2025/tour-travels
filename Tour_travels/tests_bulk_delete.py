"""Deleting from lists: one item, ticked items, the newest N, or everything the list shows; and who may do it."""

from django.test import TestCase
from django.urls import reverse

from .models import ActivityLog, Booking, Inquiry, Notification
from .tests import DataMixin


class BulkDeleteTests(DataMixin, TestCase):
    def notes(self, user, n):
        return [Notification.objects.create(recipient=user, title=f'Note {i}') for i in range(n)]

    def test_a_client_deletes_one_some_or_all_of_their_own_notifications(self):
        mine = self.notes(self.user, 5)
        theirs = self.notes(self.other, 2)
        self.client.force_login(self.user)
        page = self.client.get(reverse('notifications'))
        self.assertContains(page, 'Select all on this page')
        self.assertContains(page, 'data-bulk-item')
        url = reverse('bulk_delete', args=['notifications'])
        self.client.post(url, {'ids': [mine[0].pk]})
        self.assertEqual(self.user.notifications.count(), 4)
        self.client.post(url, {'ids': [mine[1].pk, mine[2].pk, theirs[0].pk]})  # someone else's is never touched
        self.assertEqual(self.user.notifications.count(), 2)
        self.assertEqual(self.other.notifications.count(), 2)
        self.client.post(url, {'scope': 'all'})
        self.assertEqual(self.user.notifications.count(), 0)
        self.assertEqual(self.other.notifications.count(), 2)

    def test_the_newest_n_can_be_deleted_across_pages(self):
        self.notes(self.user, 30)
        self.client.force_login(self.user)
        self.client.post(reverse('bulk_delete', args=['notifications']), {'first': '25'})
        left = list(self.user.notifications.order_by('pk').values_list('title', flat=True))
        self.assertEqual(left, [f'Note {i}' for i in range(5)])  # the five oldest stay

    def test_delete_all_only_removes_what_the_filter_shows(self):
        Inquiry.objects.create(name='A', email='a@example.com', message='open one')
        Inquiry.objects.create(name='B', email='b@example.com', message='answered', is_resolved=True)
        self.client.force_login(self.staff)
        self.assertContains(self.client.get(reverse('admin_inquiries')), 'Delete all (1)')
        self.client.post(reverse('bulk_delete', args=['messages']), {'scope': 'all', 'state': 'open'})
        self.assertEqual(list(Inquiry.objects.values_list('name', flat=True)), ['B'])
        self.assertTrue(ActivityLog.objects.filter(action='messages.deleted').exists())

    def test_clients_cannot_delete_administrator_lists(self):
        Inquiry.objects.create(name='A', email='a@example.com', message='hello')
        self.client.force_login(self.user)
        for kind in ('messages', 'activity', 'emails', 'reports'):
            with self.subTest(kind=kind):
                self.assertEqual(self.client.post(reverse('bulk_delete', args=[kind]), {'scope': 'all'}).status_code, 403)
        self.assertEqual(Inquiry.objects.count(), 1)
        self.assertEqual(self.client.post(reverse('bulk_delete', args=['bookings']), {'scope': 'all'}).status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.post(reverse('bulk_delete', args=['notifications'])).status_code, 302)
        self.assertEqual(self.client.get(reverse('bulk_delete', args=['notifications'])).status_code, 405)

    def test_the_lists_show_the_delete_tools(self):
        Inquiry.objects.create(name='A', email='a@example.com', message='hello')
        self.client.force_login(self.staff)
        for name in ('admin_inquiries', 'admin_activity', 'email_center'):
            with self.subTest(page=name):
                page = self.client.get(reverse(name))
                self.assertEqual(page.status_code, 200)
        self.assertContains(self.client.get(reverse('admin_inquiries')), 'Delete selected')


class BookingRecordTests(DataMixin, TestCase):
    def test_the_booking_record_lists_every_detail(self):
        booking = self.make_booking(status=Booking.Status.CONFIRMED)
        booking.special_requests = 'Vegetarian lunch please'
        booking.save()
        booking.extra_places.add(self.place)
        self.client.force_login(self.staff)
        page = self.client.get(reverse('admin_bookings'))
        for text in ['All booking details', booking.reference, 'Amina K', 'amina@example.com', '+250700000000',
                     'Rwanda', self.place.name, 'Vegetarian lunch please', 'Booked on', 'Review request',
                     reverse('admin_customer_detail', args=[booking.user_id])]:
            self.assertContains(page, text)
