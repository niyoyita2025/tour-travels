from django.db import migrations, models

OLD = 'Hello! I can help you find destinations and tours, check open dates, and explain how booking works.'
NEW = 'Hello! I can help you choose a place to visit, check free dates, and explain how your free visit works.'


def update_greeting(apps, schema_editor):
    """Only a greeting still at the old default changes. One written by staff is kept."""
    apps.get_model('ai_assistant', 'AssistantConfig').objects.filter(greeting=OLD).update(greeting=NEW)


class Migration(migrations.Migration):

    dependencies = [('ai_assistant', '0003_greeting_default_without_prices')]

    operations = [
        migrations.AlterField('assistantconfig', 'greeting', models.TextField(
            default=NEW, help_text='The first message a visitor sees.')),
        migrations.RunPython(update_greeting, migrations.RunPython.noop),
    ]
