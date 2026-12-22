from django.db import migrations

OLD_GREETING = ('Hello! I can help you find destinations and tours, check prices and open dates, '
                'and explain how booking works.')
NEW_GREETING = ('Hello! I can help you find destinations and tours, check open dates, '
                'and explain how booking works.')


def drop_prices_from_greeting(apps, schema_editor):
    """Prices are no longer shown to visitors. Replace the old default greeting only; a customised greeting is kept."""
    AssistantConfig = apps.get_model('ai_assistant', 'AssistantConfig')
    AssistantConfig.objects.filter(greeting=OLD_GREETING).update(greeting=NEW_GREETING)


class Migration(migrations.Migration):

    dependencies = [
        ('ai_assistant', '0001_initial'),
    ]

    operations = [
        migrations.RunPython(drop_prices_from_greeting, migrations.RunPython.noop),
    ]
