from django.core.management.base import BaseCommand

from Tour_travels import scheduling
from Tour_travels.models import ActivityLog, TourPackage

MARKER = 'timetable.hourly'


class Command(BaseCommand):
    help = ('Once: give every tour without its own timetable hourly start times (08:00 to 17:00), each taken by the '
            'first group that books it. Later runs do nothing, so timetables changed by staff are kept.')

    def add_arguments(self, parser):
        parser.add_argument('--again', action='store_true', help='Run even if it has already run once.')

    def handle(self, *args, **options):
        if not options['again'] and ActivityLog.objects.filter(action=MARKER).exists():
            self.stdout.write('Hourly start times were already set up; nothing to do.')
            return
        changed = [tour.title for tour in TourPackage.objects.all() if scheduling.use_hourly_timetable(tour)]
        ActivityLog.objects.create(action=MARKER, description=f'Hourly start times set up for {len(changed)} tour(s).')
        self.stdout.write(self.style.SUCCESS(f'Hourly start times set up for {len(changed)} tour(s).'))
