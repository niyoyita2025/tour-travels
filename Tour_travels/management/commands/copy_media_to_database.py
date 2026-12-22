import mimetypes
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

from Tour_travels.models import StoredFile
from Tour_travels.storage import DEFAULT_CONTENT_TYPE


class Command(BaseCommand):
    help = ('Copy the files in the media folder (photos saved to disk before uploads moved into the database) '
            'into the database. Files already in the database are left as they are.')

    def handle(self, *args, **options):
        root = Path(settings.MEDIA_ROOT)
        if not root.is_dir():
            self.stdout.write(f'No media folder at {root}; nothing to copy.')
            return
        copied = skipped = 0
        for path in sorted(p for p in root.rglob('*') if p.is_file()):
            name = path.relative_to(root).as_posix()
            if StoredFile.objects.filter(name=name).exists():
                skipped += 1
                continue
            data = path.read_bytes()
            StoredFile.objects.create(
                name=name, content_type=mimetypes.guess_type(name)[0] or DEFAULT_CONTENT_TYPE,
                size=len(data), data=data)
            copied += 1
        self.stdout.write(self.style.SUCCESS(f'Copied {copied} file(s) into the database; {skipped} were already there.'))
