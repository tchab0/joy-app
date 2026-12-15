from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("users", "0016_user_calendar_feed_token"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="avatar",
            field=models.ImageField(
                blank=True,
                help_text="Petite photo affichée dans les salons de chat.",
                upload_to="avatars/",
                verbose_name="Photo",
            ),
        ),
    ]
