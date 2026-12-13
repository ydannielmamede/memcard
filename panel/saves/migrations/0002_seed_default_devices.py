from django.db import migrations


def seed_devices(apps, schema_editor):
    Device = apps.get_model("saves", "Device")
    defaults = [
        ("pc", "pc", "PC (RetroArch + Ludusavi)"),
        ("android", "android", "Android (RetroArch / Standalone)"),
        ("iphone", "iphone", "iPhone (RetroArch iOS)"),
        ("rg35xx", "rg35xx", "RG35XX Plus (muOS)"),
        ("switch", "switch", "Nintendo Switch (JKSV / RetroArch)"),
    ]
    for name, slug, notes in defaults:
        Device.objects.get_or_create(
            name=name,
            defaults={"slug": slug, "notes": notes},
        )


def unseed_devices(apps, schema_editor):
    pass


class Migration(migrations.Migration):
    dependencies = [
        ("saves", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(seed_devices, unseed_devices),
    ]
