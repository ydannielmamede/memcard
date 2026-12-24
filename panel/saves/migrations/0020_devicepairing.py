from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("saves", "0019_alter_auditevent_action")]

    operations = [
        migrations.CreateModel(
            name="DevicePairing",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("code_hash", models.CharField(db_index=True, max_length=64, unique=True)),
                ("polling_secret_hash", models.CharField(db_index=True, max_length=64, unique=True)),
                ("device_name", models.CharField(max_length=80)),
                ("approved_at", models.DateTimeField(blank=True, null=True)),
                ("consumed_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                ("expires_at", models.DateTimeField(db_index=True)),
            ],
        ),
        migrations.AddIndex(
            model_name="devicepairing",
            index=models.Index(fields=["expires_at", "approved_at"], name="saves_devic_expires_718951_idx"),
        ),
    ]
