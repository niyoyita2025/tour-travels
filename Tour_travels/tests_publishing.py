"""Admin content management: Draft / Published / Unpublished, preview, search and filter, delete confirmation,
uploading several gallery photos, and permissions."""

import io
import shutil
import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from .models import FAQ, DestinationPhoto, Publishable, Testimonial, Destination
from .tests import DataMixin


def png(name='p.png'):
    buffer = io.BytesIO()
    Image.new('RGB', (40, 30), (18, 61, 50)).save(buffer, format='PNG')
    return SimpleUploadedFile(name, buffer.getvalue(), content_type='image/png')


class PublishingWorkflowTests(DataMixin, TestCase):
    def setUp(self):
        self.client.force_login(self.staff)

    def faq_post(self, action, **extra):
        data = {'question': 'Is lunch included?', 'answer': 'Bring a snack.', 'order': 1, 'action': action}
        data.update(extra)
        return data

    def test_save_as_draft_is_hidden_and_shown_as_draft(self):
        self.client.post(reverse('content_new', args=['faqs']), self.faq_post('draft'))
        faq = FAQ.objects.get(question='Is lunch included?')
        self.assertEqual(faq.publish_status, Publishable.DRAFT)
        self.assertIsNone(faq.published_at)
        self.assertNotIn(faq, list(self.client.get(reverse('faq')).context['faqs']))
        self.assertContains(self.client.get(reverse('content_list', args=['faqs'])), 'Draft')

    def test_publish_unpublish_and_republish_from_the_list(self):
        self.client.post(reverse('content_new', args=['faqs']), self.faq_post('draft'))
        faq = FAQ.objects.get(question='Is lunch included?')
        publish = reverse('content_publish', args=['faqs', faq.pk])
        response = self.client.post(publish, {'publish': '1'}, follow=True)
        self.assertContains(response, 'It is now visible on the website.')
        faq.refresh_from_db()
        self.assertEqual(faq.publish_status, Publishable.PUBLISHED)
        self.assertIn(faq, list(self.client.get(reverse('faq')).context['faqs']))
        self.client.post(publish, {'publish': '0'})
        faq.refresh_from_db()
        self.assertEqual(faq.publish_status, Publishable.UNPUBLISHED)  # was live once, so not a draft
        self.assertNotIn(faq, list(self.client.get(reverse('faq')).context['faqs']))
        self.assertTrue(FAQ.objects.filter(pk=faq.pk).exists())  # still stored

    def test_save_and_publish_and_edit_keeps_status(self):
        self.client.post(reverse('content_new', args=['faqs']), self.faq_post('publish'))
        faq = FAQ.objects.get(question='Is lunch included?')
        self.assertTrue(faq.is_active)
        self.client.post(reverse('content_edit', args=['faqs', faq.pk]),
                         self.faq_post('save', answer='Lunch is included.'))
        faq.refresh_from_db()
        self.assertTrue(faq.is_active)
        self.assertEqual(faq.answer, 'Lunch is included.')
        self.client.post(reverse('content_edit', args=['faqs', faq.pk]), self.faq_post('unpublish'))
        faq.refresh_from_db()
        self.assertEqual(faq.publish_status, Publishable.UNPUBLISHED)

    def test_form_shows_draft_and_publish_buttons_not_a_tick_box(self):
        page = self.client.get(reverse('content_new', args=['destinations'])).content.decode()
        for text in ['Save as draft', 'Save draft and preview', 'Save and publish']:
            self.assertIn(text, page)
        self.assertNotIn('name="is_active"', page)

    def test_draft_destination_can_be_previewed_by_admin_only(self):
        response = self.client.post(reverse('content_new', args=['destinations']), {
            'name': 'Hidden Falls', 'location': 'Musanze', 'description': 'A waterfall.', 'map_link': '',
            'image_url': '', 'action': 'preview'})
        place = Destination.objects.get(name='Hidden Falls')
        self.assertRedirects(response, place.get_absolute_url(), fetch_redirect_response=False)
        self.assertEqual(place.publish_status, Publishable.DRAFT)
        self.assertContains(self.client.get(place.get_absolute_url()), 'Preview: this page is draft')
        self.assertNotContains(self.client.get(reverse('destinations')), 'Hidden Falls')
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(place.get_absolute_url()).status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get(place.get_absolute_url()).status_code, 404)

    def test_published_pages_show_no_preview_banner(self):
        self.assertNotContains(self.client.get(self.destination.get_absolute_url()), 'Preview: this page is')

    def test_search_and_status_filter(self):
        Testimonial.objects.create(name='Ana', quote='Loved the market walk.')
        draft = Testimonial(name='Ben', quote='Great guide.', is_active=False)
        draft.save()
        url = reverse('content_list', args=['testimonials'])
        page = self.client.get(url, {'q': 'market'})
        self.assertContains(page, 'Ana')
        self.assertNotContains(page, 'Ben')
        page = self.client.get(url, {'status': 'draft'})
        self.assertContains(page, 'Ben')
        self.assertNotContains(page, '>Ana<')
        self.assertContains(page, 'Draft (1)')
        self.assertContains(self.client.get(url, {'q': 'zzz'}), 'Nothing matches.')

    def test_gallery_photos_can_be_searched_by_their_destination(self):
        self.assertEqual(self.client.get(reverse('content_list', args=['destination_photos']),
                                         {'q': self.destination.name}).status_code, 200)

    def test_delete_asks_first_then_deletes(self):
        faq = FAQ.objects.create(question='Delete me?', answer='Ok.')
        url = reverse('content_delete', args=['faqs', faq.pk])
        self.assertContains(self.client.get(url), 'This cannot be undone.')
        self.assertTrue(FAQ.objects.filter(pk=faq.pk).exists())
        response = self.client.post(url, follow=True)
        self.assertContains(response, 'Deleted &quot;Delete me?&quot;.')
        self.assertFalse(FAQ.objects.filter(pk=faq.pk).exists())

    def test_lists_show_status_preview_publish_and_delete_controls(self):
        page = self.client.get(reverse('content_list', args=['destinations'])).content.decode()
        for text in ['Status', 'Unpublish', 'View ↗', '>Delete</a>', 'Search destinations']:
            self.assertIn(text, page)


class GalleryUploadTests(DataMixin, TestCase):
    def setUp(self):
        self.client.force_login(self.staff)
        self.media = tempfile.mkdtemp()
        self._media = override_settings(MEDIA_ROOT=self.media)
        self._media.enable()

    def tearDown(self):
        self._media.disable()
        shutil.rmtree(self.media, ignore_errors=True)

    def test_several_photos_are_added_at_once_and_bad_files_are_refused(self):
        fake = SimpleUploadedFile('notes.png', b'not an image', content_type='image/png')
        response = self.client.post(reverse('content_gallery_upload', args=['destination_photos']), {
            'destination': self.destination.pk, 'caption': 'Market day', 'publish': 'on',
            'photos': [png('a.png'), png('b.png'), png('c.png'), fake]}, follow=True)
        photos = DestinationPhoto.objects.filter(destination=self.destination)
        self.assertEqual(photos.count(), 3)
        self.assertTrue(all(p.is_active and p.caption == 'Market day' for p in photos))
        self.assertContains(response, 'Added 3 photos')
        self.assertContains(response, 'notes.png')
        self.assertContains(self.client.get(self.destination.get_absolute_url()), photos.first().image.url)

    def test_unpublished_upload_is_hidden(self):
        self.client.post(reverse('content_gallery_upload', args=['destination_photos']), {
            'destination': self.destination.pk, 'photos': [png()]})
        photo = DestinationPhoto.objects.get()
        self.assertEqual(photo.publish_status, Publishable.DRAFT)
        self.assertNotContains(self.client.get(self.destination.get_absolute_url()), photo.image.url)

    def test_upload_without_files_shows_an_error(self):
        response = self.client.post(reverse('content_gallery_upload', args=['destination_photos']),
                                    {'destination': self.destination.pk})
        self.assertContains(response, 'Choose at least one photo.')


class PermissionTests(DataMixin, TestCase):
    def test_clients_and_visitors_cannot_manage_content(self):
        faq = FAQ.objects.create(question='Q?', answer='A.')
        urls = [
            ('get', reverse('content_list', args=['faqs'])),
            ('get', reverse('content_new', args=['faqs'])),
            ('get', reverse('content_delete', args=['faqs', faq.pk])),
            ('post', reverse('content_delete', args=['faqs', faq.pk])),
            ('post', reverse('content_publish', args=['faqs', faq.pk])),
            ('get', reverse('content_gallery_upload', args=['destination_photos'])),
        ]
        for who in [None, self.user]:
            if who:
                self.client.force_login(who)
            else:
                self.client.logout()
            for method, url in urls:
                with self.subTest(who=who, url=url):
                    status = getattr(self.client, method)(url, {'publish': '0'}).status_code
                    self.assertIn(status, (302, 403))
        faq.refresh_from_db()
        self.assertTrue(faq.is_active)

    def test_status_of_existing_content(self):
        hidden = Destination.objects.create(name='Old', summary='s', description='d', is_active=False)
        self.assertEqual(hidden.publish_status, Publishable.DRAFT)
        hidden.is_active = True
        hidden.save()
        self.assertIsNotNone(hidden.published_at)
