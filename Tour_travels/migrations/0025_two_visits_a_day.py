"""
Two visits a day at every place: 09:00 and 14:00. Unbooked future start times at other hours are removed;
booked ones are kept. The deploy command open_destination_times then opens any missing 09:00 and 14:00 times.
"""

from datetime import date, time

import django.core.validators
from django.db import migrations, models

MORNING, AFTERNOON = time(9, 0), time(14, 0)


def two_visits_a_day(apps, schema_editor):
    ScheduleRule = apps.get_model('Tour_travels', 'ScheduleRule')
    TourSchedule = apps.get_model('Tour_travels', 'TourSchedule')
    for rule in ScheduleRule.objects.select_related('destination'):
        rule.default_start, rule.last_start, rule.interval_hours = MORNING, AFTERNOON, 5
        rule.daily_capacity = max(2 * rule.destination.max_guests, 1)
        rule.save(update_fields=['default_start', 'last_start', 'interval_hours', 'daily_capacity'])
    (TourSchedule.objects
     .filter(destination__schedule_rule__isnull=False, date__gte=date.today(), bookings__isnull=True)
     .exclude(start_time__in=[MORNING, AFTERNOON])
     .delete())


class Migration(migrations.Migration):

    dependencies = [
        ('Tour_travels', '0024_one_group_per_hour'),
    ]

    operations = [
        migrations.AlterField(
            model_name='schedulerule', name='default_start',
            field=models.TimeField(default=time(9, 0), help_text='The first start time of the day.')),
        migrations.AlterField(
            model_name='schedulerule', name='last_start',
            field=models.TimeField(default=time(14, 0), help_text='The latest start time of the day.')),
        migrations.AlterField(
            model_name='schedulerule', name='interval_hours',
            field=models.PositiveSmallIntegerField(
                default=5, help_text='Hours from one start time to the next.',
                validators=[django.core.validators.MinValueValidator(1), django.core.validators.MaxValueValidator(12)])),
        migrations.RunPython(two_visits_a_day, migrations.RunPython.noop),
    ]
