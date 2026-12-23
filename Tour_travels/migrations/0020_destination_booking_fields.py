"""Step 1 of 3: guests book destinations directly. Adds the new columns, all optional for now."""

import django.core.validators
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [('Tour_travels', '0019_storedfile')]

    operations = [
        migrations.AddField('destination', 'meeting_point', models.CharField(
            blank=True, max_length=160,
            help_text='Where the guide meets guests. Leave blank to agree it with each group.')),
        migrations.AddField('destination', 'min_guests', models.PositiveSmallIntegerField(
            'smallest group', default=2, validators=[django.core.validators.MinValueValidator(1)],
            help_text='Bookings for fewer guests are refused.')),
        migrations.AddField('destination', 'max_guests', models.PositiveSmallIntegerField(
            'largest group', default=8, validators=[django.core.validators.MinValueValidator(1)])),
        migrations.AddField('booking', 'extra_places', models.ManyToManyField(
            'Tour_travels.Destination', blank=True, related_name='extra_bookings',
            help_text='Other places the guest would like to see during the same visit.')),
        migrations.AddField('tourschedule', 'destination', models.ForeignKey(
            'Tour_travels.Destination', null=True, on_delete=django.db.models.deletion.CASCADE,
            related_name='schedules')),
        migrations.AlterField('schedulerule', 'package', models.OneToOneField(
            'Tour_travels.TourPackage', null=True, on_delete=django.db.models.deletion.CASCADE,
            related_name='schedule_rule')),
        migrations.AddField('schedulerule', 'destination', models.OneToOneField(
            'Tour_travels.Destination', null=True, on_delete=django.db.models.deletion.CASCADE,
            related_name='schedule_rule')),
        migrations.AddField('review', 'destination', models.ForeignKey(
            'Tour_travels.Destination', null=True, on_delete=django.db.models.deletion.CASCADE,
            related_name='reviews')),
        migrations.AddField('inquiry', 'destination', models.ForeignKey(
            'Tour_travels.Destination', null=True, blank=True, on_delete=django.db.models.deletion.SET_NULL,
            related_name='inquiries')),
    ]
