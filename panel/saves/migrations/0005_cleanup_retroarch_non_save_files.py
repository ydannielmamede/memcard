from pathlib import PurePosixPath

from django.db import migrations

NON_SAVE_EXTENSIONS = {
    ".lrtl",
    ".slangp",
    ".slang",
    ".glslp",
    ".glsl",
    ".cgp",
    ".cg",
    ".params",
    ".rmp",
    ".opt",
    ".cht",
}

RETROARCH_IGNORED_SUBDIRS = {
    "assets",
    "autoconfig",
    "cheats",
    "config",
    "cores",
    "database",
    "downloads",
    "filters",
    "info",
    "logs",
    "overlays",
    "playlists",
    "records",
    "remaps",
    "screenshots",
    "shaders",
    "system",
    "thumbnails",
}


def _is_retroarch_non_save(rel_path: str) -> bool:
    if not rel_path:
        return False
    norm = rel_path.replace("\\", "/").lstrip("/")
    path = PurePosixPath(norm)
    if path.suffix.lower() in NON_SAVE_EXTENSIONS:
        return True
    parts_lower = tuple(part.lower() for part in path.parts)
    if len(parts_lower) >= 3 and parts_lower[0] == "retroarch":
        if parts_lower[1] in RETROARCH_IGNORED_SUBDIRS:
            return True
        if (
            len(parts_lower) >= 4
            and parts_lower[1] == "deleted"
            and parts_lower[2] in RETROARCH_IGNORED_SUBDIRS
        ):
            return True
    return False


def cleanup_retroarch_non_save_files(apps, schema_editor):
    Game = apps.get_model("saves", "Game")
    SaveVersion = apps.get_model("saves", "SaveVersion")
    TrackedFile = apps.get_model("saves", "TrackedFile")
    Conflict = apps.get_model("saves", "Conflict")

    affected_game_ids: set[int] = set()

    conflict_ids: list[int] = []
    for conflict in Conflict.objects.all().only("id", "game_id", "relative_path"):
        if _is_retroarch_non_save(conflict.relative_path):
            conflict_ids.append(conflict.id)
            affected_game_ids.add(conflict.game_id)
    if conflict_ids:
        Conflict.objects.filter(id__in=conflict_ids).delete()

    version_ids: list[int] = []
    for version in SaveVersion.objects.all().only(
        "id", "game_id", "relative_path", "origin_path"
    ):
        if _is_retroarch_non_save(version.relative_path) or _is_retroarch_non_save(
            version.origin_path
        ):
            version_ids.append(version.id)
            affected_game_ids.add(version.game_id)
    if version_ids:
        SaveVersion.objects.filter(id__in=version_ids).delete()

    tracked_ids = [
        tf.id
        for tf in TrackedFile.objects.all().only("id", "relative_path")
        if _is_retroarch_non_save(tf.relative_path)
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
        ("saves", "0004_alter_conflict_reason"),
    ]

    operations = [
        migrations.RunPython(cleanup_retroarch_non_save_files, noop_reverse),
    ]
