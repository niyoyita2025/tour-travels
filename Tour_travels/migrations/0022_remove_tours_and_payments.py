"""Step 3 of 3: with everything moved to destinations, remove tours, categories, prices and payments."""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [('Tour_travels', '0021_move_tours_to_destinations')]

    operations = [
        migrations.RemoveConstraint('tourschedule', 'unique_tour_slot'),
        migrations.RemoveConstraint('review', 'one_review_per_user_per_package'),
        migrations.RemoveField('tourschedule', 'package'),
        migrations.RemoveField('schedulerule', 'package'),
        migrations.RemoveField('booking', 'package'),
        migrations.RemoveField('review', 'package'),
        migrations.RemoveField('inquiry', 'package'),
        migrations.RemoveField('booking', 'total_price'),
        migrations.RemoveField('booking', 'payment_status'),
        migrations.RemoveField('sitesettings', 'payment_phone'),
        migrations.RemoveField('sitesettings', 'payment_instructions'),
        migrations.DeleteModel('Payment'),
        migrations.DeleteModel('TourPhoto'),
        migrations.DeleteModel('TourPackage'),
        migrations.DeleteModel('Category'),
        migrations.AlterField('booking', 'destination', models.ForeignKey(
            'Tour_travels.Destination', on_delete=django.db.models.deletion.PROTECT, related_name='bookings',
            help_text='The place the guest booked. The visit starts here.')),
        migrations.AlterField('tourschedule', 'destination', models.ForeignKey(
            'Tour_travels.Destination', on_delete=django.db.models.deletion.CASCADE, related_name='schedules')),
        migrations.AlterField('schedulerule', 'destination', models.OneToOneField(
            'Tour_travels.Destination', on_delete=django.db.models.deletion.CASCADE, related_name='schedule_rule')),
        migrations.AlterField('review', 'destination', models.ForeignKey(
            'Tour_travels.Destination', on_delete=django.db.models.deletion.CASCADE, related_name='reviews')),
        migrations.AddConstraint('tourschedule', models.UniqueConstraint(
            fields=('destination', 'date', 'start_time'), name='unique_visit_slot')),
        migrations.AddConstraint('review', models.UniqueConstraint(
            fields=('destination', 'user'), name='one_review_per_user_per_destination')),
    ]
