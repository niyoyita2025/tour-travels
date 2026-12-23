"""Every start time now takes one group: the first group to book an hour takes it, at every place."""

from django.db import migrations, models


def one_group_everywhere(apps, schema_editor):
    apps.get_model('Tour_travels', 'TourSchedule').objects.filter(group_only=False).update(group_only=True)


class Migration(migrations.Migration):

    dependencies = [
        ('Tour_travels', '0023_visit_wording'),
    ]

    operations = [
        migrations.AlterField(
            model_name='tourschedule',
            name='group_only',
            field=models.BooleanField(default=True, editable=False, help_text='Always on: one group per start time. The first group to book it takes it.'),
        ),
        migrations.RunPython(one_group_everywhere, migrations.RunPython.noop),
    ]
