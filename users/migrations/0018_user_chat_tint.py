from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("users", "0017_user_avatar"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="chat_tint",
            field=models.CharField(
                blank=True,
                default="",
                help_text="Fond pastel des messages, dérivé de la photo. Vide sans photo.",
                max_length=7,
                verbose_name="Teinte des messages",
            ),
        ),
    ]
