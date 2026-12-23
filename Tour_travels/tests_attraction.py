"""The destination (attraction) page: rating summary, sections, reviews, nearby and similar places."""

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .models import Destination, Review
from .tests import DataMixin, PASSWORD

User = get_user_model()


class AttractionPageTests(DataMixin, TestCase):
    def setUp(self):
        self.destination.location = 'Gisozi, Kigali'
        self.destination.summary = 'A place of remembrance.'
        self.destination.opening_hours = 'Every day: 9:00 to 17:00\nLast Saturday: from 13:00'
        self.destination.website = 'https://kgm.rw/'
        self.destination.phone = '+250 788 000 000'
        self.destination.save()

    def review(self, user, rating, comment):
        return Review.objects.create(destination=self.destination, user=user, rating=rating, comment=comment)

    def test_sections_appear_in_order(self):
        page = self.client.get(self.destination.get_absolute_url()).content.decode()
        order = ['attr-crumbs', '<h1>', 'attr-photos', 'visit-facts', 'id="attrBar"', 'id="about"', 'Things to know', 'id="book"',
                 'id="area"', 'id="reviews"']
        positions = [page.index(marker) for marker in order]
        self.assertEqual(positions, sorted(positions))
        for text in ['A place of remembrance.', 'Every day: 9:00 to 17:00', 'Last Saturday: from 13:00',
                     'href="https://kgm.rw/"', 'tel:+250788000000', 'Open in Google Maps']:
            self.assertIn(text, page)

    def test_rating_summary_breakdown_and_highlights_come_from_its_reviews(self):
        self.review(self.user, 5, 'Deeply moving and well explained.')
        self.review(self.other, 4, 'Important visit.')
        self.review(self.staff, 2, 'Too short for us.')
        hidden = self.review(User.objects.create_user('hid', 'h@example.com', PASSWORD), 1, 'Hidden one.')
        hidden.is_published = False
        hidden.save()
        response = self.client.get(self.destination.get_absolute_url())
        self.assertEqual(response.context['review_total'], 3)
        self.assertEqual(response.context['review_average'], 3.7)
        counts = {row['label']: row['count'] for row in response.context['breakdown']}
        self.assertEqual(counts, {'Excellent': 1, 'Good': 1, 'Average': 0, 'Poor': 1, 'Terrible': 0})
        self.assertEqual([r.rating for r in response.context['highlights']], [5, 4])
        self.assertContains(response, 'Why travellers love this')
        self.assertContains(response, '3 reviews')
        self.assertNotContains(response, 'Hidden one.')

    def test_reviews_sort_and_page(self):
        for i in range(12):
            user = User.objects.create_user(f'guest{i}', f'g{i}@example.com', PASSWORD)
            self.review(user, 1 + i % 5, f'Review number {i}.')
        lowest = self.client.get(self.destination.get_absolute_url() + '?sort=lowest')
        self.assertEqual(lowest.context['review_page'][0].rating, 1)
        second = self.client.get(self.destination.get_absolute_url() + '?page=2')
        self.assertEqual(len(second.context['review_page']), 2)
        self.assertContains(second, 'Page 2 of 2')
        self.assertEqual(self.client.get(self.destination.get_absolute_url() + '?sort=bad').status_code, 200)

    def test_without_reviews_the_page_says_so(self):
        response = self.client.get(self.destination.get_absolute_url())
        self.assertContains(response, 'No reviews yet')
        self.assertIsNone(response.context['review_average'])

    def test_nearby_and_also_popular_show_other_published_places(self):
        near = Destination.objects.create(name='Nyamirambo', location='Nyamirambo, Kigali', description='x')
        far = Destination.objects.create(name='Lake Kivu', location='Rubavu', description='x')
        Destination.objects.create(name='Hidden Place', location='Kigali', description='x', is_active=False)
        response = self.client.get(self.destination.get_absolute_url())
        self.assertIn(near, response.context['nearby'])
        self.assertNotIn(far, response.context['nearby'])
        self.assertIn(far, response.context['popular'])
        self.assertContains(response, 'Best nearby')
        self.assertContains(response, 'Also popular with travellers')
        self.assertNotContains(response, 'Hidden Place')

    def test_the_review_form_is_offered_once_the_visit_has_taken_place(self):
        from datetime import timedelta
        from django.utils import timezone
        self.client.force_login(self.user)
        self.assertNotContains(self.client.get(self.destination.get_absolute_url()), 'id="write-review"')
        self.make_booking(status='confirmed')  # still to come
        self.assertNotContains(self.client.get(self.destination.get_absolute_url()), 'id="write-review"')
        self.make_booking(status='confirmed', travel_date=timezone.localdate() - timedelta(days=1))
        self.assertContains(self.client.get(self.destination.get_absolute_url()), 'id="write-review"')

    def test_all_reviews_can_be_searched_filtered_and_carry_titles(self):
        from .models import Review
        guest, other = self.user, self.other
        Review.objects.create(destination=self.destination, user=guest, rating=5, title='Great guide',
                              comment='The market walk was wonderful and the guide knew every stall.')
        Review.objects.create(destination=self.destination, user=other, rating=2, title='Too busy',
                              comment='The market was very crowded, but the guide was kind.')
        url = self.destination.get_absolute_url()
        page = self.client.get(url)
        self.assertContains(page, 'All reviews (2)')
        self.assertContains(page, 'About your guide')
        self.assertContains(page, 'Great guide')
        self.assertContains(page, 'Popular mentions')
        self.assertIn('market', page.context['mentions'] + [w for m in page.context['mentions'] for w in m.split()])
        listed = lambda response: response.content.decode().split('id="all-reviews"')[1]  # noqa: E731
        found = listed(self.client.get(url, {'q': 'crowded'}))
        self.assertIn('Too busy', found)
        self.assertNotIn('knew every stall', found)
        five = listed(self.client.get(url, {'stars': '5'}))
        self.assertIn('knew every stall', five)
        self.assertNotIn('very crowded', five)
        self.assertEqual(self.client.get(url, {'stars': 'x', 'q': 'z' * 500}).status_code, 200)

    def test_staff_can_fill_hours_and_contact_in_the_form(self):
        self.client.force_login(self.staff)
        self.client.post(reverse('content_edit', args=['destinations', self.destination.pk]), {
            'name': self.destination.name, 'slug': self.destination.slug, 'location': 'Gisozi, Kigali',
            'country': 'Rwanda', 'description': 'A busy market.', 'opening_hours': 'Daily 9:00 to 17:00',
            'website': 'kgm.rw', 'phone': '0788', 'email': 'info@example.com', 'map_link': '', 'image_url': '',
            'is_active': 'on'})
        self.destination.refresh_from_db()
        self.assertEqual(self.destination.opening_hours, 'Daily 9:00 to 17:00')
        self.assertEqual(self.destination.email, 'info@example.com')

