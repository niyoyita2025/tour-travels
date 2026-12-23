from django.core.management.base import BaseCommand

from Tour_travels import scheduling
from Tour_travels.models import ScheduleRule


class Command(BaseCommand):
    help = ('Open the coming start times of every destination that has a timetable. Runs on every deploy; '
            'times already open, booked or closed by staff are left as they are.')

    def handle(self, *args, **options):
        opened = 0
        rules = ScheduleRule.objects.select_related('destination')
        for rule in rules:
            opened += scheduling.generate_window(rule.destination)
        self.stdout.write(self.style.SUCCESS(f'{len(rules)} destination(s) checked, {opened} start time(s) opened.'))
