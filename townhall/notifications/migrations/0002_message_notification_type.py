from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("notifications", "0001_initial"),
    ]

    operations = [
        migrations.AlterField(
            model_name="notification",
            name="notification_type",
            field=models.CharField(
                choices=[
                    ("reaction", "Reaction on post"),
                    ("comment", "Comment on post"),
                    ("like", "Like on post"),
                    ("new_event", "New event created"),
                    ("event_update", "Event updated"),
                    ("event_cancel", "Event canceled"),
                    ("event_reminder", "Event reminder"),
                    ("message", "New chat message"),
                ],
                max_length=20,
            ),
        ),
    ]
