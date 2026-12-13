from pathlib import PurePosixPath
import re

from django.db import migrations

MANIFEST_NAMES = {"manifest.server", "manifest.local"}
SYNC_CONFLICT_RE = re.compile(
    r"^(?P<base>.+?)\.sync-conflict-\d{8}-\d{6}-[A-Z0-9]+(?P<ext>\.[^.]+)$",
    re.IGNORECASE,
)
DELETED_TS_RE = re.compile(
    r"^(?P<base>.+?)\.(?:\d{8}[-_]\d{6}|\d{10,14})(?P<ext>\.[^.]+)$"
)


def _is_retroarch_manifest(rel_path: str) -> bool:
    if not rel_path:
        return False
    name = PurePosixPath(rel_path.replace("\\", "/")).name.lower()
    if name in MANIFEST_NAMES or name.startswith(("manifest.server.", "manifest.local.")):
        return True
    for pattern in (SYNC_CONFLICT_RE, DELETED_TS_RE):
        match = pattern.match(name)
        if match and f"{match.group('base')}{match.group('ext')}" in MANIFEST_NAMES:
            return True
    return False


def cleanup_retroarch_manifests(apps, schema_editor):
    Game = apps.get_model("saves", "Game")
    SaveVersion = apps.get_model("saves", "SaveVersion")
    TrackedFile = apps.get_model("saves", "TrackedFile")
    Conflict = apps.get_model("saves", "Conflict")

    affected_game_ids: set[int] = set()

    conflict_ids: list[int] = []
    for conflict in Conflict.objects.all().only("id", "game_id", "relative_path"):
        if _is_retroarch_manifest(conflict.relative_path):
            conflict_ids.append(conflict.id)
            affected_game_ids.add(conflict.game_id)
    if conflict_ids:
        Conflict.objects.filter(id__in=conflict_ids).delete()

    version_ids: list[int] = []
    for version in SaveVersion.objects.all().only(
        "id", "game_id", "relative_path", "origin_path"
    ):
        if _is_retroarch_manifest(version.relative_path) or _is_retroarch_manifest(
            version.origin_path
        ):
            version_ids.append(version.id)
            affected_game_ids.add(version.game_id)
    if version_ids:
        SaveVersion.objects.filter(id__in=version_ids).delete()

    tracked_ids = [
        tf.id
        for tf in TrackedFile.objects.all().only("id", "relative_path")
        if _is_retroarch_manifest(tf.relative_path)
    ]
    if tracked_ids:
        TrackedFile.objects.filter(id__in=tracked_ids).delete()

    for game_id in affected_game_ids:
        has_versions = SaveVersion.objects.filter(game_id=game_id).exists()
        has_conflicts = Conflict.objects.filter(game_id=game_id).exists()
        if not has_versions and not has_conflicts:
            Game.objects.filter(id=game_id).delete()


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):
    dependencies = [
        ("saves", "0002_seed_default_devices"),
    ]

    operations = [
        migrations.RunPython(cleanup_retroarch_manifests, noop_reverse),
    ]
