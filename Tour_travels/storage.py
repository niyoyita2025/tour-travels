"""
Uploaded files (photos, logos, backgrounds) are stored in the database.

Render's disk is erased on every deploy, so files saved there disappear and the pages show broken images. This
storage keeps each file's bytes in the StoredFile table, which lives in the same PostgreSQL database (Neon) as the
rest of the site. media_views.serve_uploaded_file serves them at /media/ from there.

Everything the models do with images goes through Django's storage API, so no model or template needed changing.
"""

import mimetypes
from urllib.parse import urljoin

from django.conf import settings
from django.core.exceptions import SuspiciousFileOperation
from django.core.files.base import ContentFile
from django.core.files.storage import Storage
from django.utils.deconstruct import deconstructible
from django.utils.encoding import filepath_to_uri

DEFAULT_CONTENT_TYPE = 'application/octet-stream'


def content_type_for(name):
    """The type a browser should use, from the file name (uploads are only ever jpg, jpeg, png or webp)."""
    return mimetypes.guess_type(name)[0] or DEFAULT_CONTENT_TYPE


def clean_name(name):
    """A stored name uses forward slashes and never climbs out of the folder it is saved in."""
    name = (name or '').replace('\\', '/').lstrip('/')
    if any(part in ('..', '.') for part in name.split('/')):
        raise SuspiciousFileOperation(f'Invalid file name: {name}')
    return name


@deconstructible
class DatabaseStorage(Storage):
    """Django file storage that keeps each file's bytes in the database instead of on disk."""

    def _model(self):
        from .models import StoredFile  # imported here so this module loads before the app registry is ready
        return StoredFile

    def _save(self, name, content):
        name = clean_name(name)
        try:
            content.seek(0)
        except (AttributeError, OSError):
            pass
        data = content.read()
        if isinstance(data, str):
            data = data.encode('utf-8')
        self._model().objects.create(name=name, content_type=content_type_for(name), size=len(data), data=data)
        return name

    def _open(self, name, mode='rb'):
        stored = self._model().objects.filter(name=clean_name(name)).only('name', 'data').first()
        if stored is None:
            raise FileNotFoundError(f'No uploaded file named {name}')
        return ContentFile(bytes(stored.data), name=name)

    def exists(self, name):
        if not name:
            return False
        return self._model().objects.filter(name=clean_name(name)).exists()

    def delete(self, name):
        if name:
            self._model().objects.filter(name=clean_name(name)).delete()

    def size(self, name):
        stored_size = self._model().objects.filter(name=clean_name(name)).values_list('size', flat=True).first()
        if stored_size is None:
            raise FileNotFoundError(f'No uploaded file named {name}')
        return stored_size

    def url(self, name):
        return urljoin(settings.MEDIA_URL, filepath_to_uri(clean_name(name)))

    # path(), listdir() and the timestamps are not offered: the bytes are not on disk.
