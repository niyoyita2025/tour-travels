"""Uploaded files are kept in the database, so they survive a redeploy (the server's disk is erased on each deploy)."""

import io
import shutil
import tempfile
from pathlib import Path

from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.http import Http404
from django.test import RequestFactory, TestCase, override_settings

from .media_views import serve_uploaded_file
from .models import Destination, StoredFile
from .storage import DatabaseStorage


class DatabaseStorageTests(TestCase):
    def setUp(self):
        self.storage = DatabaseStorage()

    def test_a_saved_file_is_kept_in_the_database_not_on_disk(self):
        name = self.storage.save('packages/tour.png', ContentFile(b'picture-bytes'))
        self.assertEqual(name, 'packages/tour.png')
        stored = StoredFile.objects.get(name=name)
        self.assertEqual(bytes(stored.data), b'picture-bytes')
        self.assertEqual(stored.content_type, 'image/png')
        self.assertEqual(stored.size, len(b'picture-bytes'))
        self.assertEqual(self.storage.open(name).read(), b'picture-bytes')
        self.assertEqual(self.storage.size(name), len(b'picture-bytes'))
        self.assertTrue(self.storage.exists(name))

    def test_a_second_file_with_the_same_name_gets_a_new_name(self):
        first = self.storage.save('logo.png', ContentFile(b'one'))
        second = self.storage.save('logo.png', ContentFile(b'two'))
        self.assertNotEqual(first, second)
        self.assertEqual(self.storage.open(second).read(), b'two')

    def test_the_url_is_the_media_path_and_deleting_removes_the_file(self):
        name = self.storage.save('site/logo.webp', ContentFile(b'x'))
        self.assertEqual(self.storage.url(name), '/media/site/logo.webp')
        self.storage.delete(name)
        self.assertFalse(self.storage.exists(name))
        self.assertFalse(StoredFile.objects.filter(name=name).exists())

    def test_a_missing_file_is_reported_as_missing(self):
        self.assertFalse(self.storage.exists('nothing.png'))
        with self.assertRaises(FileNotFoundError):
            self.storage.open('nothing.png')
        with self.assertRaises(FileNotFoundError):
            self.storage.size('nothing.png')

    def test_an_upload_through_a_model_is_stored_in_the_database(self):
        destination = Destination.objects.create(
            name='Nyungwe', description='Forest.',
            image=SimpleUploadedFile('forest.jpg', b'jpeg-bytes', content_type='image/jpeg'))
        self.assertTrue(destination.image.name.startswith('destinations/'))
        stored = StoredFile.objects.get(name=destination.image.name)
        self.assertEqual(bytes(stored.data), b'jpeg-bytes')
        self.assertEqual(stored.content_type, 'image/jpeg')
        fresh = Destination.objects.get(pk=destination.pk)
        self.assertEqual(fresh.image.open('rb').read(), b'jpeg-bytes')


class ServeUploadedFileTests(TestCase):
    def setUp(self):
        self.factory = RequestFactory()
        StoredFile.objects.create(name='packages/tour.png', content_type='image/png', size=3, data=b'png')

    def test_a_stored_file_is_served_with_its_type_and_caching(self):
        response = serve_uploaded_file(self.factory.get('/media/packages/tour.png'), 'packages/tour.png')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'image/png')
        self.assertEqual(response.content, b'png')
        self.assertEqual(response['X-Content-Type-Options'], 'nosniff')
        self.assertIn('max-age=', response['Cache-Control'])

    def test_a_file_that_is_not_stored_is_not_found(self):
        with self.assertRaises(Http404):
            serve_uploaded_file(self.factory.get('/media/none.png'), 'none.png')

    def test_a_path_that_climbs_out_of_the_folder_is_not_found(self):
        with self.assertRaises(Http404):
            serve_uploaded_file(self.factory.get('/media/x'), '../packages/tour.png')

    def test_the_site_address_serves_the_stored_file(self):
        response = self.client.get('/media/packages/tour.png')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b'png')


class CopyMediaToDatabaseTests(TestCase):
    def setUp(self):
        self.media = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.media, True)
        (self.media / 'packages').mkdir()
        (self.media / 'packages' / 'tour.jpg').write_bytes(b'jpeg-data')
        (self.media / 'site').mkdir()
        (self.media / 'site' / 'logo.png').write_bytes(b'png-data')

    def run_copy(self):
        out = io.StringIO()
        with override_settings(MEDIA_ROOT=self.media):
            call_command('copy_media_to_database', stdout=out)
        return out.getvalue()

    def test_files_in_the_media_folder_are_copied_into_the_database(self):
        output = self.run_copy()
        self.assertIn('Copied 2 file(s) into the database; 0 were already there.', output)
        tour = StoredFile.objects.get(name='packages/tour.jpg')
        self.assertEqual(bytes(tour.data), b'jpeg-data')
        self.assertEqual(tour.content_type, 'image/jpeg')
        self.assertEqual(StoredFile.objects.get(name='site/logo.png').content_type, 'image/png')

    def test_running_it_again_copies_nothing_twice(self):
        self.run_copy()
        output = self.run_copy()
        self.assertIn('Copied 0 file(s) into the database; 2 were already there.', output)
        self.assertEqual(StoredFile.objects.count(), 2)

    def test_a_missing_media_folder_is_reported_not_an_error(self):
        with override_settings(MEDIA_ROOT=self.media / 'missing'):
            out = io.StringIO()
            call_command('copy_media_to_database', stdout=out)
        self.assertIn('nothing to copy', out.getvalue())
