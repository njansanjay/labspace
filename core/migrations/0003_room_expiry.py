import core.models
from django.db import migrations, models


def backfill_expiry(apps, schema_editor):
    Space = apps.get_model('core', 'Space')
    for space in Space.objects.all().iterator():
        space.expires_at = core.models.six_months_later(space.created_at)
        space.save(update_fields=['expires_at'])


class Migration(migrations.Migration):
    dependencies = [('core', '0002_note_spacefile')]
    operations = [
        migrations.AlterField(model_name='space', name='password', field=models.CharField(blank=True, default='', max_length=128)),
        migrations.AddField(model_name='space', name='expires_at', field=models.DateTimeField(null=True, db_index=True)),
        migrations.RunPython(backfill_expiry, migrations.RunPython.noop),
        migrations.AlterField(model_name='space', name='expires_at', field=models.DateTimeField(default=core.models.six_months_later, db_index=True)),
    ]
