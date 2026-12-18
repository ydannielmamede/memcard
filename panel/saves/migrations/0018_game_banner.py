from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("saves", "0017_conflict_resolution_reason"),
    ]

    operations = [
        migrations.AddField(
            model_name="game",
            name="banner",
            field=models.ImageField(blank=True, upload_to="banners/"),
        ),
        migrations.AddField(
            model_name="game",
            name="banner_source_id",
            field=models.CharField(blank=True, max_length=64),
        ),
        migrations.AddField(
            model_name="game",
            name="banner_checked_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
