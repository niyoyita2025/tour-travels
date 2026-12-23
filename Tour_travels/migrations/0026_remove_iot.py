"""
The IoT sensors part of the website is removed. Its tables (devices, readings, alerts, thresholds), its
migration records and its permissions are deleted from the database.
"""

from django.db import migrations

IOT_TABLES = ['iot_reading', 'iot_alert', 'iot_threshold', 'iot_device']  # children before the devices


def drop_iot(apps, schema_editor):
    connection = schema_editor.connection
    existing = set(connection.introspection.table_names())
    cascade = ' CASCADE' if connection.vendor == 'postgresql' else ''
    with connection.cursor() as cursor:
        for table in IOT_TABLES:
            if table in existing:
                cursor.execute(f'DROP TABLE {connection.ops.quote_name(table)}{cascade}')
        cursor.execute("DELETE FROM django_migrations WHERE app = 'iot'")
    ContentType = apps.get_model('contenttypes', 'ContentType')
    ContentType.objects.filter(app_label='iot').delete()  # their permissions go with them


class Migration(migrations.Migration):

    dependencies = [
        ('Tour_travels', '0025_two_visits_a_day'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('auth', '0012_alter_user_first_name_max_length'),
    ]

    operations = [
        migrations.RunPython(drop_iot, migrations.RunPython.noop),
    ]
