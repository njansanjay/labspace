from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('core', '0003_room_expiry')]

    operations = [
        migrations.AddField(
            model_name='space', name='name',
            field=models.CharField(blank=True, default='', max_length=80),
        ),
    ]
