"""Destinations: the list, each place's page with its booking, and the other places a guest adds to a visit."""

from datetime import time as clock, timedelta

from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from django.utils.html import escape

from . import scheduling
from .bookings import create_booking
from .calendar_service import next_bookable_slots, upcoming_bookable_slots
from .models import Booking, Destination, ScheduleRule, TourSchedule
from .tests import DataMixin


class DestinationsListTests(DataMixin, TestCase):
    def setUp(self):
        cache.clear()
        self.slot(capacity=10, days=7)

    def test_cards_show_the_place_and_details_without_times_or_booking(self):
        response = self.client.get(reverse('destinations'))
        self.assertContains(response, self.destination.name)
        self.assertContains(response, self.destination.location)
        self.assertContains(response, 'dest-tile-img')
        self.assertContains(response, escape(self.destination.map_url))
        self.assertContains(response, '>Details</a>')
        self.assertNotContains(response, 'Next free')
        self.assertNotContains(response, 'Book free visit')  # booking happens on the destination page

    def test_map_link_can_be_set_by_the_administrator(self):
        self.destination.map_link = 'https://maps.google.com/?cid=123'
        self.destination.save()
        self.assertEqual(self.destination.map_url, 'https://maps.google.com/?cid=123')
        self.assertContains(self.client.get(reverse('destinations')), 'https://maps.google.com/?cid=123')

    def test_search(self):
        response = self.client.get(reverse('destinations'), {'q': 'kimironko'})
        self.assertContains(response, self.destination.name)
        response = self.client.get(reverse('destinations'), {'q': 'zzz-nothing'})
        self.assertContains(response, 'No destinations match')


class DestinationPageTests(DataMixin, TestCase):
    def setUp(self):
        cache.clear()

    def test_the_page_describes_the_place_and_shows_its_map(self):
        response = self.client.get(self.destination.get_absolute_url())
        self.assertContains(response, self.destination.description)
        self.assertContains(response, 'maps.google.com/maps?')
        self.assertContains(response, 'Open in Google Maps')

    def test_guests_book_from_the_page(self):
        slot = self.slot(capacity=4, days=8)
        response = self.client.get(self.destination.get_absolute_url())
        self.assertContains(response, 'Book your free visit')
        self.assertContains(response, 'hour-chip is-free')
        self.assertContains(response, 'Tip your guide if you enjoy it')
        self.assertContains(response, f"{reverse('book_destination', args=[self.destination.slug])}?schedule={slot.pk}")

    def test_the_side_card_explains_tips_and_how_to_reach_the_guide(self):
        from .models import SiteSettings
        site = SiteSettings.load()
        site.contact_phone, site.contact_email = '0799 363 380', 'guide@example.com'
        site.contact_address, site.whatsapp_number = 'Kigali, Nyarugenge', '250799363380'
        site.save()
        self.slot(days=8)
        page = self.client.get(self.destination.get_absolute_url())
        for text in ['Enjoyed your visit? Tip your guide', 'Send your tip by Mobile Money to', 'href="tel:0799363380"',
                     'Contact your guide', 'mailto:guide@example.com', 'Kigali, Nyarugenge',
                     'https://wa.me/250799363380', f"?place={self.destination.slug}"]:
            self.assertContains(page, text)
        for gone in ['Next free hour', 'Book this hour', 'Choose another hour']:
            self.assertNotContains(page, gone)
        booking = self.make_booking(status='confirmed')
        self.client.force_login(self.user)
        self.assertContains(self.client.get(booking.get_absolute_url()), 'Send your tip by Mobile Money to')

    def test_a_whatsapp_number_saved_with_a_leading_zero_still_opens_the_chat(self):
        from .models import SiteSettings
        SiteSettings.objects.filter(pk=SiteSettings.load().pk).update(whatsapp_number='0799363380')
        for url in [self.destination.get_absolute_url(), reverse('home'), reverse('contact')]:
            with self.subTest(url=url):
                page = self.client.get(url)
                self.assertContains(page, 'https://wa.me/250799363380')
                self.assertNotContains(page, 'https://wa.me/0799363380')
        self.client.force_login(self.staff)
        self.client.post(reverse('contact_manage'), {
            'contact_intro': 'Hi', 'contact_email': 'g@example.com', 'contact_phone': '0799 363 380',
            'contact_address': 'Kigali', 'whatsapp_number': '0799 363 380'})
        self.assertEqual(SiteSettings.load().whatsapp_number, '250799363380')

    def test_a_page_without_open_times_offers_contact_instead(self):
        response = self.client.get(self.destination.get_absolute_url())
        self.assertContains(response, 'No open hours right now')
        self.assertNotContains(response, 'hour-chip is-free')

    def test_a_draft_preview_cannot_be_booked(self):
        self.slot(days=8)
        Destination.objects.filter(pk=self.destination.pk).update(is_active=False)
        url = self.destination.get_absolute_url()
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(self.staff)
        self.assertNotContains(self.client.get(url), 'hour-chip is-free')

    def test_next_open_time_skips_closed_full_and_past(self):
        closed = self.slot(capacity=5, days=7)
        closed.is_open = False
        closed.save()
        full = self.slot(capacity=1, days=8)
        create_booking(user=self.other, schedule=full, guests=1, duration_hours=2,
                       status=Booking.Status.CONFIRMED, full_name='X', email='x@example.com', phone='1', country='RW')
        open_day = self.slot(capacity=5, days=9)
        TourSchedule.objects.create(destination=self.destination, date=timezone.localdate() - timedelta(days=2),
                                    start_time=clock(9, 0), capacity=5)
        self.assertEqual(next_bookable_slots([self.destination.pk])[self.destination.pk], open_day)
        self.assertEqual([s.pk for s in upcoming_bookable_slots(self.destination)], [open_day.pk])

    def test_old_tour_links_lead_to_the_destination(self):
        page = self.destination.get_absolute_url()
        for old in [f'/tours/visit-{self.destination.slug}/', f'/tours/{self.destination.slug}/',
                    f'/tours/visit-{self.destination.slug}/calendar/']:
            with self.subTest(old=old):
                self.assertRedirects(self.client.get(old), page, status_code=301)
        for old in ['/tours/', '/tours/kigali-highlights/']:
            with self.subTest(old=old):
                self.assertRedirects(self.client.get(old), reverse('destinations'))


class ExtraPlacesTests(DataMixin, TestCase):
    """A guest books one place and can add others to the same visit."""

    def setUp(self):
        cache.clear()
        self.slot_ = self.slot(capacity=5, days=7)
        self.url = reverse('book_destination', args=[self.destination.slug])
        self.client.force_login(self.user)

    def test_the_form_offers_the_other_published_places(self):
        hidden = Destination.objects.create(name='Hidden Place', description='x', is_active=False)
        response = self.client.get(f'{self.url}?schedule={self.slot_.pk}')
        self.assertContains(response, 'Other places to see on the same visit')
        choices = list(response.context['form'].fields['extra_places'].queryset)
        self.assertEqual(choices, [self.place])  # not the booked place itself, and nothing unpublished
        self.assertNotIn(hidden, choices)

    def test_places_picked_on_the_page_arrive_ticked(self):
        response = self.client.get(f'{self.url}?schedule={self.slot_.pk}&extra_places={self.place.pk}&extra_places=x')
        self.assertContains(response, f'value="{self.place.pk}" checked')

    def test_extra_places_are_shown_in_the_summary_then_saved_and_shown(self):
        data = self.booking_form_data(schedule=self.slot_.pk, extra_places=[self.place.pk], confirm='')
        summary = self.client.post(self.url, data)
        self.assertContains(summary, 'Review your booking')
        self.assertContains(summary, 'Also visiting')
        self.assertContains(summary, f'<input type="hidden" name="extra_places" value="{self.place.pk}">', html=True)
        self.assertFalse(Booking.objects.exists())

        self.client.post(self.url, dict(data, confirm='1'))
        booking = Booking.objects.get()
        self.assertEqual(booking.destination, self.destination)
        self.assertEqual(list(booking.extra_places.all()), [self.place])
        detail = self.client.get(booking.get_absolute_url())
        self.assertContains(detail, f'Visit plan <small>{booking.reference}</small>', html=False)
        self.assertContains(detail, self.place.name)
        self.assertContains(detail, 'Talk together at the start')
        route = f'{self.destination.name} → {self.place.name}'
        for url in [reverse('dashboard'), reverse('booking_history'), self.destination.get_absolute_url()]:
            with self.subTest(url=url):
                self.assertContains(self.client.get(url), route)
        self.client.force_login(self.staff)
        self.assertContains(self.client.get(booking.get_absolute_url()), 'Agree with them at the start')
        for url in [reverse('admin_dashboard'), reverse('admin_bookings'),
                    reverse('admin_calendar') + f'?month={booking.travel_date:%Y-%m}&date={booking.travel_date}']:
            with self.subTest(url=url):
                self.assertContains(self.client.get(url), self.place.name)
        self.client.force_login(self.user)
        from django.core import mail
        client_mail = [m for m in mail.outbox if 'amina@example.com' in m.to]
        self.assertIn(self.place.name, client_mail[0].body)

    def test_extra_places_are_optional(self):
        self.client.post(self.url, self.booking_form_data(schedule=self.slot_.pk))
        self.assertEqual(Booking.objects.get().extra_places.count(), 0)

    def test_too_many_places_are_refused(self):
        places = [Destination.objects.create(name=f'Place {i}', description='x').pk for i in range(4)]
        response = self.client.post(self.url, self.booking_form_data(schedule=self.slot_.pk, extra_places=places))
        self.assertContains(response, 'Choose up to 3 other places')
        self.assertFalse(Booking.objects.exists())

    def test_the_choice_survives_signing_in(self):
        self.client.logout()
        response = self.client.get(f'{self.url}?schedule={self.slot_.pk}&guests=2&extra_places={self.place.pk}')
        self.assertRedirects(response, reverse('booking_start'))
        session = self.client.session
        intent = session['booking_intent']
        self.client.force_login(self.user)
        session = self.client.session
        session['booking_intent'] = intent
        session.save()
        response = self.client.get(reverse('booking_resume'), follow=True)
        self.assertContains(response, f'value="{self.place.pk}" checked')

    def test_a_visit_lasts_three_hours_on_a_timetable(self):
        scheduling.use_hourly_timetable(self.place)
        slot = upcoming_bookable_slots(self.place)[0]
        self.client.post(reverse('book_destination', args=[self.place.slug]),
                         self.booking_form_data(schedule=slot.pk, duration_hours=9))  # the timetable decides
        self.assertEqual(Booking.objects.get().duration_hours, 3)


class DestinationAdministrationTests(DataMixin, TestCase):
    def setUp(self):
        cache.clear()
        self.client.force_login(self.staff)

    def test_a_new_destination_can_be_booked_straight_away(self):
        response = self.client.post(reverse('content_new', args=['destinations']), {
            'name': 'Lake Kivu', 'slug': '', 'location': 'Rusizi, Rwanda', 'description': 'Calm water.',
            'map_link': '', 'image_url': '', 'min_guests': 2, 'max_guests': 6, 'is_active': 'on'}, follow=True)
        self.assertContains(response, 'open for booking every day at 09:00 and 14:00')
        lake = Destination.objects.get(name='Lake Kivu')
        self.assertEqual(ScheduleRule.objects.get(destination=lake).tour_hours, 3)
        self.assertEqual(upcoming_bookable_slots(lake)[0].capacity, 6)
        self.client.force_login(self.user)
        self.assertContains(self.client.get(lake.get_absolute_url()), 'hour-chip is-free')

    def test_adding_through_the_django_admin_also_opens_its_hours(self):
        boss = type(self.staff).objects.create_superuser('boss', 'boss@example.com', 'Sup3r-Secret-pass')
        self.client.force_login(boss)
        self.client.post(reverse('admin:Tour_travels_destination_add'), {
            'name': 'Gisenyi', 'slug': 'gisenyi', 'location': 'Rubavu', 'country': 'Rwanda', 'description': 'Beach.',
            'min_guests': 2, 'max_guests': 8, 'is_active': 'on'})
        self.assertTrue(upcoming_bookable_slots(Destination.objects.get(name='Gisenyi')))

    def test_group_sizes_are_kept_when_left_blank_and_checked_when_given(self):
        url = reverse('content_edit', args=['destinations', self.destination.pk])
        data = {'name': 'Kimironko Market', 'slug': self.destination.slug, 'location': 'Kimironko',
                'description': 'New text.', 'map_link': '', 'image_url': '', 'is_active': 'on'}
        self.client.post(url, data)
        self.destination.refresh_from_db()
        self.assertEqual((self.destination.description, self.destination.max_guests), ('New text.', 4))
        response = self.client.post(url, dict(data, min_guests=6, max_guests=3))
        self.assertContains(response, 'smallest group cannot be larger')

    def test_a_booked_destination_cannot_be_deleted(self):
        self.make_booking()
        response = self.client.post(reverse('content_delete', args=['destinations', self.destination.pk]), follow=True)
        self.assertTrue(Destination.objects.filter(pk=self.destination.pk).exists())
        self.assertContains(response, 'cannot be deleted')

    def test_an_unbooked_destination_is_deleted_with_its_start_times(self):
        scheduling.open_hours(self.place)
        self.client.post(reverse('content_delete', args=['destinations', self.place.pk]))
        self.assertFalse(Destination.objects.filter(pk=self.place.pk).exists())
        self.assertFalse(TourSchedule.objects.filter(destination_id=self.place.pk).exists())

    def test_the_sidebar_has_no_tours_categories_or_payments(self):
        page = self.client.get(reverse('admin_dashboard')).content.decode()
        self.assertIn('Destination Management', page)
        self.assertIn('Booking Management', page)
        for gone in ['Tour Management', 'Tour packages', 'Categories', 'Payments']:
            self.assertNotIn(gone, page)
