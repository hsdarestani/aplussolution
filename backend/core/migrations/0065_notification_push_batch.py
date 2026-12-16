from django.db import migrations, models

class Migration(migrations.Migration):
    dependencies = [('core', '0064_assistant_time_indexes')]
    operations = [
        migrations.AddField(model_name='notification', name='push_batch_ids', field=models.JSONField(default=list, blank=True)),
        migrations.AddField(model_name='notification', name='push_batch_seen_at', field=models.DateTimeField(blank=True, null=True)),
    ]
