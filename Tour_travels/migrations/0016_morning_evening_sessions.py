from datetime import time

import django.core.validators
from django.db import migrations, models
from django.utils import timezone

MORNING = time(9, 0)
EVENING = time(17, 0)
MIN_GROUP = 2  # every tour takes at least 2 guests, and every session seats at least 2


def morning_and_evening(apps, schema_editor):
    """
    Every tour takes at least 2 guests. Every open date of a tour that uses hand-made dates gets a
    morning and an evening session, and every upcoming session seats at least 2 guests.
    Tours with an automatic timetable (ScheduleRule) already make their own start times, so they are left alone.
    """
    TourPackage = apps.get_model('Tour_travels', 'TourPackage')
    TourSchedule = apps.get_model('Tour_travels', 'TourSchedule')
    ScheduleRule = apps.get_model('Tour_travels', 'ScheduleRule')

    TourPackage.objects.filter(min_guests__lt=MIN_GROUP, max_guests__gte=MIN_GROUP).update(min_guests=MIN_GROUP)

    today = timezone.localdate()
    for package in TourPackage.objects.all():
        if not ScheduleRule.objects.filter(package=package).exists():
            seats = max(package.max_guests, MIN_GROUP)
            days = set(TourSchedule.objects.filter(package=package, date__gte=today)
                       .values_list('date', flat=True).distinct())
            for day in days:
                for start in (MORNING, EVENING):
                    TourSchedule.objects.get_or_create(
                        package=package, date=day, start_time=start, defaults={'capacity': seats})
        TourSchedule.objects.filter(package=package, date__gte=today, capacity__lt=MIN_GROUP) \
            .update(capacity=MIN_GROUP)


class Migration(migrations.Migration):

    dependencies = [
        ('Tour_travels', '0015_publishing_status'),
    ]

    operations = [
        migrations.AlterModelOptions(
            name='tourpackage',
            options={'ordering': ['title']},
        ),
        migrations.AlterField(
            model_name='tourpackage',
            name='min_guests',
            field=models.PositiveSmallIntegerField(default=2, help_text='Smallest group a client can book. Every tour takes at least 2 guests. Bookings below this are refused.', validators=[django.core.validators.MinValueValidator(1)]),
        ),
        migrations.RunPython(morning_and_evening, migrations.RunPython.noop),
    ]
