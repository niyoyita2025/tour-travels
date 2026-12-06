"""
Copy the whole website database (DATABASE_URL) into a new, empty one (NEW_DATABASE_URL), for example
from Render's PostgreSQL to Neon.

    NEW_DATABASE_URL=<connection string> python manage.py copy_database_to

It creates the tables in the new database, copies every row, then compares the number of rows in every
table. It refuses to run when the new database already holds website data, so running it again (for example
on every deploy, from build.sh) never overwrites anything. Connection strings are never printed.
"""

import os
import tempfile

from django.apps import apps
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import connections

from Tour_travels.db_routing import send_everything_to

TARGET = 'migration_target'
# Rebuilt by `migrate` in the new database, or not worth moving.
EXCLUDE = ['contenttypes', 'auth.permission', 'sessions', 'admin.logentry']


def _copied_models():
    skip_apps = {'contenttypes', 'sessions', 'admin'}
    for model in apps.get_models():
        meta = model._meta
        if meta.app_label in skip_apps or (meta.app_label == 'auth' and meta.model_name == 'permission'):
            continue
        if meta.proxy or not meta.managed:
            continue
        yield model


class Command(BaseCommand):
    help = 'Copy every row of the current database into the empty database named by NEW_DATABASE_URL.'

    def add_arguments(self, parser):
        parser.add_argument('--check', action='store_true', help='Only compare row counts; copy nothing.')

    def handle(self, *args, **options):
        if TARGET not in connections.databases:
            raise CommandError('Set NEW_DATABASE_URL to the new database first.')
        if connections.databases[TARGET]['NAME'] == connections.databases['default']['NAME'] and \
                connections.databases[TARGET].get('HOST') == connections.databases['default'].get('HOST'):
            self.stdout.write('NEW_DATABASE_URL is the database already in use; nothing to copy.')
            return

        if options['check']:
            self._compare()
            return

        self.stdout.write('Creating the tables in the new database...')
        with send_everything_to(TARGET):
            call_command('migrate', database=TARGET, interactive=False, verbosity=0)

        user_model = apps.get_model('auth', 'User')
        destination = apps.get_model('Tour_travels', 'Destination')
        if user_model.objects.using(TARGET).exists() or destination.objects.using(TARGET).exists():
            self.stdout.write(self.style.WARNING(
                'The new database already has website data, so nothing was copied (this protects it).'))
            self._compare()
            return

        handle, path = tempfile.mkstemp(suffix='.json')
        os.close(handle)
        try:
            self.stdout.write('Reading every table from the current database...')
            # Written as UTF-8 on every system (emoji and accented names included).
            with open(path, 'w', encoding='utf-8') as stream:
                call_command('dumpdata', natural_foreign=True, natural_primary=True, exclude=EXCLUDE,
                             stdout=stream, verbosity=0)
            self.stdout.write('Writing them into the new database...')
            call_command('loaddata', path, database=TARGET, verbosity=0)
        finally:
            os.remove(path)
        if not self._compare():
            raise CommandError('Row counts differ; see above. The current database was not changed.')
        self.stdout.write(self.style.SUCCESS(
            'Copy complete. Now set DATABASE_URL to the new database and remove NEW_DATABASE_URL.'))

    def _compare(self):
        """Print the row count of every table in both databases. True when they all match."""
        same = True
        for model in _copied_models():
            label = model._meta.label
            old = model._default_manager.using('default').count()
            new = model._default_manager.using(TARGET).count()
            if old != new:
                same = False
                self.stdout.write(self.style.ERROR(f'  {label}: {old} here, {new} in the new database'))
            elif old:
                self.stdout.write(f'  {label}: {old}')
        self.stdout.write('All tables match.' if same else 'Some tables differ.')
        return same
