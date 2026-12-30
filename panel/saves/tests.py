from __future__ import annotations

import hashlib
import json
import os
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from saves.models import Conflict, Device, Game, SaveVersion, ScanRun, TrackedFile
from saves.services.archive import resolve_download_path
from saves.services.covers import fetch_cover_for_game
from saves.services.parser import clean_game_name, parse_save_path, search_query_name
from saves.services.retention import prune_old_versions
from saves.services.scanner import scan_saves


class ParserTests(TestCase):
    def test_cache_logs_crash_dumps_and_client_metadata_are_ignored(self):
        from saves.services.parser import is_ignored_file

        ignored_paths = (
            "retroarch/cache/Snes9x/state.srm",
            "retroarch/logs/retroarch.log",
            "retroarch/saves/Snes9x/crash.dmp",
            "retroarch/saves/Snes9x/core.stackdump",
            "pc/Hades/manifest.json",
            "retroarch/saves/Snes9x/retroarch-cloud-sync.json",
            "retroarch/saves/Snes9x/save.cache",
        )
        for path in ignored_paths:
            with self.subTest(path=path):
                self.assertTrue(is_ignored_file(path))

    def test_retroarch_plan_layout(self):
        parsed = parse_save_path("retroarch/saves/Snes9x/Super Mario World (USA).srm")
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.game_name, "Super Mario World")
        self.assertEqual(parsed.platform, "SNES")
        self.assertEqual(parsed.core, "Snes9x")
        self.assertEqual(parsed.kind, SaveVersion.Kind.SRM)
        self.assertFalse(parsed.is_deleted_copy)

    def test_retroarch_deleted_copy(self):
        parsed = parse_save_path(
            "retroarch/deleted/saves/gpSP/Metroid Fusion (USA).20261212-103000.srm"
        )
        self.assertIsNotNone(parsed)
        self.assertTrue(parsed.is_deleted_copy)
        self.assertEqual(parsed.kind, SaveVersion.Kind.DELETED)
        self.assertEqual(parsed.origin_path, "retroarch/saves/gpSP/Metroid Fusion (USA).srm")
        self.assertEqual(parsed.platform, "GBA")
        self.assertEqual(parsed.game_name, "Metroid Fusion")

    def test_jksv_and_pc_layouts(self):
        jksv = parse_save_path("jksv/Zelda Tears of the Kingdom/2026-12-12.zip")
        self.assertEqual(jksv.platform, "Nintendo Switch")
        self.assertEqual(jksv.kind, SaveVersion.Kind.JKSV)
        self.assertEqual(jksv.device_hint, "switch")

        jksv_pc = parse_save_path("jksv/Super Mario Odyssey/PC - 2026-12-13_12-30-00.zip")
        self.assertEqual(jksv_pc.platform, "Nintendo Switch")
        self.assertEqual(jksv_pc.kind, SaveVersion.Kind.JKSV)
        self.assertEqual(jksv_pc.device_hint, "pc")

        pc = parse_save_path("pc/Hades II/Hades II_17-12-2026_10-00-00.zip")
        self.assertEqual(pc.platform, "PC")
        self.assertEqual(pc.kind, SaveVersion.Kind.PC)
        self.assertEqual(pc.device_hint, "pc")

    def test_pc_loose_files_are_not_save_versions_but_zip_archives_are(self):
        loose_paths = (
            "pc/Megabonk/progress.json",
            "pc/Megabonk/controller_config.json",
            "pc/Megabonk/drive-0/save.dat",
            "pc/Megabonk/mapping.yaml",
        )
        for path in loose_paths:
            with self.subTest(path=path):
                self.assertIsNone(parse_save_path(path))

        archive = parse_save_path("pc/Megabonk/Megabonk_17-12-2026_10-00-00.zip")
        self.assertIsNotNone(archive)
        self.assertEqual(archive.platform, "PC")
        self.assertEqual(archive.kind, SaveVersion.Kind.PC)

    def test_pc_cached_shaders_are_ignored(self):
        self.assertIsNone(
            parse_save_path(
                "pc/Lego Harry Potter Years 5-7/drive-0/home/user/"
                "AppData/Roaming/WB Games/LEGO Harry Potter 2/"
                "CachedShaders/engineHash.dat"
            )
        )
        self.assertIsNone(
            parse_save_path("pc/Lego Harry Potter Years 5-7/CACHEDSHADERS/0xffe582f6.shader")
        )
        self.assertIsNotNone(
            parse_save_path("pc/Lego Harry Potter Years 5-7/Lego_17-12-2026_10-00-00.zip")
        )

    def test_pc_ludusavi_mapping_metadata_is_ignored(self):
        self.assertIsNone(parse_save_path("pc/Lego Harry Potter Years 5-7/mapping.yaml"))
        self.assertIsNone(
            parse_save_path("pc/Lego Harry Potter Years 5-7/drive-0/home/user/mapping.yaml")
        )
        self.assertIsNotNone(
            parse_save_path("pc/Lego Harry Potter Years 5-7/Lego_17-12-2026_10-00-00.zip")
        )

    def test_pc_ludusavi_hidden_save_directories_are_scanned(self):
        for directory in (".local", ".wine"):
            parsed = parse_save_path(
                f"pc/Test Game/drive-0/home/user/{directory}/share/game/save.zip"
            )
            self.assertIsNotNone(parsed)
            self.assertEqual(parsed.game_name, "Test Game")

        self.assertIsNone(parse_save_path("pc/Test Game/drive-0/home/user/.cache/game/save.dat"))

    def test_pc_timestamped_zip_is_parsed_as_one_game_save(self):
        parsed = parse_save_path("pc/Far Far West/Far Far West_16-12-2026_19-52-41.zip")
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.game_name, "Far Far West")
        self.assertEqual(parsed.kind, SaveVersion.Kind.PC)

    def test_sync_conflict_and_ignored_screenshots(self):
        self.assertIsNone(parse_save_path("state/Snes9x/Super Mario World (USA).state.auto.png"))
        parsed = parse_save_path(
            "file/gpSP/Metroid Fusion (USA, Australia).sync-conflict-20240730-000540-RWYEDED.srm"
        )
        self.assertTrue(parsed.is_sync_conflict)
        self.assertTrue(parsed.is_deleted_copy)
        self.assertEqual(parsed.origin_path, "file/gpSP/Metroid Fusion (USA, Australia).srm")

    def test_retroarch_cloud_sync_manifests_are_ignored(self):
        for rel in (
            "retroarch/manifest.server",
            "retroarch/manifest.local",
            "retroarch/manifest.server.bak",
            "retroarch/deleted/manifest.20261212-103000.server",
            "retroarch/manifest.sync-conflict-20261212-103000-ABCDEFG.server",
        ):
            self.assertIsNone(parse_save_path(rel), msg=f"Should ignore {rel}")

    def test_retroarch_shaders_configs_and_non_save_dirs_are_ignored(self):
        for rel in (
            "retroarch/config/Snes9x/Snes9x.slangp",
            "retroarch/shaders/presets/Snes9x/Snes9x.slangp",
            "retroarch/Snes9x.slangp",
            "retroarch/deleted/config/Snes9x/Snes9x.20261213-112000.slangp",
            "retroarch/deleted/shaders/presets/Snes9x/Snes9x.slangp",
            "retroarch/config/Snes9x/Snes9x.opt",
            "retroarch/config/remaps/Snes9x/Snes9x.rmp",
            "retroarch/remaps/Snes9x/Snes9x.rmp",
            "retroarch/cheats/Nintendo - SNES/Super Mario World.cht",
            "retroarch/playlists/logs/Super Mario World.lrtl",
            "retroarch/system/scph5501.bin",
            "retroarch/thumbnails/Nintendo - SNES/Named_Boxarts/Super Mario World.png",
            "file/Snes9x/Snes9x.slangp",
            "retroarch/saves/Snes9x/Snes9x.glslp",
        ):
            self.assertIsNone(parse_save_path(rel), msg=f"Should ignore {rel}")

        # Real saves must still be parsed normally
        real = parse_save_path("retroarch/saves/Snes9x/System Shock (USA).srm")
        self.assertIsNotNone(real)
        self.assertEqual(real.game_name, "System Shock")
        self.assertEqual(real.platform, "SNES")

    def test_clean_and_query_names(self):
        self.assertEqual(
            clean_game_name("Legend of Zelda, The - Majora's Mask (USA).srm"),
            "Legend of Zelda, The - Majora's Mask",
        )
        self.assertEqual(
            search_query_name("Legend of Zelda, The - Majora's Mask"),
            "The Legend of Zelda - Majora's Mask",
        )

    def test_pc_parse_save_path_strips_release_noise(self):
        noisy = parse_save_path("pc/ULTRAKILL SteamRIP com/ULTRAKILL_01-01-2026_12-00-00.zip")
        clean = parse_save_path("pc/Ultrakill/Ultrakill_01-01-2026_12-00-00.zip")
        self.assertIsNotNone(noisy)
        self.assertIsNotNone(clean)
        self.assertEqual(noisy.game_name, "ULTRAKILL")
        self.assertEqual(noisy.canonical_key, clean.canonical_key)

        domain_dir = parse_save_path("pc/Celeste.Build.123456.GOG-Games.to/save.zip")
        self.assertIsNotNone(domain_dir)
        self.assertEqual(domain_dir.game_name, "Celeste")

        # Sequels and legitimate words must stay distinct
        p1 = parse_save_path("pc/Portal/save.zip")
        p2 = parse_save_path("pc/Portal 2/save.zip")
        self.assertNotEqual(p1.canonical_key, p2.canonical_key)


class ScannerConflictAndRetentionTests(TestCase):
    def setUp(self):
        self.tmp_root = Path(self._create_tmp_dir("saves"))
        self.tmp_archive = Path(self._create_tmp_dir("archive"))
        self.tmp_media = Path(self._create_tmp_dir("media"))
        self._override = override_settings(
            SAVES_ROOT=self.tmp_root,
            SNAPSHOT_ARCHIVE_DIR=self.tmp_archive,
            MEDIA_ROOT=self.tmp_media,
            CONFLICT_WINDOW_MINUTES=30,
            ALLOW_RESTORE=False,
        )
        self._override.enable()
        self.addCleanup(self._override.disable)

    def _create_tmp_dir(self, suffix: str) -> Path:
        import tempfile

        d = Path(tempfile.mkdtemp(prefix=f"memcard-{suffix}-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(d, ignore_errors=True))
        return d

    def _write_save(self, rel: str, data: bytes, mtime: float | None = None) -> Path:
        full = self.tmp_root / rel
        full.parent.mkdir(parents=True, exist_ok=True)
        full.write_bytes(data)
        if mtime is not None:
            os.utime(full, (mtime, mtime))
        return full

    def test_changed_during_capture_is_retried_without_advancing_index(self):
        from saves.services.archive import read_version_bytes, store_snapshot

        self._write_save("retroarch/saves/Snes9x/Race.srm", b"progress v1")

        def concurrent_write(source, digest):
            source.write_bytes(b"progress v2")
            return store_snapshot(source, digest)

        with patch("saves.services.scanner.store_snapshot", side_effect=concurrent_write):
            run = scan_saves()
        self.assertEqual(run.files_skipped, 1)
        self.assertFalse(SaveVersion.objects.exists())
        self.assertFalse(TrackedFile.objects.exists())
        self.assertEqual(scan_saves().new_versions, 1)
        version = SaveVersion.objects.get()
        self.assertEqual(read_version_bytes(version), b"progress v2")
        self.assertEqual(version.sha256, hashlib.sha256(b"progress v2").hexdigest())

    def test_incremental_scan_and_historical_download(self):
        rel = "retroarch/saves/Snes9x/Chrono Trigger (USA).srm"
        self._write_save(rel, b"SAVE-V1-BYTES", mtime=1700000000)

        run1 = scan_saves()
        self.assertEqual(run1.status, ScanRun.Status.OK)
        self.assertEqual(run1.new_versions, 1)
        self.assertEqual(run1.files_skipped, 0)

        # Second scan without changes skips the file
        run2 = scan_saves()
        self.assertEqual(run2.files_skipped, 1)
        self.assertEqual(run2.new_versions, 0)

        # Overwrite file with new content 2 hours later (outside conflict window)
        self._write_save(rel, b"SAVE-V2-NEWER", mtime=1700007200)
        run3 = scan_saves()
        self.assertEqual(run3.new_versions, 1)

        versions = list(SaveVersion.objects.filter(relative_path=rel).order_by("modified_at"))
        self.assertEqual(len(versions), 2)
        v1, v2 = versions
        self.assertEqual(resolve_download_path(v1).read_bytes(), b"SAVE-V1-BYTES")
        self.assertEqual(resolve_download_path(v2).read_bytes(), b"SAVE-V2-NEWER")

    def test_scanner_descends_into_ludusavi_hidden_save_directories(self):
        import zipfile

        local_zip = self.tmp_root / "pc/Test Game/Test Game_17-12-2026_10-00-00.zip"
        local_zip.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(local_zip, "w") as archive:
            archive.writestr("drive-0/home/user/.local/share/game/save.dat", b"LOCAL-SAVE")
            archive.writestr("drive-0/home/user/.wine/drive_c/game/save.dat", b"WINE-SAVE")
        self._write_save(
            "pc/Test Game/drive-0/home/user/.cache/game/cache.dat",
            b"NOT-A-SAVE",
        )

        run = scan_saves()

        self.assertEqual(run.files_seen, 1)
        self.assertEqual(run.new_versions, 1)
        self.assertEqual(SaveVersion.objects.count(), 1)

    def test_scanner_indexes_timestamped_pc_backup_as_single_file(self):
        import zipfile

        archive = self.tmp_root / "pc" / "Test Game" / "Test Game_16-12-2026_19-52-41.zip"
        archive.parent.mkdir(parents=True)
        with zipfile.ZipFile(archive, "w") as packed:
            packed.writestr("mapping.yaml", "name: Test Game\n")
            packed.writestr("drive-0/save.dat", b"GAME-SAVE")

        run = scan_saves()

        self.assertEqual(run.files_seen, 1)
        self.assertEqual(run.new_versions, 1)
        self.assertEqual(
            SaveVersion.objects.get().relative_path,
            "pc/Test Game/Test Game_16-12-2026_19-52-41.zip",
        )

    def test_pc_conflict_ingestion_ignores_empty_remote_hash_only(self):
        import json
        import zipfile

        remote_zip = self.tmp_root / "pc/Test Game/Test Game_16-12-2026_19-52-41.zip"
        remote_zip.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(remote_zip, "w") as archive:
            archive.writestr("drive-0/save.dat", b"REMOTE-SAVE")
        conflicts_dir = self.tmp_root / "pc" / ".memcard-conflicts"
        conflicts_dir.mkdir(parents=True)
        conflict_zip = "CONFLICT-test-game-device-20261216-120000.zip"
        (conflicts_dir / conflict_zip).write_bytes(b"LOCAL-CONFLICT-SNAPSHOT")
        descriptor = {
            "game": "Test Game",
            "pc_folder": "Test Game",
            "remote_hash": "",
            "local_hash": "local-save-hash",
            "pc_conflict_zip": conflict_zip,
            "hostname": "test-pc-device",
        }
        descriptor_path = conflicts_dir / "test-game.json"
        descriptor_path.write_text(json.dumps(descriptor), encoding="utf-8")

        first_run = scan_saves()
        self.assertEqual(first_run.conflicts_opened, 0)
        self.assertEqual(Conflict.objects.count(), 0)

        descriptor["remote_hash"] = "remote-save-hash"
        descriptor_path.write_text(json.dumps(descriptor), encoding="utf-8")
        second_run = scan_saves()
        self.assertEqual(second_run.conflicts_opened, 1)
        conflict = Conflict.objects.get()
        self.assertEqual(conflict.reason, Conflict.Reason.PC_CONFLICT)

        (conflicts_dir / "test-game.resolved.json").write_text(
            json.dumps(
                {
                    "chosen_side": "remote",
                    "resolved_at": "2026-12-16T12:05:00+00:00",
                    "resolution_reason": "converged",
                }
            ),
            encoding="utf-8",
        )
        third_run = scan_saves()
        conflict.refresh_from_db()
        self.assertEqual(third_run.conflicts_opened, 0)
        self.assertIsNotNone(conflict.resolved_at)
        self.assertEqual(conflict.chosen_id, conflict.versions.get(is_deleted_copy=False).id)

        with zipfile.ZipFile(
            self.tmp_root / "pc/Test Game/Test Game_17-12-2026_19-52-41.zip", "w"
        ) as archive:
            archive.writestr("drive-0/save.dat", b"REMOTE-SAVE-AFTER-RESOLUTION")
        fourth_run = scan_saves()
        self.assertEqual(fourth_run.conflicts_opened, 0)
        self.assertEqual(Conflict.objects.count(), 1)

    def test_normal_consecutive_syncs_do_not_open_conflict(self):
        rel = "retroarch/saves/gpSP/Golden Sun (USA).srm"
        self._write_save(rel, b"SESSION-1-PROGRESS", mtime=1700000000)
        run1 = scan_saves()
        self.assertEqual(run1.conflicts_opened, 0)

        # Normal newer save 5 minutes later on same/unknown device -> history only, no conflict
        self._write_save(rel, b"SESSION-2-PROGRESS", mtime=1700000300)
        run2 = scan_saves()

        self.assertEqual(run2.new_versions, 1)
        self.assertEqual(run2.conflicts_opened, 0)
        self.assertEqual(Conflict.objects.count(), 0)
        self.assertEqual(SaveVersion.objects.filter(relative_path=rel).count(), 2)

    def test_older_mtime_overwrite_opens_conflict_and_full_rescan_does_not_duplicate(self):
        rel = "retroarch/saves/gpSP/Golden Sun (USA).srm"
        self._write_save(rel, b"PROGRESS-NEWER", mtime=1700000300)
        scan_saves()

        # Overwritten by an older save with a different hash -> conflict!
        self._write_save(rel, b"PROGRESS-OLDER", mtime=1700000000)
        run2 = scan_saves()

        self.assertEqual(run2.conflicts_opened, 1)
        conflict = Conflict.objects.get()
        self.assertEqual(conflict.reason, Conflict.Reason.OLDER_OVERWRITE)
        self.assertTrue(conflict.is_open)
        self.assertEqual(conflict.versions.count(), 2)

        # Full rescan must recognize the currently active older hash and not duplicate it
        run3 = scan_saves(full=True)
        self.assertEqual(run3.new_versions, 0)
        self.assertEqual(SaveVersion.objects.filter(relative_path=rel).count(), 2)

    def test_distinct_known_devices_within_window_open_two_hashes_conflict(self):
        rel = "standalone/PPSSPP-Ext/Crisis Core (USA).sav"
        self._write_save(rel, b"PC-PROGRESS", mtime=1700000000)
        scan_saves()
        pc, _ = Device.objects.get_or_create(name="pc")
        SaveVersion.objects.filter(relative_path=rel).update(device=pc)

        # Same known device saving again within 5 min -> no conflict
        orig_parse = parse_save_path

        def parse_as(device_name: str):
            def _wrapped(path_str: str):
                parsed = orig_parse(path_str)
                if parsed is None:
                    return None
                from dataclasses import replace

                return replace(parsed, device_hint=device_name)

            return _wrapped

        self._write_save(rel, b"PC-PROGRESS-2", mtime=1700000120)
        with patch("saves.services.scanner.parse_save_path", side_effect=parse_as("pc")):
            run_same = scan_saves()
        self.assertEqual(run_same.conflicts_opened, 0)
        self.assertEqual(Conflict.objects.count(), 0)

        # Different known device saving within 5 min -> TWO_HASHES conflict
        self._write_save(rel, b"SWITCH-PROGRESS", mtime=1700000240)
        with patch("saves.services.scanner.parse_save_path", side_effect=parse_as("switch")):
            run_diff = scan_saves()
        self.assertEqual(run_diff.conflicts_opened, 1)
        conflict = Conflict.objects.get()
        self.assertEqual(conflict.reason, Conflict.Reason.TWO_HASHES)
        self.assertEqual(conflict.versions.count(), 2)

    def test_rtc_files_never_trigger_conflicts(self):
        rtc_rel = "retroarch/saves/Gambatte/Pokemon - Silver Version (USA).rtc"
        del_rel = "retroarch/deleted/saves/Gambatte/Pokemon - Silver Version (USA).rtc"
        self._write_save(rtc_rel, b"RTC-NEW!", mtime=1700000300)
        scan_saves()
        self._write_save(rtc_rel, b"RTC-OLD!", mtime=1700000000)
        self._write_save(del_rel, b"RTC-DEL!", mtime=1700000200)
        run = scan_saves()
        self.assertEqual(run.conflicts_opened, 0)
        self.assertEqual(Conflict.objects.count(), 0)
        self.assertEqual(SaveVersion.objects.filter(relative_path=rtc_rel).count(), 2)

    def test_resolved_sync_conflict_does_not_reopen_on_subsequent_syncs(self):
        active_rel = "file/gpSP/Metroid Fusion (USA, Australia).srm"
        conflict_rel = (
            "file/gpSP/Metroid Fusion (USA, Australia).sync-conflict-20240730-000540-RWYEDED.srm"
        )
        self._write_save(active_rel, b"ACTIVE-V1", mtime=1700000000)
        self._write_save(conflict_rel, b"CONFLICT-OLD", mtime=1700000000)
        run1 = scan_saves()
        self.assertEqual(run1.conflicts_opened, 1)

        # User resolves the conflict in read-only mode (leaving .sync-conflict-* on disk)
        conflict = Conflict.objects.get()
        conflict.resolved_at = timezone.now()
        conflict.save(update_fields=["resolved_at"])

        # Subsequent normal save must NOT re-open a conflict for the already-resolved copy
        self._write_save(active_rel, b"ACTIVE-V2", mtime=1700000600)
        run2 = scan_saves()
        self.assertEqual(run2.new_versions, 1)
        self.assertEqual(run2.conflicts_opened, 0)
        self.assertEqual(Conflict.objects.filter(resolved_at__isnull=True).count(), 0)

    def test_conflict_detected_on_deleted_copy(self):
        active_rel = "retroarch/saves/Snes9x/Super Mario World (USA).srm"
        deleted_rel = "retroarch/deleted/saves/Snes9x/Super Mario World (USA).srm"
        self._write_save(active_rel, b"VERSION-NEW", mtime=1700000500)
        self._write_save(deleted_rel, b"VERSION-OLD-PRESERVED", mtime=1700000400)

        run = scan_saves()
        self.assertEqual(run.conflicts_opened, 1)
        conflict = Conflict.objects.get()
        self.assertEqual(conflict.reason, Conflict.Reason.DELETED_COPY)
        self.assertEqual(conflict.relative_path, active_rel)
        self.assertEqual(conflict.versions.count(), 2)

    def test_states_and_jksv_do_not_trigger_conflicts(self):
        state_rel = "retroarch/states/Snes9x/Super Mario World (USA).state1"
        self._write_save(state_rel, b"STATE-A", mtime=1700000000)
        scan_saves()
        self._write_save(state_rel, b"STATE-B", mtime=1700000060)
        run = scan_saves()
        self.assertEqual(run.conflicts_opened, 0)
        self.assertEqual(Conflict.objects.count(), 0)

    def test_retroarch_manifest_changes_never_index_or_conflict(self):
        rel = "retroarch/manifest.server"
        self._write_save(rel, b'{"v": 1}', mtime=1700000000)
        run1 = scan_saves()
        self._write_save(rel, b'{"v": 2}', mtime=1700000060)
        run2 = scan_saves()
        self.assertEqual(run1.files_seen, 0)
        self.assertEqual(run2.files_seen, 0)
        self.assertEqual(SaveVersion.objects.count(), 0)
        self.assertEqual(Conflict.objects.count(), 0)

    def test_manifest_cleanup_migration_removes_only_manifest_records(self):
        from importlib import import_module

        from django.apps import apps as django_apps
        from django.utils import timezone

        migration_mod = import_module("saves.migrations.0003_cleanup_retroarch_manifests")
        now = timezone.now()

        # Real game save (must remain intact)
        real_game = Game.objects.create(
            name="Super Mario World",
            canonical_key="super-mario-world",
            platform="SNES",
            core="Snes9x",
        )
        SaveVersion.objects.create(
            game=real_game,
            relative_path="retroarch/saves/Snes9x/Super Mario World (USA).srm",
            sha256="a" * 64,
            size=1024,
            modified_at=now,
        )
        TrackedFile.objects.create(
            relative_path="retroarch/saves/Snes9x/Super Mario World (USA).srm",
            size=1024,
            mtime_ns=1,
            last_sha256="a" * 64,
        )

        # False manifest.server game, versions, tracked file, and conflict
        manifest_game = Game.objects.create(
            name="manifest.server",
            canonical_key="manifest-server",
            platform="RetroArch",
        )
        v1 = SaveVersion.objects.create(
            game=manifest_game,
            relative_path="retroarch/manifest.server",
            sha256="b" * 64,
            size=100,
            modified_at=now,
        )
        v2 = SaveVersion.objects.create(
            game=manifest_game,
            relative_path="retroarch/manifest.server",
            sha256="c" * 64,
            size=120,
            modified_at=now,
        )
        TrackedFile.objects.create(
            relative_path="retroarch/manifest.server",
            size=120,
            mtime_ns=2,
            last_sha256="c" * 64,
        )
        conflict = Conflict.objects.create(
            game=manifest_game,
            relative_path="retroarch/manifest.server",
            reason=Conflict.Reason.TWO_HASHES,
        )
        conflict.versions.add(v1, v2)

        migration_mod.cleanup_retroarch_manifests(django_apps, None)

        self.assertFalse(Game.objects.filter(pk=manifest_game.pk).exists())
        self.assertFalse(
            SaveVersion.objects.filter(relative_path="retroarch/manifest.server").exists()
        )
        self.assertFalse(
            TrackedFile.objects.filter(relative_path="retroarch/manifest.server").exists()
        )
        self.assertEqual(Conflict.objects.count(), 0)
        self.assertTrue(Game.objects.filter(pk=real_game.pk).exists())
        self.assertEqual(SaveVersion.objects.filter(game=real_game).count(), 1)
        self.assertTrue(
            TrackedFile.objects.filter(
                relative_path="retroarch/saves/Snes9x/Super Mario World (USA).srm"
            ).exists()
        )

    def test_retroarch_shader_presets_never_index_or_conflict(self):
        self._write_save(
            "retroarch/config/Snes9x/Snes9x.slangp",
            b'shaders = "1"\n',
            mtime=1700000000,
        )
        self._write_save(
            "retroarch/shaders/presets/Snes9x/Snes9x.slangp",
            b'shaders = "2"\n',
            mtime=1700000060,
        )
        run = scan_saves()
        self.assertEqual(run.files_seen, 0)
        self.assertEqual(Game.objects.count(), 0)
        self.assertEqual(SaveVersion.objects.count(), 0)
        self.assertEqual(Conflict.objects.count(), 0)

    def test_non_save_cleanup_migration_removes_shader_and_config_records_only(self):
        from importlib import import_module

        from django.apps import apps as django_apps

        migration_mod = import_module("saves.migrations.0005_cleanup_retroarch_non_save_files")
        now = timezone.now()

        # Real game save + an unwanted .opt attached to the same game
        real_game = Game.objects.create(
            name="Super Mario World",
            canonical_key="super-mario-world",
            platform="SNES",
            core="Snes9x",
        )
        SaveVersion.objects.create(
            game=real_game,
            relative_path="retroarch/saves/Snes9x/Super Mario World (USA).srm",
            sha256="a" * 64,
            size=2048,
            modified_at=now,
        )
        SaveVersion.objects.create(
            game=real_game,
            relative_path="retroarch/config/Snes9x/Super Mario World (USA).opt",
            sha256="d" * 64,
            size=64,
            modified_at=now,
        )
        TrackedFile.objects.create(
            relative_path="retroarch/saves/Snes9x/Super Mario World (USA).srm",
            size=2048,
            mtime_ns=1,
            last_sha256="a" * 64,
        )
        TrackedFile.objects.create(
            relative_path="retroarch/config/Snes9x/Super Mario World (USA).opt",
            size=64,
            mtime_ns=2,
            last_sha256="d" * 64,
        )

        # False Snes9x.slangp game, versions, tracked file, and conflict
        shader_game = Game.objects.create(
            name="Snes9x.slangp",
            canonical_key="snes9x-slangp",
            platform="RetroArch",
        )
        sv1 = SaveVersion.objects.create(
            game=shader_game,
            relative_path="retroarch/config/Snes9x/Snes9x.slangp",
            sha256="b" * 64,
            size=100,
            modified_at=now,
        )
        sv2 = SaveVersion.objects.create(
            game=shader_game,
            relative_path="retroarch/deleted/config/Snes9x/Snes9x.20261213-112000.slangp",
            origin_path="retroarch/config/Snes9x/Snes9x.slangp",
            sha256="c" * 64,
            size=120,
            modified_at=now,
            is_deleted_copy=True,
        )
        TrackedFile.objects.create(
            relative_path="retroarch/config/Snes9x/Snes9x.slangp",
            size=100,
            mtime_ns=3,
            last_sha256="b" * 64,
        )
        conflict = Conflict.objects.create(
            game=shader_game,
            relative_path="retroarch/config/Snes9x/Snes9x.slangp",
            reason=Conflict.Reason.DELETED_COPY,
        )
        conflict.versions.add(sv1, sv2)

        migration_mod.cleanup_retroarch_non_save_files(django_apps, None)

        self.assertFalse(Game.objects.filter(pk=shader_game.pk).exists())
        self.assertFalse(
            SaveVersion.objects.filter(
                relative_path="retroarch/config/Snes9x/Snes9x.slangp"
            ).exists()
        )
        self.assertFalse(
            SaveVersion.objects.filter(
                relative_path="retroarch/config/Snes9x/Super Mario World (USA).opt"
            ).exists()
        )
        self.assertFalse(
            TrackedFile.objects.filter(
                relative_path="retroarch/config/Snes9x/Snes9x.slangp"
            ).exists()
        )
        self.assertFalse(
            TrackedFile.objects.filter(
                relative_path="retroarch/config/Snes9x/Super Mario World (USA).opt"
            ).exists()
        )
        self.assertEqual(Conflict.objects.count(), 0)

        # Real game and its real save remain untouched
        self.assertTrue(Game.objects.filter(pk=real_game.pk).exists())
        self.assertEqual(SaveVersion.objects.filter(game=real_game).count(), 1)
        self.assertTrue(
            TrackedFile.objects.filter(
                relative_path="retroarch/saves/Snes9x/Super Mario World (USA).srm"
            ).exists()
        )

    def test_retention_prunes_old_states_and_protects_open_conflicts(self):
        state_rel = "retroarch/states/Snes9x/Star Fox (USA).state"
        for i in range(6):
            self._write_save(state_rel, f"STATE-{i}".encode(), mtime=1700000000 + i * 3600)
            scan_saves()

        # Also create an open conflict on an .srm file (older save overwriting newer save)
        srm_rel = "retroarch/saves/Snes9x/Star Fox (USA).srm"
        self._write_save(srm_rel, b"SRM-A", mtime=1700000300)
        scan_saves()
        self._write_save(srm_rel, b"SRM-B", mtime=1700000000)
        scan_saves()
        self.assertEqual(Conflict.objects.filter(resolved_at__isnull=True).count(), 1)

        report = prune_old_versions(keep_saves=1, keep_states=2)
        # 4 oldest state versions pruned; 0 srm versions pruned because both are in open conflict
        self.assertEqual(report.versions_pruned, 4)
        self.assertEqual(
            SaveVersion.objects.filter(relative_path=state_rel, pruned_at__isnull=True).count(),
            2,
        )
        self.assertEqual(
            SaveVersion.objects.filter(relative_path=srm_rel, pruned_at__isnull=True).count(),
            2,
        )

    @patch("saves.services.covers.requests.get")
    def test_cover_fetch_saves_locally(self, mock_get):
        game = Game.objects.create(
            name="Super Mario World",
            canonical_key="super-mario-world",
            platform="SNES",
        )

        class DummyResp:
            def __init__(self, payload=None, content=b""):
                self._payload = payload
                self.content = content

            def raise_for_status(self):
                return None

            def json(self):
                return self._payload

        mock_get.side_effect = [
            DummyResp(payload={"data": [{"id": 12345}]}),
            DummyResp(payload={"data": [{"url": "https://cdn.example/cover.png"}]}),
            DummyResp(content=b"\x89PNG\r\n\x1a\nfake-image"),
        ]

        with override_settings(STEAMGRIDDB_API_KEY="test-key"):
            ok = fetch_cover_for_game(game)

        self.assertTrue(ok)
        game.refresh_from_db()
        self.assertTrue(bool(game.cover))
        self.assertEqual(game.cover_source_id, "12345")


class WebViewsTests(TestCase):
    def setUp(self):
        import tempfile

        self.tmp_root = Path(tempfile.mkdtemp(prefix="memcard-web-saves-"))
        self.tmp_archive = Path(tempfile.mkdtemp(prefix="memcard-web-arch-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp_root, ignore_errors=True))
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp_archive, ignore_errors=True))
        self._override = override_settings(
            SAVES_ROOT=self.tmp_root,
            SNAPSHOT_ARCHIVE_DIR=self.tmp_archive,
            CONFLICT_WINDOW_MINUTES=30,
            ALLOW_RESTORE=True,
        )
        self._override.enable()
        self.addCleanup(self._override.disable)

        User = get_user_model()
        self.user = User.objects.create_user(username="player", password="secret-password")
        self.client = Client()

    def test_auth_required_and_healthz_open(self):
        self.assertEqual(self.client.get(reverse("saves:healthz")).status_code, 200)
        resp = self.client.get(reverse("saves:dashboard"))
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/accounts/login/", resp["Location"])

    def test_steam_rom_manager_preset_is_downloadable_from_connect_hub(self):
        import json

        self.client.force_login(self.user)
        page = self.client.get(reverse("saves:connect_hub"), {"advanced": "1"})
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Steam ROM Manager")
        self.assertContains(page, "Baixar memcard-srm.sh")
        self.assertContains(page, "sem CLI")

        download = self.client.post(
            reverse("saves:connect_download", args=["steam-rom-manager-preset"])
        )
        self.assertEqual(download.status_code, 200)
        self.assertEqual(download["Cache-Control"], "no-store")
        self.assertEqual(download["X-Content-Type-Options"], "nosniff")
        self.assertIn(
            'filename="memcard-steam-rom-manager.json"',
            download["Content-Disposition"],
        )

        configs = json.loads(download.content.decode("utf-8"))
        self.assertEqual(len(configs), 1)
        parser = configs[0]
        self.assertEqual(parser["parserType"], "Glob-regex")
        self.assertEqual(parser["configTitle"], "MemCard — Windows (Proton)")
        self.assertEqual(parser["romDirectory"], "")
        self.assertEqual(parser["compatToolName"], "proton_experimental")
        self.assertEqual(parser["imageProviders"], ["sgdb", "steamCDN"])

        import subprocess
        import tempfile

        script_download = self.client.post(
            reverse("saves:connect_download", args=["steam-rom-manager-script"])
        )
        self.assertEqual(script_download.status_code, 200)
        self.assertIn('filename="memcard-srm.sh"', script_download["Content-Disposition"])
        self.assertNotIn("__MEMCARD_PRESET_JSON__", script_download.content.decode("utf-8"))
        with tempfile.TemporaryDirectory(prefix="memcard-srm-config-") as temp_dir:
            root = Path(temp_dir)
            user_data = root / "userData"
            user_data.mkdir()
            config_path = user_data / "userConfigurations.json"
            existing_other = {"parserId": "other", "configTitle": "Other parser"}
            current_memcard = {
                **parser,
                "parserId": "existing-memcard-id",
                "romDirectory": "/games/previous",
            }
            config_path.write_text(
                json.dumps([existing_other, current_memcard]),
                encoding="utf-8",
            )
            script = root / "memcard-srm.sh"
            script.write_bytes(script_download.content)
            env = os.environ.copy()
            env["HOME"] = str(root / "home")
            run = subprocess.run(
                ["bash", str(script), str(user_data)],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(run.returncode, 0, run.stderr)
            updated = json.loads(config_path.read_text(encoding="utf-8"))
            self.assertEqual(len(updated), 2)
            self.assertEqual(updated[0], existing_other)
            self.assertEqual(updated[1]["parserId"], "existing-memcard-id")
            self.assertEqual(updated[1]["romDirectory"], "/games/previous")
            backups = list(user_data.glob("userConfigurations.json.memcard-backup-*"))
            self.assertEqual(len(backups), 1)

    def test_srm_desktop_script_download_and_shortcut_sync(self):
        import importlib.util
        import struct
        import tempfile

        self.client.force_login(self.user)
        page = self.client.get(reverse("saves:connect_hub"), {"advanced": "1"})
        self.assertContains(page, "Baixar memcard-srm-desktop.py")
        self.assertContains(page, "steam://rungameid/ID")
        self.assertContains(page, "SteamGridDB")

        download = self.client.post(
            reverse("saves:connect_download", args=["steam-rom-manager-desktop"])
        )
        self.assertEqual(download.status_code, 200)
        self.assertIn(
            'filename="memcard-srm-desktop.py"',
            download["Content-Disposition"],
        )
        source = download.content.decode("utf-8")
        self.assertIn("steam://rungameid/", source)
        compile(source, "memcard-srm-desktop.py", "exec")

        script_path = Path(__file__).parent / "client_scripts" / "memcard_srm_desktop.py"
        spec = importlib.util.spec_from_file_location("memcard_srm_desktop_test", script_path)
        self.assertIsNotNone(spec)
        self.assertIsNotNone(spec.loader)
        script = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(script)

        with tempfile.TemporaryDirectory(prefix="memcard-srm-desktop-") as temp_dir:
            root = Path(temp_dir)
            steam = root / "steam"
            config = steam / "userdata" / "123" / "config"
            grid = config / "grid"
            grid.mkdir(parents=True)
            app_id = 0x80000001
            signed_app_id = app_id - 0x100000000
            (grid / f"{app_id}_icon.png").write_bytes(b"\x89PNG\r\n\x1a\nmemcard-icon")

            def binary_shortcuts(game_name: str) -> bytes:
                item = (
                    b"\x00"
                    + b"0\0"
                    + b"\x01appname\0"
                    + game_name.encode("utf-8")
                    + b"\0"
                    + b"\x02appid\0"
                    + struct.pack("<i", signed_app_id)
                    + b"\x01icon\0\0"
                    + b"\x08"
                )
                return b"\x00shortcuts\0" + item + b"\x08"

            shortcuts_file = config / "shortcuts.vdf"
            shortcuts_file.write_bytes(binary_shortcuts("Hollow Knight Silksong"))
            applications = root / "xdg-data" / "applications"
            desktop = root / "Desktop"

            with (
                patch.dict(os.environ, {"XDG_DATA_HOME": str(root / "xdg-data")}),
                patch.object(script, "desktop_dir", return_value=desktop),
                patch.object(script.shutil, "which", return_value=None),
            ):
                self.assertEqual(script.sync_shortcuts([steam]), 0)
                launcher = applications / f"memcard-srm-{app_id}.desktop"
                desktop_launcher = desktop / launcher.name
                contents = launcher.read_text(encoding="utf-8")
                self.assertIn("Name=Hollow Knight Silksong", contents)
                launch_id = (app_id << 32) | 0x02000000
                self.assertIn(f"Exec=xdg-open steam://rungameid/{launch_id}", contents)
                expected_icon = (
                    root / "xdg-data" / "icons" / "memcard-srm" / f"memcard-srm-icon-{app_id}.png"
                )
                self.assertIn(
                    f"Icon={expected_icon}",
                    contents,
                )
                self.assertTrue(desktop_launcher.is_file())
                (grid / f"{app_id}_icon.png").unlink()
                library_cache = steam / "appcache" / "librarycache"
                library_cache.mkdir(parents=True)
                signed_icon = library_cache / f"{signed_app_id}_icon.jpg"
                signed_icon.write_bytes(b"\xff\xd8\xffmemcard-jpeg-icon")
                self.assertEqual(script.sync_shortcuts([steam]), 0)
                cached_launcher = launcher.read_text(encoding="utf-8")
                expected_cached_icon = (
                    root / "xdg-data" / "icons" / "memcard-srm" / f"memcard-srm-icon-{app_id}.jpg"
                )
                self.assertIn(f"Icon={expected_cached_icon}", cached_launcher)
                self.assertEqual(expected_cached_icon.read_bytes(), signed_icon.read_bytes())
                self.assertEqual(script.sync_shortcuts([steam]), 0)
                self.assertEqual(launcher.read_text(encoding="utf-8"), cached_launcher)

                launcher.write_text("Personal launcher\n", encoding="utf-8")
                shortcuts_file.write_bytes(binary_shortcuts("Silksong Updated"))
                self.assertEqual(script.sync_shortcuts([steam]), 0)
                self.assertEqual(
                    launcher.read_text(encoding="utf-8"),
                    "Personal launcher\n",
                )
                self.assertIn(
                    "Name=Silksong Updated",
                    desktop_launcher.read_text(encoding="utf-8"),
                )

            self.assertEqual(
                script.parse_shortcuts(shortcuts_file)[0]["app_id"],
                str(app_id),
            )

    def test_srm_desktop_service_install_and_uninstall(self):
        import importlib.util
        import tempfile

        script_path = Path(__file__).parent / "client_scripts" / "memcard_srm_desktop.py"
        spec = importlib.util.spec_from_file_location(
            "memcard_srm_desktop_service_test", script_path
        )
        self.assertIsNotNone(spec)
        self.assertIsNotNone(spec.loader)
        script = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(script)

        with tempfile.TemporaryDirectory(prefix="memcard-srm-service-") as temp_dir:
            root = Path(temp_dir)
            desktop = root / "Desktop"
            desktop.mkdir()
            existing_launcher = desktop / "memcard-srm-123.desktop"
            existing_launcher.write_text("Keep this launcher\n", encoding="utf-8")
            service_dir = root / ".config" / "systemd" / "user"

            with (
                patch.object(script.Path, "home", return_value=root),
                patch.object(script, "steam_roots", return_value=[]),
                patch.object(script, "sync_shortcuts", return_value=0),
                patch.object(script.subprocess, "run") as run_systemctl,
            ):
                self.assertEqual(script.install_service(), 0)
                service = service_dir / "memcard-srm-desktop-sync.service"
                timer = service_dir / "memcard-srm-desktop-sync.timer"
                installed_script = root / ".local" / "bin" / "memcard-srm-desktop.py"
                self.assertIn("%h/.local/bin/memcard-srm-desktop.py", service.read_text())
                self.assertIn("OnUnitActiveSec=60s", timer.read_text())
                self.assertIn(
                    b"MemCard SRM Desktop shortcut sync",
                    installed_script.read_bytes()[:256],
                )
                self.assertEqual(run_systemctl.call_count, 2)

                self.assertEqual(script.uninstall_service(), 0)
                self.assertFalse(service.exists())
                self.assertFalse(timer.exists())
                self.assertFalse(installed_script.exists())
                self.assertTrue(existing_launcher.exists())
                self.assertEqual(run_systemctl.call_count, 4)

    def test_srm_desktop_sync_is_one_shot_by_default(self):
        import importlib.util
        import tempfile

        script_path = Path(__file__).parent / "client_scripts" / "memcard_srm_desktop.py"
        spec = importlib.util.spec_from_file_location(
            "memcard_srm_desktop_default_test", script_path
        )
        self.assertIsNotNone(spec)
        self.assertIsNotNone(spec.loader)
        script = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(script)

        with tempfile.TemporaryDirectory(prefix="memcard-srm-default-") as temp_dir:
            steam_dir = Path(temp_dir)
            with (
                patch.object(script, "steam_roots", return_value=[]),
                patch.object(script.subprocess, "run") as run_systemctl,
            ):
                self.assertEqual(
                    script.main(["--steam-dir", str(steam_dir)]),
                    0,
                )
            run_systemctl.assert_not_called()

        self.assertFalse(script.parse_args([]).install_service)

    def test_srm_desktop_downloads_and_caches_missing_sgdb_icons(self):
        import importlib.util
        import struct
        import tempfile

        script_path = Path(__file__).parent / "client_scripts" / "memcard_srm_desktop.py"
        spec = importlib.util.spec_from_file_location("memcard_srm_desktop_sgdb_test", script_path)
        self.assertIsNotNone(spec)
        self.assertIsNotNone(spec.loader)
        script = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(script)

        class FakeResponse:
            def __init__(self, url, content):
                self.url = url
                self.content = content
                self.headers = {}

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return None

            def geturl(self):
                return self.url

            def read(self, _limit):
                return self.content

        game_search_url = f"{script.SGDB_API_BASE}/search/autocomplete/Test%20Game"
        icons_url = f"{script.SGDB_API_BASE}/icons/game/123"
        image_url = "https://cdn2.steamgriddb.com/icon/test.ico"
        ico_icon = b"\x00\x00\x01\x00\x01\x00icon-data"
        responses = [
            FakeResponse(game_search_url, b'{"data":[{"id":123,"name":"Test Game"}]}'),
            FakeResponse(icons_url, b'{"data":[{"url":"' + image_url.encode() + b'"}]}'),
            FakeResponse(image_url, ico_icon),
        ]
        with patch.object(script, "urlopen", side_effect=responses) as request:
            self.assertEqual(script.download_sgdb_icon("Test Game"), ico_icon)
        self.assertTrue(script.is_image_bytes(ico_icon))
        self.assertFalse(script.is_image_bytes(b"\x00\x00\x01\x00\x00\x00bad-ico"))
        self.assertTrue(script.is_image_bytes(b"RIFF\x10\x00\x00\x00WEBPsteamgriddb-icon"))
        self.assertEqual(request.call_count, 3)
        self.assertEqual(
            request.call_args_list[0].args[0].get_header("Authorization"),
            f"Bearer {script.SGDB_API_KEY}",
        )
        self.assertIsNone(request.call_args_list[2].args[0].get_header("Authorization"))

        with tempfile.TemporaryDirectory(prefix="memcard-srm-sgdb-") as temp_dir:
            root = Path(temp_dir)
            steam = root / "steam"
            config = steam / "userdata" / "123" / "config"
            config.mkdir(parents=True)
            grid = config / "grid"
            grid.mkdir()
            signed_app_id = -2147483647
            unsigned_app_id = str(signed_app_id & 0xFFFFFFFF)
            (grid / f"{unsigned_app_id}.png").write_bytes(
                b"\x89PNG\r\n\x1a\nnot-a-desktop-icon-cover"
            )
            item = (
                b"\x00"
                + b"0\0"
                + b"\x01appname\0Test Game\0"
                + b"\x02appid\0"
                + struct.pack("<i", signed_app_id)
                + b"\x01icon\0\0"
                + b"\x08"
            )
            (config / "shortcuts.vdf").write_bytes(b"\x00shortcuts\0" + item + b"\x08")
            desktop = root / "Desktop"
            icon_bytes = ico_icon
            xdg_data = root / "xdg-data"
            legacy_icon = xdg_data / "icons" / "memcard-srm" / f"memcard-srm-{unsigned_app_id}.png"
            legacy_icon.parent.mkdir(parents=True)
            legacy_icon.write_bytes(b"\x89PNG\r\n\x1a\nlegacy-cover")
            old_launcher = xdg_data / "applications" / f"memcard-srm-{unsigned_app_id}.desktop"
            old_launcher.parent.mkdir(parents=True)
            old_launcher.write_text(
                f"[Desktop Entry]\nIcon={legacy_icon}\n{script.MANAGED_MARKER}\n",
                encoding="utf-8",
            )

            with (
                patch.dict(os.environ, {"XDG_DATA_HOME": str(xdg_data)}),
                patch.object(script, "desktop_dir", return_value=desktop),
                patch.object(script.shutil, "which", return_value=None),
                patch.object(script, "download_sgdb_icon", return_value=icon_bytes) as fetch,
            ):
                self.assertEqual(script.sync_shortcuts([steam]), 0)
                app_id = str(signed_app_id & 0xFFFFFFFF)
                launcher = root / "xdg-data" / "applications" / f"memcard-srm-{app_id}.desktop"
                cached_icon = (
                    root / "xdg-data" / "icons" / "memcard-srm" / f"memcard-srm-icon-{app_id}.ico"
                )
                self.assertEqual(cached_icon.read_bytes(), icon_bytes)
                self.assertIn(f"Icon={cached_icon}", launcher.read_text())
                self.assertEqual(fetch.call_count, 1)
                self.assertNotIn(str(legacy_icon), launcher.read_text())
                self.assertTrue(script.is_image(cached_icon))
                self.assertIsNone(
                    script.find_icon(
                        script.parse_shortcuts(config / "shortcuts.vdf")[0] | {"icon_dirs": [grid]}
                    )
                )

                self.assertEqual(script.sync_shortcuts([steam]), 0)
                self.assertEqual(fetch.call_count, 1)

    def test_dashboard_download_and_conflict_restore_flow(self):
        rel = "retroarch/saves/Snes9x/Donkey Kong Country 2 (USA).srm"
        target = self.tmp_root / rel
        target.parent.mkdir(parents=True, exist_ok=True)

        target.write_bytes(b"PROGRESS-FROM-PC")
        os.utime(target, (1700000120, 1700000120))
        scan_saves()

        # Handheld overwrites with an older diverging save -> opens conflict
        target.write_bytes(b"PROGRESS-FROM-HANDHELD")
        os.utime(target, (1700000000, 1700000000))
        scan_saves()

        self.client.force_login(self.user)

        # Dashboard lists the game and shows open conflict
        dash = self.client.get(reverse("saves:dashboard"))
        self.assertEqual(dash.status_code, 200)
        self.assertContains(dash, "Donkey Kong Country 2")

        game = Game.objects.get()
        detail = self.client.get(reverse("saves:game_detail", args=[game.pk]))
        self.assertEqual(detail.status_code, 200)

        v_pc = SaveVersion.objects.order_by("-modified_at").first()
        dl = self.client.get(reverse("saves:version_download", args=[v_pc.pk]))
        self.assertEqual(dl.status_code, 200)
        self.assertEqual(b"".join(dl.streaming_content), b"PROGRESS-FROM-PC")

        # Resolve conflict by choosing PC version with restore action
        conflict = Conflict.objects.get()
        res = self.client.post(
            reverse("saves:conflict_resolve", args=[conflict.pk]),
            {
                "chosen_version_id": v_pc.pk,
                "action": "restore",
                "confirm_text": "CONFIRMAR",
            },
        )
        self.assertEqual(res.status_code, 302)

        conflict.refresh_from_db()
        self.assertFalse(conflict.is_open)
        self.assertEqual(conflict.chosen_id, v_pc.pk)
        self.assertEqual(Conflict.objects.filter(resolved_at__isnull=True).count(), 0)
        # Active file restored to PC bytes, while both historical versions remain intact
        self.assertEqual(target.read_bytes(), b"PROGRESS-FROM-PC")
        self.assertGreaterEqual(SaveVersion.objects.filter(game=game).count(), 2)

    def test_connect_hub_requires_auth_and_hides_password_on_get(self):
        url = reverse("saves:connect_hub")
        anon = self.client.get(url)
        self.assertEqual(anon.status_code, 302)

        (self.tmp_root / "retroarch").mkdir(parents=True, exist_ok=True)
        (self.tmp_root / "jksv").mkdir(parents=True, exist_ok=True)

        self.client.force_login(self.user)
        with override_settings(
            WEBDAV_BIND_IP="192.168.0.50",
            WEBDAV_PORT="8085",
            WEBDAV_USER="memcard-user",
            WEBDAV_PASS="super-secret-webdav-pass",
            WEBDAV_TAILSCALE_IP="100.64.0.10",
            WEBDAV_PUBLIC_URL="https://dav.example.com/",
        ):
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200)
            self.assertContains(resp, "Conectar um dispositivo")
            for tab in ("pc", "mobile", "webdav"):
                self.assertContains(resp, f'data-connect-tab="{tab}"')
            self.assertContains(resp, "?advanced=1#switch-pc")
            self.assertNotContains(resp, "super-secret-webdav-pass")
            resp = self.client.get(url, {"advanced": "1"})
            self.assertContains(resp, "http://192.168.0.50:8085/retroarch/")
            self.assertContains(resp, "http://100.64.0.10:8085")
            self.assertContains(resp, "https://dav.example.com")
            self.assertContains(resp, "sdmc:/config/JKSV/webdav.json")
            self.assertContains(resp, "SUA_SENHA_WEBDAV")
            # Raw WebDAV password must NOT be embedded in GET HTML
            self.assertNotContains(resp, "super-secret-webdav-pass")

    def test_connect_pc_uses_request_host_when_webdav_binds_all_interfaces(self):
        self.client.force_login(self.user)
        with override_settings(
            WEBDAV_BIND_IP="0.0.0.0",
            WEBDAV_PORT="8083",
            WEBDAV_USER="memcard",
            WEBDAV_PASS="test-password",
            WEBDAV_PUBLIC_URL="",
        ):
            page = self.client.get(
                reverse("saves:connect_hub"), {"advanced": "1"},
                HTTP_HOST="127.0.0.1:8003",
            )
            self.assertEqual(page.status_code, 200)
            self.assertContains(page, 'id="url-pc">http://127.0.0.1:8083/pc/')
            self.assertContains(
                page,
                'name="origin" value="http://127.0.0.1:8083"',
            )

            download = self.client.post(
                reverse("saves:connect_download", args=["pc-sync-all-in-one"]),
                {
                    "username": "memcard",
                    "use_env_password": "1",
                },
                HTTP_HOST="127.0.0.1:8003",
            )
            self.assertEqual(download.status_code, 200)
            script = download.content.decode("utf-8")
            self.assertIn(
                "url='http://127.0.0.1:8083/pc/'",
                script,
            )
            self.assertIn(
                "'http://127.0.0.1:8003/connect/agent/pc-save-sync.py'",
                script,
            )
            self.assertIn("config['agent_url'] = sys.argv[2]", script)
            self.assertNotIn("192.168.0.10", script)

    def test_connect_reveal_password_and_config_downloads(self):
        import json

        self.client.force_login(self.user)
        with override_settings(
            WEBDAV_BIND_IP="192.168.0.50",
            WEBDAV_PORT="8080",
            WEBDAV_USER="memcard",
            WEBDAV_PASS="env-secret-123",
        ):
            # Reveal password via POST returns JSON with Cache-Control: no-store
            reveal = self.client.post(reverse("saves:connect_reveal_password"))
            self.assertEqual(reveal.status_code, 200)
            self.assertEqual(reveal["Cache-Control"], "no-store")
            self.assertEqual(
                reveal.json(),
                {"configured": True, "password": "env-secret-123"},
            )

            # Download JKSV webdav.json using env password and trailing-slash normalization
            dl_jksv = self.client.post(
                reverse("saves:connect_download", args=["jksv"]),
                {
                    "origin": "http://192.168.0.50:8080/",
                    "username": "memcard",
                    "use_env_password": "1",
                },
            )
            self.assertEqual(dl_jksv.status_code, 200)
            self.assertEqual(dl_jksv["Cache-Control"], "no-store")
            self.assertIn('filename="webdav.json"', dl_jksv["Content-Disposition"])
            payload = json.loads(dl_jksv.content.decode("utf-8"))
            self.assertEqual(
                payload,
                {
                    "origin": "http://192.168.0.50:8080",
                    "basepath": "jksv",
                    "username": "memcard",
                    "password": "env-secret-123",
                },
            )

            # Download RetroArch snippet with custom password
            dl_ra = self.client.post(
                reverse("saves:connect_download", args=["retroarch"]),
                {
                    "origin": "https://dav.example.com/",
                    "username": "player1",
                    "password": "custom-pass",
                },
            )
            self.assertEqual(dl_ra.status_code, 200)
            self.assertIn('filename="retroarch.cfg.snippet"', dl_ra["Content-Disposition"])
            body = dl_ra.content.decode("utf-8")
            self.assertIn('webdav_url = "https://dav.example.com/retroarch/"', body)
            self.assertIn('webdav_username = "player1"', body)
            self.assertIn('webdav_password = "custom-pass"', body)
            self.assertIn('cloud_sync_destructive = "false"', body)
            self.assertIn('cloud_sync_sync_mode = "0"', body)

            # Download systemd service/timer and reject unknown artifacts
            dl_svc = self.client.post(reverse("saves:connect_download", args=["ludusavi-service"]))
            self.assertEqual(dl_svc.status_code, 200)
            svc_body = dl_svc.content.decode("utf-8")
            self.assertIn("ludusavi backup --force", svc_body)
            self.assertIn("rclone copy %h/ludusavi-backup memcard-pc:", svc_body)
            self.assertIn("flatpak run com.github.mtkennerly.ludusavi", svc_body)

            dl_tmr = self.client.post(reverse("saves:connect_download", args=["ludusavi-timer"]))
            self.assertEqual(dl_tmr.status_code, 200)
            self.assertIn("OnCalendar=hourly", dl_tmr.content.decode("utf-8"))

            bad = self.client.post(reverse("saves:connect_download", args=["invalid-provider"]))
            self.assertEqual(bad.status_code, 404)

    def test_connect_download_accepts_edited_custom_content_and_enforces_limit(self):
        self.client.force_login(self.user)

        # Page renders editable textareas for provider files
        page = self.client.get(reverse("saves:connect_hub"), {"advanced": "1"})
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'id="code-jksv"')
        self.assertContains(page, 'id="code-retroarch"')
        self.assertContains(page, 'name="custom_content"')

        # Custom edited webdav.json with CRLF is normalized to LF and downloaded verbatim
        edited_json = '{\r\n  "origin": "http://10.0.0.5:8080",\r\n  "basepath": "jksv-custom"\r\n}'
        dl = self.client.post(
            reverse("saves:connect_download", args=["jksv"]),
            {"custom_content": edited_json},
        )
        self.assertEqual(dl.status_code, 200)
        self.assertEqual(dl["Cache-Control"], "no-store")
        self.assertEqual(dl["X-Content-Type-Options"], "nosniff")
        self.assertIn('filename="webdav.json"', dl["Content-Disposition"])
        self.assertEqual(
            dl.content.decode("utf-8"),
            '{\n  "origin": "http://10.0.0.5:8080",\n  "basepath": "jksv-custom"\n}\n',
        )

        # New shell script downloads work both generated and edited
        dl_sh = self.client.post(
            reverse("saves:connect_download", args=["standalone-rclone"]),
            {"origin": "http://10.0.0.5:8080", "emulator": "DraStic"},
        )
        self.assertEqual(dl_sh.status_code, 200)
        self.assertIn('filename="standalone-rclone.sh"', dl_sh["Content-Disposition"])
        self.assertIn("memcard-standalone:DraStic", dl_sh.content.decode("utf-8"))

        dl_lud = self.client.post(
            reverse("saves:connect_download", args=["ludusavi-rclone"]),
            {"custom_content": "#!/bin/sh\necho ok"},
        )
        self.assertEqual(dl_lud.status_code, 200)
        self.assertIn('filename="ludusavi-rclone.sh"', dl_lud["Content-Disposition"])
        self.assertEqual(dl_lud.content.decode("utf-8"), "#!/bin/sh\necho ok\n")

        # Oversized custom_content is rejected
        too_big = self.client.post(
            reverse("saves:connect_download", args=["retroarch"]),
            {"custom_content": "a" * 70000},
        )
        self.assertEqual(too_big.status_code, 400)

    def test_ludusavi_one_command_systemd_installer(self):
        from saves.services.providers import render_ludusavi_systemd_install_cmd

        self.client.force_login(self.user)
        page = self.client.get(reverse("saves:connect_hub"), {"advanced": "1"})
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'id="code-ludusavi-install"')
        self.assertContains(page, "mkdir -p ~/.config/systemd/user")
        self.assertContains(page, "ludusavi-sync.service")
        self.assertContains(page, "ludusavi-sync.timer")
        self.assertContains(page, "systemctl --user enable --now ludusavi-sync.timer")

        dl_install = self.client.post(reverse("saves:connect_download", args=["ludusavi-install"]))
        self.assertEqual(dl_install.status_code, 200)
        self.assertIn(
            'filename="install-ludusavi-timer.sh"',
            dl_install["Content-Disposition"],
        )
        script = dl_install.content.decode("utf-8")
        self.assertIn("cat <<'EOF' > ~/.config/systemd/user/ludusavi-sync.service", script)
        self.assertIn("cat <<'EOF' > ~/.config/systemd/user/ludusavi-sync.timer", script)

        # Heredoc delimiter avoids collision if custom content contains "EOF"
        safe_cmd = render_ludusavi_systemd_install_cmd(
            service_content="[Service]\n# EOF\nEOF\n",
            timer_content="[Timer]\nOnCalendar=daily\n",
        )
        self.assertIn("cat <<'EOF_1' > ~/.config/systemd/user/ludusavi-sync.service", safe_cmd)
        self.assertIn("cat <<'EOF' > ~/.config/systemd/user/ludusavi-sync.timer", safe_cmd)

    def test_switch_pc_sync_connect_snippets_and_downloads(self):
        import json

        self.client.force_login(self.user)
        page = self.client.get(reverse("saves:connect_hub"), {"advanced": "1"})
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'id="code-jksv-pc-rclone"')
        self.assertContains(page, 'id="code-switch-sync-json"')
        self.assertContains(page, 'id="code-switch-sync-install"')
        self.assertContains(page, "rclone bisync")

        dl_cfg = self.client.post(reverse("saves:connect_download", args=["switch-sync-config"]))
        self.assertEqual(dl_cfg.status_code, 200)
        self.assertIn('filename="switch-sync.json"', dl_cfg["Content-Disposition"])
        cfg = json.loads(dl_cfg.content.decode("utf-8"))
        self.assertEqual(cfg["remote"], "memcard-jksv:")
        self.assertFalse(cfg["auto_discover_recomps"])
        self.assertEqual(cfg["games"], [])

        dl_rclone = self.client.post(
            reverse("saves:connect_download", args=["jksv-pc-rclone"]),
            {"origin": "http://10.0.0.5:8080", "username": "memcard"},
        )
        self.assertEqual(dl_rclone.status_code, 200)
        self.assertIn("memcard-jksv webdav", dl_rclone.content.decode("utf-8"))

        dl_inst = self.client.post(reverse("saves:connect_download", args=["switch-sync-install"]))
        self.assertEqual(dl_inst.status_code, 200)
        self.assertIn(
            "systemctl --user disable --now switch-sync.timer",
            dl_inst.content.decode("utf-8"),
        )

        # Auto-discover multiple JKSV folders and profiles in datalist/chips + save + all-in-one installer
        (self.tmp_root / "jksv" / "Super Mario Odyssey").mkdir(parents=True, exist_ok=True)
        (self.tmp_root / "jksv" / "Metroid Dread").mkdir(parents=True, exist_ok=True)
        (self.tmp_root / "jksv" / "Super Mario Odyssey" / "Daniel - 2026-12-13.zip").write_bytes(
            b"zip"
        )
        (
            self.tmp_root / "jksv" / "Super Mario Odyssey" / "MarioWonde - 2026-12-13.zip"
        ).write_bytes(b"zip")
        (self.tmp_root / "jksv" / "Super Mario Odyssey" / "PC - 2026-12-13.zip").write_bytes(b"zip")
        (
            self.tmp_root
            / "jksv"
            / "Super Mario Odyssey"
            / "AUTO - Odyssey - 2026-12-13_19-27-12.zip"
        ).write_bytes(b"zip")
        page2 = self.client.get(reverse("saves:connect_hub"), {"advanced": "1"})
        self.assertContains(page2, "Metroid Dread")
        self.assertContains(page2, "Perfis encontrados")
        self.assertContains(page2, 'data-profile="Daniel"')
        self.assertContains(page2, 'data-profile="MarioWonde"')
        self.assertNotContains(page2, 'data-profile="PC"')
        self.assertNotContains(page2, 'data-profile="AUTO"')
        self.assertContains(page2, "Pastas de jogos")
        self.assertContains(page2, reverse("saves:connect_download", args=["switch-sync-all-in-one"]))
        self.assertContains(page2, reverse("saves:connect_download", args=["switch-sync-config"]))

        custom_cfg = json.dumps(
            {
                "remote": "memcard-jksv:",
                "emulator_save_roots": [
                    {
                        "name": "Eden",
                        "root_dir": "~/.local/share/eden/nand/user/save/0000000000000000",
                        "process_names": ["eden"],
                        "enabled": True,
                    }
                ],
                "games": [
                    {
                        "name": "Super Mario Odyssey",
                        "jksv_folder": "Super Mario Odyssey",
                        "local_dir": "~/Games/SuperOdysseyRecomp/save",
                        "required_files": ["Common.bin"],
                    },
                    {
                        "name": "Metroid Dread",
                        "jksv_folder": "Metroid Dread",
                        "local_dir": "~/Games/MetroidDreadRecomp/save",
                    },
                ],
            }
        )
        save_resp = self.client.post(
            reverse("saves:connect_save_switch_sync"),
            {"config_json": custom_cfg},
        )
        self.assertEqual(save_resp.status_code, 200)
        self.assertTrue(save_resp.json()["ok"])
        self.assertTrue(save_resp.json()["published"])
        published_cfg = self.tmp_root / "jksv" / ".memcard-switch-sync.json"
        self.assertTrue(published_cfg.is_file())
        self.assertIn("MetroidDreadRecomp", published_cfg.read_text(encoding="utf-8"))
        from saves.services.parser import is_ignored_file

        self.assertTrue(is_ignored_file("jksv/.memcard-switch-sync.json"))

        # Reloading connect_hub preserves the saved multi-game list and shows auto-discovery controls
        page3 = self.client.get(reverse("saves:connect_hub"), {"advanced": "1"})
        self.assertContains(page3, "MetroidDreadRecomp")
        self.assertContains(page3, 'id="code-switch-sync-json"')
        saved = json.loads(page3.context["snippets"]["switch_sync_json"])
        self.assertEqual(len(saved["games"]), 2)
        for key in ("auto_discover_recomps", "remote_config_sync", "auto_wrap_desktop", "initial_conflict_policy"):
            self.assertIn(key, saved)
        dl_all = self.client.post(
            reverse("saves:connect_download", args=["switch-sync-all-in-one"]),
            {
                "origin": "http://10.0.0.5:8080",
                "username": "memcard",
                "password": "secret",
                "config_json": custom_cfg,
            },
        )
        self.assertEqual(dl_all.status_code, 200)
        self.assertIn('filename="instalar-switch-sync.sh"', dl_all["Content-Disposition"])
        installer_body = dl_all.content.decode("utf-8")
        self.assertIn("extract_title_id_from_nx_meta", installer_body)
        self.assertIn("discover_recomp_games", installer_body)
        self.assertIn("SUA_SENHA_WEBDAV", installer_body)
        self.assertIn("switch-sync-watch.service", installer_body)
        self.assertIn("rclone config create memcard-jksv webdav", installer_body)
        self.assertIn("~/.local/share/eden/nand/user/save/0000000000000000", installer_body)
        self.assertIn("systemctl --user disable --now switch-sync.timer", installer_body)
        self.assertNotIn("enable --now switch-sync.timer", installer_body)
        self.assertIn("systemctl --user enable --now switch-sync-watch.service", installer_body)

        # Android (Termux) installer download + parser device_hint="android"
        self.assertContains(page3, reverse("saves:connect_download", args=["switch-sync-android"]))
        self.assertContains(page3, 'name="android_emu_name"')
        self.assertContains(page3, 'name="android_emu_dir"')
        self.assertContains(page3, "/connect/agent/switch-pc-sync.py")
        # Agent download endpoint works cleanly with curl (no session cookie needed)
        self.client.logout()
        agent_resp = self.client.get(reverse("saves:connect_switch_sync_agent"))
        self.assertEqual(agent_resp.status_code, 200)
        self.assertIn("def sync_game(", agent_resp.content.decode("utf-8"))
        self.client.force_login(self.user)
        self.assertIn("rclone lsd memcard-jksv:", installer_body)
        self.assertIn("systemctl --user restart switch-sync-watch.service", installer_body)
        self.assertIn("~/.local/bin/memcard-switch-sync || true", installer_body)
        dl_android = self.client.post(
            reverse("saves:connect_download", args=["switch-sync-android"]),
            {
                "origin": "http://10.0.0.5:8080",
                "username": "memcard",
                "password": "secret",
                "android_emu_name": "Sudachi Android",
                "android_emu_dir": "/storage/emulated/0/Sudachi/nand/user/save/0000000000000000",
                "android_create_missing": "1",
            },
        )
        self.assertEqual(dl_android.status_code, 200)
        self.assertIn(
            'filename="instalar-switch-sync-android.sh"', dl_android["Content-Disposition"]
        )
        and_body = dl_android.content.decode("utf-8")
        self.assertIn('"pc_prefix": "Android - "', and_body)
        self.assertIn('"preserve_local_paths": true', and_body)
        self.assertIn("/storage/emulated/0/Sudachi/nand/user/save/0000000000000000", and_body)
        self.assertIn("Sync Switch (MemCard).sh", and_body)
        self.assertIn("Monitor Switch Live (MemCard).sh", and_body)
        self.assertIn("rclone lsd memcard-jksv:", and_body)
        self.assertIn("~/.local/bin/memcard-switch-sync || true", and_body)

        from saves.services.parser import parse_save_path
        from saves.services.providers import extract_jksv_profile_from_relpath

        parsed_and = parse_save_path("jksv/Super Mario Bros. Wonder/Android - Daniel.zip")
        self.assertIsNotNone(parsed_and)
        self.assertEqual(parsed_and.device_hint, "android")
        self.assertEqual(
            extract_jksv_profile_from_relpath("jksv/Super Mario Bros. Wonder/Android - Daniel.zip"),
            "Daniel",
        )

    def test_catalog_and_game_detail_per_game_jksv_profile_selector(self):
        import json

        self.client.force_login(self.user)

        # Create 2 JKSV games with different profile sets + 1 non-JKSV game
        wonder_dir = self.tmp_root / "jksv" / "Super Mario Bros. Wonder"
        odyssey_dir = self.tmp_root / "jksv" / "SUPER MARIO ODYSSEY"
        wonder_dir.mkdir(parents=True, exist_ok=True)
        odyssey_dir.mkdir(parents=True, exist_ok=True)
        (wonder_dir / "Daniel - 2026-12-13.zip").write_bytes(b"zip-w1")
        (wonder_dir / "MarioWonde - 2026-12-13.zip").write_bytes(b"zip-w2")
        (odyssey_dir / "Odyssey - 2026-12-13.zip").write_bytes(b"zip-o1")
        (odyssey_dir / "Visitante - 2026-12-13.zip").write_bytes(b"zip-o2")

        wonder = Game.objects.create(
            name="Super Mario Bros. Wonder",
            canonical_key="super mario bros wonder",
            platform="Nintendo Switch",
            core="JKSV",
        )
        odyssey = Game.objects.create(
            name="Super Mario Odyssey",
            canonical_key="super mario odyssey",
            platform="Nintendo Switch",
            core="JKSV",
        )
        gba = Game.objects.create(
            name="Pokemon Emerald",
            canonical_key="pokemon emerald",
            platform="GBA",
            core="mGBA",
        )
        SaveVersion.objects.create(
            game=wonder,
            relative_path="jksv/Super Mario Bros. Wonder/Daniel - 2026-12-13.zip",
            kind=SaveVersion.Kind.JKSV,
            size=6,
            modified_at=timezone.now(),
            sha256="a" * 64,
        )
        SaveVersion.objects.create(
            game=odyssey,
            relative_path="jksv/SUPER MARIO ODYSSEY/Odyssey - 2026-12-13.zip",
            kind=SaveVersion.Kind.JKSV,
            size=6,
            modified_at=timezone.now(),
            sha256="b" * 64,
        )

        # Dashboard must NOT render JKSV profile switcher (moved to MemCard Desktop)
        dash = self.client.get(reverse("saves:dashboard"))
        self.assertEqual(dash.status_code, 200)
        self.assertNotContains(dash, f'id="card-prof-{wonder.pk}"')
        self.assertNotContains(dash, f'id="card-prof-{odyssey.pk}"')
        self.assertNotContains(dash, "js-card-jksv-confirm")
        self.assertNotContains(dash, "game-card-profile-popover")
        self.assertNotContains(dash, f'id="card-prof-{gba.pk}"')

        # Profile switch endpoints were removed from the web panel
        r1 = self.client.post(
            f"/games/{wonder.pk}/jksv-profile/",
            {"profile": "Daniel"},
            HTTP_ACCEPT="application/json",
        )
        self.assertEqual(r1.status_code, 404)
        r_status = self.client.get(f"/games/{wonder.pk}/jksv-profile/status/")
        self.assertEqual(r_status.status_code, 404)

        # Game detail does NOT display the profile switcher box, but keeps read-only ?profile= filter
        SaveVersion.objects.create(
            game=wonder,
            relative_path="jksv/Super Mario Bros. Wonder/MarioWonde - 2026-12-13.zip",
            kind=SaveVersion.Kind.JKSV,
            size=6,
            modified_at=timezone.now(),
            sha256="c" * 64,
        )
        SaveVersion.objects.create(
            game=wonder,
            relative_path="jksv/Super Mario Bros. Wonder/PC - Daniel.zip",
            kind=SaveVersion.Kind.JKSV,
            size=6,
            modified_at=timezone.now(),
            sha256="d" * 64,
        )
        detail = self.client.get(reverse("saves:game_detail", args=[wonder.pk]))
        self.assertEqual(detail.status_code, 200)
        self.assertNotContains(detail, 'id="game-jksv-profile-box"')
        self.assertNotContains(detail, "js-detail-jksv-form")
        self.assertContains(detail, "Daniel")
        self.assertContains(detail, "MarioWonde")

        detail_daniel = self.client.get(
            reverse("saves:game_detail", args=[wonder.pk]) + "?profile=Daniel"
        )
        self.assertEqual(detail_daniel.status_code, 200)
        filtered_names = [v.filename for v in detail_daniel.context["versions"]]
        self.assertEqual(
            set(filtered_names),
            {"PC - Daniel.zip", "Daniel - 2026-12-13.zip"},
        )

        # Verify switch-pc-sync SyncConfig still resolves per-game profiles independently
        import importlib.util
        import sys

        cfg_file = self.tmp_root / "jksv" / ".memcard-switch-sync.json"
        cfg_file.write_text(
            json.dumps(
                {
                    "game_profiles": {
                        "Super Mario Bros. Wonder": "Daniel",
                        "SUPER MARIO ODYSSEY": "Odyssey",
                    }
                }
            ),
            encoding="utf-8",
        )
        repo_root = Path(__file__).resolve().parents[2]
        spec = importlib.util.spec_from_file_location(
            "switch_pc_sync_cfg_check", repo_root / "scripts" / "switch-pc-sync.py"
        )
        mod = importlib.util.module_from_spec(spec)
        assert spec and spec.loader
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)

        parsed_cfg = mod.SyncConfig.from_file(cfg_file)
        self.assertEqual(parsed_cfg.profile_for_folder("Super Mario Bros. Wonder"), "Daniel")
        self.assertEqual(parsed_cfg.profile_for_folder("super mario odyssey"), "Odyssey")
        self.assertEqual(parsed_cfg.profile_for_folder("Other Game"), "")


class ClientScriptsTests(TestCase):
    def _load_script(self, script_name: str):
        import importlib.util

        repo_root = Path(__file__).resolve().parents[2]
        script_path = repo_root / "scripts" / script_name
        spec = importlib.util.spec_from_file_location(
            script_name.replace("-", "_").replace(".py", ""), script_path
        )
        module = importlib.util.module_from_spec(spec)
        assert spec and spec.loader
        import sys

        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        return module

    def test_switch_pc_sync_pull_meta_preservation_slot_map_and_conflicts(self):
        import shutil
        import tempfile
        import zipfile

        mod = self._load_script("switch-pc-sync.py")
        tmp = Path(tempfile.mkdtemp(prefix="memcard-swsync-"))
        self.addCleanup(lambda: shutil.rmtree(tmp, ignore_errors=True))

        remote_root = tmp / "remote"
        local_dir = tmp / "pc-save"
        state_dir = tmp / "state"

        class FakeBackend:
            def __init__(self, root: Path):
                self.root = root
                self.counter = 0

            def list_zips(self, jksv_folder: str):
                folder = self.root / jksv_folder
                if not folder.is_dir():
                    return []
                out = []
                for p in sorted(folder.glob("*.zip")):
                    st = p.stat()
                    out.append(
                        mod.RemoteZipEntry(
                            name=p.name,
                            mod_time=f"{st.st_mtime_ns}",
                            size=st.st_size,
                        )
                    )
                out.sort(key=lambda e: (e.mod_time, e.name))
                return out

            def download_file(self, jksv_folder: str, filename: str, dest: Path):
                shutil.copy2(self.root / jksv_folder / filename, dest)

            def upload_file(self, src: Path, jksv_folder: str, filename: str):
                dest = self.root / jksv_folder / filename
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dest)
                self.counter += 1
                ts = 1700000000 + self.counter * 10
                os.utime(dest, (ts, ts))

        backend = FakeBackend(remote_root)

        # Seed remote Switch backup with .nx_save_meta.bin and File2.bin (mapped to File1.bin on PC)
        seed_zip = remote_root / "Super Mario Odyssey" / "Switch - 2026-12-13.zip"
        seed_zip.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(seed_zip, "w") as zf:
            zf.writestr(".nx_save_meta.bin", b"NXMETA-BYTES")
            zf.writestr("Common.bin", b"COMMON-V1")
            zf.writestr("File2.bin", b"SLOT2-FROM-SWITCH")
        os.utime(seed_zip, (1700000001, 1700000001))

        game = mod.GameMapping(
            name="Super Mario Odyssey",
            jksv_folder="Super Mario Odyssey",
            local_dir=local_dir,
            process_names=("OdysseyRecomp",),
            required_files=("Common.bin",),
            slot_map={"File1.bin": "File2.bin"},
        )
        config = mod.SyncConfig(
            remote="memcard-jksv:",
            state_dir=state_dir,
            pc_prefix="PC - ",
            games=(game,),
        )
        state: dict = {"games": {}}

        # Running process blocks sync
        res_run = mod.sync_game(
            game,
            config=config,
            backend=backend,
            state=state,
            process_checker=lambda _: ["odysseyrecomp"],
        )
        self.assertEqual(res_run.action, "skipped_running")

        # 1. First sync pulls from Switch, maps File2.bin -> File1.bin, caches .nx_save_meta.bin
        res_pull = mod.sync_game(
            game,
            config=config,
            backend=backend,
            state=state,
            process_checker=lambda _: [],
        )
        self.assertEqual(res_pull.action, "pulled")
        self.assertEqual((local_dir / "Common.bin").read_bytes(), b"COMMON-V1")
        self.assertEqual((local_dir / "File1.bin").read_bytes(), b"SLOT2-FROM-SWITCH")
        self.assertFalse((local_dir / ".nx_save_meta.bin").exists())

        # 2. Second sync without changes is up_to_date
        res_noop = mod.sync_game(
            game,
            config=config,
            backend=backend,
            state=state,
            process_checker=lambda _: [],
        )
        self.assertEqual(res_noop.action, "up_to_date")

        # 3. Missing required file blocks push
        (local_dir / "Common.bin").unlink()
        (local_dir / "File1.bin").write_bytes(b"SLOT-EDITED-PC")
        res_err = mod.sync_game(
            game,
            config=config,
            backend=backend,
            state=state,
            process_checker=lambda _: [],
        )
        self.assertEqual(res_err.action, "error")

        # 4. Restore Common.bin -> pushes PC zip preserving .nx_save_meta.bin and mapping File1.bin -> File2.bin
        (local_dir / "Common.bin").write_bytes(b"COMMON-V2")
        res_push = mod.sync_game(
            game,
            config=config,
            backend=backend,
            state=state,
            process_checker=lambda _: [],
        )
        self.assertEqual(res_push.action, "pushed")
        self.assertTrue(res_push.remote_zip.startswith("PC - "))
        pushed_zip = remote_root / "Super Mario Odyssey" / res_push.remote_zip
        with zipfile.ZipFile(pushed_zip, "r") as zf:
            self.assertEqual(zf.read(".nx_save_meta.bin"), b"NXMETA-BYTES")
            self.assertEqual(zf.read("Common.bin"), b"COMMON-V2")
            self.assertEqual(zf.read("File2.bin"), b"SLOT-EDITED-PC")

        # 5. Divergent changes on both Switch and PC -> conflict (no overwrite)
        switch_zip2 = remote_root / "Super Mario Odyssey" / "Switch - 2026-12-14.zip"
        with zipfile.ZipFile(switch_zip2, "w") as zf:
            zf.writestr(".nx_save_meta.bin", b"NXMETA-BYTES")
            zf.writestr("Common.bin", b"COMMON-SWITCH-NEW")
            zf.writestr("File2.bin", b"SLOT-SWITCH-NEW")
        os.utime(switch_zip2, (1700001000, 1700001000))
        (local_dir / "File1.bin").write_bytes(b"SLOT-PC-CONFLICT")

        with patch.object(mod, "notify_desktop"):
            res_conf = mod.sync_game(
                game,
                config=config,
                backend=backend,
                state=state,
                process_checker=lambda _: [],
            )
        self.assertEqual(res_conf.action, "conflict")
        self.assertEqual((local_dir / "File1.bin").read_bytes(), b"SLOT-PC-CONFLICT")

        # 6. force_pull backs up local dir and applies Switch version
        res_fpull = mod.sync_game(
            game,
            config=config,
            backend=backend,
            state=state,
            force_pull=True,
            process_checker=lambda _: [],
        )
        self.assertEqual(res_fpull.action, "pulled")
        self.assertEqual((local_dir / "File1.bin").read_bytes(), b"SLOT-SWITCH-NEW")
        backups = list((state_dir / "backups" / game.slug).iterdir())
        self.assertEqual(len(backups), 1)
        self.assertEqual((backups[0] / "File1.bin").read_bytes(), b"SLOT-PC-CONFLICT")

    def test_switch_pc_sync_auto_discovers_all_emulator_games_via_title_id(self):
        import shutil
        import struct
        import tempfile
        import zipfile

        mod = self._load_script("switch-pc-sync.py")
        tmp = Path(tempfile.mkdtemp(prefix="memcard-swauto-"))
        self.addCleanup(lambda: shutil.rmtree(tmp, ignore_errors=True))

        remote_root = tmp / "remote"
        eden_root = tmp / "eden_saves"
        totk_dir = eden_root / "A1B2C3D4E5F60000" / "0100F2C0115B6000"
        totk_dir.mkdir(parents=True, exist_ok=True)
        state_dir = tmp / "state"

        # Real 86-byte JKSV .nx_save_meta.bin header with TotK Title ID 0x0100F2C0115B6000
        totk_tid_int = 0x0100F2C0115B6000
        nx_meta = struct.pack("<4sBQ", b"JKSV", 1, totk_tid_int) + (b"\x00" * 73)
        self.assertEqual(mod.extract_title_id_from_nx_meta(nx_meta), "0100F2C0115B6000")

        totk_zip = remote_root / "Zelda TotK" / "Switch - 2026-12-13.zip"
        totk_zip.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(totk_zip, "w") as zf:
            zf.writestr(".nx_save_meta.bin", nx_meta)
            zf.writestr("slot_00/progress.sav", b"TOTK-PROGRESS-FROM-SWITCH")

        class AutoFakeBackend:
            def __init__(self, root: Path):
                self.root = root

            def list_folders(self):
                return sorted(p.name for p in self.root.iterdir() if p.is_dir())

            def list_zips(self, jksv_folder: str):
                folder = self.root / jksv_folder
                return [
                    mod.RemoteZipEntry(name=p.name, mod_time="1", size=p.stat().st_size)
                    for p in sorted(folder.glob("*.zip"))
                ]

            def download_file(self, jksv_folder: str, filename: str, dest: Path):
                shutil.copy2(self.root / jksv_folder / filename, dest)

            def upload_file(self, src: Path, jksv_folder: str, filename: str):
                shutil.copy2(src, self.root / jksv_folder / filename)

        backend = AutoFakeBackend(remote_root)
        config = mod.SyncConfig(
            remote="memcard-jksv:",
            state_dir=state_dir,
            pc_prefix="PC - ",
            games=(),
            emulator_save_roots=(
                mod.EmulatorSaveRoot(
                    name="Eden",
                    root_dir=eden_root,
                    process_names=("eden",),
                    enabled=True,
                ),
            ),
        )
        state: dict = {"games": {}}
        discovered = mod.discover_emulator_games(config, backend, state)
        self.assertEqual(len(discovered), 1)
        self.assertEqual(discovered[0].jksv_folder, "Zelda TotK")
        self.assertEqual(discovered[0].local_dir, totk_dir)

        res = mod.sync_game(
            discovered[0],
            config=config,
            backend=backend,
            state=state,
            process_checker=lambda _: [],
        )
        self.assertEqual(res.action, "pulled")
        self.assertEqual(
            (totk_dir / "slot_00/progress.sav").read_bytes(),
            b"TOTK-PROGRESS-FROM-SWITCH",
        )

    def test_switch_pc_sync_manual_scan_discovers_recomps_by_signature_and_wraps_desktop(self):
        import shutil
        import tempfile
        import zipfile
        from dataclasses import replace

        mod = self._load_script("switch-pc-sync.py")
        tmp = Path(tempfile.mkdtemp(prefix="memcard-recomp-auto-"))
        self.addCleanup(lambda: shutil.rmtree(tmp, ignore_errors=True))

        remote_root = tmp / "remote"
        scan_root = tmp / "local_share"
        desktop_dir = tmp / "applications"
        state_dir = tmp / "state"
        desktop_dir.mkdir(parents=True, exist_ok=True)

        # PC recomps (no manual preset!) + decoy backup folder + unrelated app
        wonder_save = scan_root / "superwonders" / "user" / "save"
        wonder_save.mkdir(parents=True, exist_ok=True)
        for fname in ("game_data.sav", "game_sub_data.sav", "game_account.sav", "option_data.sav"):
            (wonder_save / fname).write_bytes(b"PC-WONDER-" + fname.encode("ascii"))

        odyssey_save = scan_root / "super-odyssey-pc-recomp" / "save" / "save_0"
        odyssey_save.mkdir(parents=True, exist_ok=True)
        (odyssey_save / "Common.bin").write_bytes(b"PC-ODYSSEY-COMMON")
        (odyssey_save / "File1.bin").write_bytes(b"PC-ODYSSEY-FILE1")

        # Backup directory must be skipped by scanner
        odyssey_bak = scan_root / "super-odyssey-pc-recomp" / "save_0.backup-20261213-1222"
        odyssey_bak.mkdir(parents=True, exist_ok=True)
        (odyssey_bak / "Common.bin").write_bytes(b"OLD-BACKUP")
        (odyssey_bak / "File1.bin").write_bytes(b"OLD-BACKUP")

        unrelated = scan_root / "random-app" / "cfg"
        unrelated.mkdir(parents=True, exist_ok=True)
        (unrelated / "config.ini").write_bytes(b"key=val")

        # Longshot (Ocarina of Time Remaster using TotK save layout) must be skipped
        longshot_save = scan_root / "longshot" / "zelda-saves"
        (longshot_save / "slot_00").mkdir(parents=True, exist_ok=True)
        (longshot_save / "account.sav").write_bytes(b"LONGSHOT-ACC")
        (longshot_save / "option.sav").write_bytes(b"LONGSHOT-OPT")
        (longshot_save / "slot_00" / "progress.sav").write_bytes(b"LONGSHOT-OOT")

        totk_zip = (
            remote_root / "The Legend of Zelda Tears of the Kingdom" / "Switch - 2026-12-13.zip"
        )
        totk_zip.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(totk_zip, "w") as zf:
            zf.writestr("account.sav", b"TOTK-ACC")
            zf.writestr("option.sav", b"TOTK-OPT")
            zf.writestr("slot_00/progress.sav", b"TOTK-PROG")

        # Desktop entry with main Exec and a secondary Action Exec
        wonder_desktop = desktop_dir / "superwonders.desktop"
        wonder_desktop.write_text(
            "[Desktop Entry]\n"
            "Type=Application\n"
            "Name=SuperWonders\n"
            "Exec=/home/user/Applications/SuperWonders-v1.2.0-Linux-x64.AppImage\n\n"
            "[Desktop Action Configuration]\n"
            "Name=SuperWonders Launcher\n"
            "Exec=/home/user/Applications/SuperWonders-v1.2.0-Linux-x64.AppImage --config\n",
            encoding="utf-8",
        )

        # Remote JKSV zips
        wonder_zip = remote_root / "Super Mario Bros. Wonder" / "Switch - 2026-12-13.zip"
        wonder_zip.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(wonder_zip, "w") as zf:
            zf.writestr(".nx_save_meta.bin", b"WONDER-META")
            zf.writestr("game_data.sav", b"SW-WONDER-DATA")
            zf.writestr("game_sub_data.sav", b"SW-WONDER-SUB")
            zf.writestr("game_account.sav", b"SW-WONDER-ACC")
            zf.writestr("option_data.sav", b"SW-WONDER-OPT")

        odyssey_zip = remote_root / "Super Mario Odyssey" / "Switch - 2026-12-13.zip"
        odyssey_zip.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(odyssey_zip, "w") as zf:
            zf.writestr(".nx_save_meta.bin", b"ODYSSEY-META")
            zf.writestr("Common.bin", b"SW-ODYSSEY-COMMON")
            zf.writestr("File1.bin", b"SW-ODYSSEY-FILE1")

        # Unrelated remote game with only generic config.ini should NOT false-match random-app
        generic_zip = remote_root / "Other Unrelated Game" / "Switch - 2026-12-13.zip"
        generic_zip.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(generic_zip, "w") as zf:
            zf.writestr("config.ini", b"a=b")

        class RecompFakeBackend:
            def __init__(self, root: Path):
                self.root = root

            def list_folders(self):
                return sorted(p.name for p in self.root.iterdir() if p.is_dir())

            def list_zips(self, jksv_folder: str):
                folder = self.root / jksv_folder
                return [
                    mod.RemoteZipEntry(name=p.name, mod_time="1", size=p.stat().st_size)
                    for p in sorted(folder.glob("*.zip"))
                ]

            def download_file(self, jksv_folder: str, filename: str, dest: Path):
                shutil.copy2(self.root / jksv_folder / filename, dest)

        backend = RecompFakeBackend(remote_root)
        config = mod.SyncConfig(
            remote="memcard-jksv:",
            state_dir=state_dir,
            pc_prefix="PC - ",
            games=(),
            auto_discover_recomps=False,
            auto_scan_mounted_drives=False,
            recomp_scan_roots=(scan_root,),
        )
        state: dict = {"games": {}}
        self.assertEqual(mod.discover_recomp_games(config, backend, state), [])
        discovered = mod.discover_recomp_games(
            config, backend, state, desktop_dirs=(desktop_dir,), force_rescan=True
        )
        by_folder = {g.jksv_folder: g for g in discovered}
        self.assertEqual(
            set(by_folder.keys()),
            {"Super Mario Bros. Wonder", "Super Mario Odyssey"},
        )
        self.assertEqual(by_folder["Super Mario Bros. Wonder"].local_dir, wonder_save)
        self.assertEqual(by_folder["Super Mario Odyssey"].local_dir, odyssey_save)
        self.assertIn("SuperWonders", by_folder["Super Mario Bros. Wonder"].process_names)

        # Second call hits both positive and negative cache (zero extra downloads!)
        self.assertIn("Other Unrelated Game", state.get("unmatched_recomps", {}))
        downloads_called = []
        orig_dl = backend.download_file

        def _counting_dl(folder, filename, dest):
            downloads_called.append((folder, filename))
            return orig_dl(folder, filename, dest)

        backend.download_file = _counting_dl
        discovered_cached = mod.discover_recomp_games(
            replace(config, auto_discover_recomps=True),
            backend,
            state,
            desktop_dirs=(desktop_dir,),
        )
        self.assertEqual(len(discovered_cached), 2)
        self.assertEqual(downloads_called, [])

        # Auto-wrap .desktop (only [Desktop Entry] Exec=, idempotent, backup created)
        fake_bin = tmp / "memcard-switch-sync"
        wrapped = mod.install_desktop_wrappers(
            discovered, desktop_dirs=(desktop_dir,), sync_bin=fake_bin
        )
        self.assertEqual(len(wrapped), 1)
        self.assertTrue((desktop_dir / "superwonders.desktop.memcard.bak").is_file())
        content = wonder_desktop.read_text(encoding="utf-8")
        self.assertIn(
            '--game "Super Mario Bros. Wonder" --wrap -- /home/user/Applications/SuperWonders-v1.2.0-Linux-x64.AppImage',
            content,
        )
        self.assertIn(
            "\nExec=/home/user/Applications/SuperWonders-v1.2.0-Linux-x64.AppImage --config\n",
            content,
        )
        # Running again is idempotent
        wrapped_again = mod.install_desktop_wrappers(
            discovered, desktop_dirs=(desktop_dir,), sync_bin=fake_bin
        )
        self.assertEqual(wrapped_again, [])

    def test_switch_pc_sync_discovers_mounted_drives_and_totk_nested_saves(self):
        import shutil
        import tempfile
        import zipfile

        mod = self._load_script("switch-pc-sync.py")
        tmp = Path(tempfile.mkdtemp(prefix="memcard-drives-"))
        self.addCleanup(lambda: shutil.rmtree(tmp, ignore_errors=True))

        # 1. Test /proc/mounts parser with real secondary drives + excluded mounts
        fake_home = tmp / "home" / "user"
        hd500 = fake_home / "hd500"
        spaced_drive = tmp / "mnt" / "My Games"
        ro_drive = tmp / "mnt" / "readonly"
        loop_drive = tmp / "mnt" / "loopdisk"
        hidden_snap = tmp / "mnt" / ".snapshots"
        for d in (fake_home, hd500, spaced_drive, ro_drive, loop_drive, hidden_snap):
            d.mkdir(parents=True, exist_ok=True)

        fake_mounts = tmp / "proc_mounts"
        fake_mounts.write_text(
            "\n".join(
                [
                    "/dev/nvme0n1p2 / ext4 rw,relatime 0 0",
                    "/dev/nvme0n1p1 /boot/efi vfat rw,relatime 0 0",
                    f"/dev/nvme0n1p3 {fake_home} ext4 rw,relatime 0 0",
                    f"/dev/sdb1 {hd500} ext4 rw,relatime 0 0",
                    f"/dev/sdc1 {str(spaced_drive).replace(' ', r'\040')} ntfs3 rw,relatime 0 0",
                    f"/dev/sdd1 {ro_drive} ext4 ro,relatime 0 0",
                    f"/dev/loop0 {loop_drive} ext4 rw,relatime 0 0",
                    f"/dev/sde1 {hidden_snap} btrfs rw,relatime 0 0",
                    "tmpfs /tmp tmpfs rw,nosuid,nodev 0 0",
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        mounts = mod.discover_mounted_drive_roots(fake_mounts, home_dir=fake_home)
        self.assertEqual(set(mounts), {hd500.resolve(), spaced_drive.resolve()})

        # 2. Test discovering TotK-Recomp real layout on secondary drive:
        #    profile/save/<hex-uid>/ alongside profile/save-tx/work/ (must NOT cause ambiguity!)
        #    and huge album/ subdir (must NOT starve slot_00/)
        totk_save = hd500 / "TotK-Recomp" / "profile" / "save" / "5f8cda5df869559936d3d5c7dc9b8b12"
        (totk_save / "slot_00").mkdir(parents=True, exist_ok=True)
        (totk_save / "slot_00" / "progress.sav").write_bytes(b"TOTK-PROGRESS")
        (totk_save / "slot_00" / "caption.sav").write_bytes(b"TOTK-CAPTION")
        (totk_save / "slot_00" / "caption.jpg").write_bytes(b"JPG")
        (totk_save / "option.sav").write_bytes(b"OPT")
        # Transactional staging copy save-tx/work/ must be skipped cleanly
        totk_tx = hd500 / "TotK-Recomp" / "profile" / "save-tx" / "work"
        (totk_tx / "slot_00").mkdir(parents=True, exist_ok=True)
        (totk_tx / "slot_00" / "progress.sav").write_bytes(b"TOTK-PROGRESS")
        (totk_tx / "slot_00" / "caption.sav").write_bytes(b"TOTK-CAPTION")
        (totk_tx / "option.sav").write_bytes(b"OPT")
        # Large album/ sorted before slot_00/ must NOT starve slot_00/ or drop totk_save
        album_dir = totk_save / "album"
        album_dir.mkdir(parents=True, exist_ok=True)
        for idx in range(150):
            (album_dir / f"pict_{idx:03d}.jpg").write_bytes(b"P")

        # Heavy ignored directory on secondary drive should be skipped cleanly
        steam_dir = hd500 / "SteamLibrary" / "steamapps" / "TotK"
        steam_dir.mkdir(parents=True, exist_ok=True)
        (steam_dir / "progress.sav").write_bytes(b"IGNORE")

        remote_root = tmp / "remote"
        totk_zip = (
            remote_root / "The Legend of Zelda Tears of the Kingdom" / "Switch - 2026-12-13.zip"
        )
        totk_zip.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(totk_zip, "w") as zf:
            zf.writestr("slot_00/progress.sav", b"SW-TOTK")
            zf.writestr("slot_00/caption.sav", b"SW-CAP")
            zf.writestr("slot_00/caption.jpg", b"SW-JPG")

        class FakeBackend:
            def list_folders(self):
                return sorted(p.name for p in remote_root.iterdir() if p.is_dir())

            def list_zips(self, jksv_folder: str):
                folder = remote_root / jksv_folder
                return [
                    mod.RemoteZipEntry(name=p.name, mod_time="1", size=p.stat().st_size)
                    for p in sorted(folder.glob("*.zip"))
                ]

            def download_file(self, jksv_folder: str, filename: str, dest: Path):
                shutil.copy2(remote_root / jksv_folder / filename, dest)

        empty_default_root = tmp / "empty_default"
        empty_default_root.mkdir(parents=True, exist_ok=True)
        state_dir = tmp / "state"

        # With auto_scan_mounted_drives=True, discovers TotK on hd500
        cfg_on = mod.SyncConfig(
            remote="memcard-jksv:",
            state_dir=state_dir,
            pc_prefix="PC - ",
            games=(),
            auto_discover_recomps=True,
            auto_scan_mounted_drives=True,
            recomp_scan_roots=(empty_default_root,),
        )
        discovered = mod.discover_recomp_games(
            cfg_on,
            FakeBackend(),
            {"games": {}},
            desktop_dirs=(tmp / "no_desktop",),
            mounted_roots=mounts,
        )
        self.assertEqual(len(discovered), 1)
        self.assertEqual(discovered[0].jksv_folder, "The Legend of Zelda Tears of the Kingdom")
        self.assertEqual(discovered[0].local_dir, totk_save.resolve())

        # With auto_scan_mounted_drives=False, secondary drive is not scanned
        cfg_off = mod.SyncConfig(
            remote="memcard-jksv:",
            state_dir=state_dir,
            pc_prefix="PC - ",
            games=(),
            auto_discover_recomps=True,
            auto_scan_mounted_drives=False,
            recomp_scan_roots=(empty_default_root,),
        )
        discovered_off = mod.discover_recomp_games(
            cfg_off,
            FakeBackend(),
            {"games": {}},
            desktop_dirs=(tmp / "no_desktop",),
            mounted_roots=mounts,
        )
        self.assertEqual(discovered_off, [])

        # With drive explicitly listed in recomp_exclude_dirs, it is skipped
        cfg_ex = mod.SyncConfig(
            remote="memcard-jksv:",
            state_dir=state_dir,
            pc_prefix="PC - ",
            games=(),
            auto_discover_recomps=True,
            auto_scan_mounted_drives=True,
            recomp_scan_roots=(empty_default_root,),
            recomp_exclude_dirs=(str(hd500),),
        )
        discovered_ex = mod.discover_recomp_games(
            cfg_ex,
            FakeBackend(),
            {"games": {}},
            desktop_dirs=(tmp / "no_desktop",),
            mounted_roots=mounts,
        )
        self.assertEqual(discovered_ex, [])

        # Verify panel default payload and Connect page expose mounted drive & scan roots controls
        from django.contrib.auth import get_user_model

        from saves.services.providers import default_switch_sync_payload

        default_payload = default_switch_sync_payload()
        self.assertFalse(default_payload["auto_discover_recomps"])
        self.assertTrue(default_payload["auto_scan_mounted_drives"])
        self.assertTrue(default_payload["auto_wrap_desktop"])
        self.assertFalse(mod.SyncConfig.from_dict({}).auto_discover_recomps)
        self.assertTrue(mod.SyncConfig.from_dict({}).auto_wrap_desktop)

        # Verify .desktop matching on secondary drive matches TotK and never false-matches unrelated app on same drive
        desk_dir = tmp / "applications"
        desk_dir.mkdir(parents=True, exist_ok=True)
        unrelated_bin = hd500 / "OtherTool" / "OtherTool"
        unrelated_bin.parent.mkdir(parents=True, exist_ok=True)
        unrelated_bin.write_bytes(b"")
        (desk_dir / "othertool.desktop").write_text(
            f"[Desktop Entry]\nName=Other Tool\nExec={unrelated_bin}\n",
            encoding="utf-8",
        )
        totk_bin = hd500 / "TotK-Recomp" / "totk"
        totk_bin.write_bytes(b"")
        totk_desk = desk_dir / "totk-recomp.desktop"
        totk_desk.write_text(
            f"[Desktop Entry]\nName=The Legend of Zelda: Tears of the Kingdom (Recomp)\nPath={hd500 / 'TotK-Recomp'}\nExec={totk_bin}\n",
            encoding="utf-8",
        )
        matched_desk = mod.find_matching_desktop_entry(
            "The Legend of Zelda Tears of the Kingdom",
            totk_save,
            desktop_dirs=(desk_dir,),
        )
        self.assertIsNotNone(matched_desk)
        self.assertEqual(matched_desk[0], totk_desk)
        self.assertIn("totk", matched_desk[2])
        self.assertIn("TotK-Recomp", matched_desk[2])
        wrapped = mod.install_desktop_wrappers(
            discovered, desktop_dirs=(desk_dir,), sync_bin=tmp / "memcard-switch-sync"
        )
        self.assertEqual(len(wrapped), 1)
        self.assertIn("--wrap --", totk_desk.read_text(encoding="utf-8"))
        self.assertNotIn("--wrap", (desk_dir / "othertool.desktop").read_text(encoding="utf-8"))

        user = get_user_model().objects.create_user(username="drive_tester", password="pw")
        self.client.force_login(user)
        resp = self.client.get(reverse("saves:connect_hub"), {"advanced": "1"})
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "auto_scan_mounted_drives")
        self.assertContains(resp, "recomp_scan_roots")

    def test_switch_pc_sync_remote_config_refresh_and_initial_policy(self):
        import json
        import shutil
        import tempfile
        import zipfile

        mod = self._load_script("switch-pc-sync.py")
        tmp = Path(tempfile.mkdtemp(prefix="memcard-swcfg-"))
        self.addCleanup(lambda: shutil.rmtree(tmp, ignore_errors=True))

        remote_root = tmp / "remote"
        remote_root.mkdir(parents=True, exist_ok=True)
        local_dir = tmp / "pc-save"
        local_dir.mkdir(parents=True, exist_ok=True)
        state_dir = tmp / "state"

        # 1. Remote config refresh preserves local remote/state_dir while adopting server games/policy
        local_cfg_path = tmp / "switch-sync.json"
        local_cfg_path.write_text(
            json.dumps(
                {
                    "remote": "custom-remote:",
                    "state_dir": str(state_dir),
                    "games": [],
                }
            ),
            encoding="utf-8",
        )
        remote_cfg_path = remote_root / mod.REMOTE_CONFIG_FILENAME
        remote_cfg_path.write_text(
            json.dumps(
                {
                    "remote": "memcard-jksv:",
                    "initial_conflict_policy": "newest",
                    "auto_discover_recomps": True,
                    "games": [
                        {
                            "name": "Super Mario Bros. Wonder",
                            "jksv_folder": "Super Mario Bros. Wonder",
                            "local_dir": str(local_dir),
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )

        class CfgFakeBackend:
            def __init__(self, root: Path):
                self.root = root

            def download_root_file(self, filename: str, dest: Path) -> bool:
                src = self.root / filename
                if not src.is_file():
                    return False
                shutil.copy2(src, dest)
                return True

            def list_zips(self, jksv_folder: str):
                folder = self.root / jksv_folder
                if not folder.is_dir():
                    return []
                out = []
                for p in sorted(folder.glob("*.zip")):
                    st = p.stat()
                    out.append(
                        mod.RemoteZipEntry(
                            name=p.name,
                            mod_time=f"{st.st_mtime_ns}",
                            size=st.st_size,
                        )
                    )
                out.sort(key=lambda e: (e.mod_time, e.name))
                return out

            def download_file(self, jksv_folder: str, filename: str, dest: Path):
                shutil.copy2(self.root / jksv_folder / filename, dest)

            def upload_file(self, src: Path, jksv_folder: str, filename: str):
                dest = self.root / jksv_folder / filename
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dest)

        backend = CfgFakeBackend(remote_root)
        cfg0 = mod.SyncConfig.from_file(local_cfg_path)
        cfg1 = mod.refresh_config_from_remote(cfg0, local_cfg_path, backend)
        self.assertEqual(cfg1.remote, "custom-remote:")
        self.assertEqual(cfg1.initial_conflict_policy, "newest")
        self.assertEqual(len(cfg1.games), 1)
        self.assertEqual(cfg1.games[0].name, "Super Mario Bros. Wonder")

        # 2. First sync with initial_conflict_policy="newest": Switch zip is newer -> pulls with backup!
        pc_sav = local_dir / "game_data.sav"
        pc_sav.write_bytes(b"PC-OLD-SAVE")
        os.utime(pc_sav, (1700000100, 1700000100))

        sw_zip = remote_root / "Super Mario Bros. Wonder" / "Switch - 2026-12-13.zip"
        sw_zip.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(sw_zip, "w") as zf:
            zf.writestr(".nx_save_meta.bin", b"WONDER-META")
            zf.writestr("game_data.sav", b"SWITCH-NEWER-SAVE")
        os.utime(sw_zip, (1700000500, 1700000500))

        state: dict = {"games": {}}
        res1 = mod.sync_game(
            cfg1.games[0],
            config=cfg1,
            backend=backend,
            state=state,
            process_checker=lambda _: [],
        )
        self.assertEqual(res1.action, "pulled")
        self.assertEqual(pc_sav.read_bytes(), b"SWITCH-NEWER-SAVE")
        self.assertEqual(len(list((state_dir / "backups" / cfg1.games[0].slug).iterdir())), 1)

        # 3. After initial sync, real divergence on BOTH sides STILL triggers safe conflict!
        pc_sav.write_bytes(b"PC-POST-SYNC-EDIT")
        sw_zip2 = remote_root / "Super Mario Bros. Wonder" / "Switch - 2026-12-14.zip"
        with zipfile.ZipFile(sw_zip2, "w") as zf:
            zf.writestr(".nx_save_meta.bin", b"WONDER-META")
            zf.writestr("game_data.sav", b"SWITCH-POST-SYNC-EDIT")
        os.utime(sw_zip2, (1700000900, 1700000900))

        with patch.object(mod, "notify_desktop"):
            res2 = mod.sync_game(
                cfg1.games[0],
                config=cfg1,
                backend=backend,
                state=state,
                process_checker=lambda _: [],
            )
        self.assertEqual(res2.action, "conflict")
        self.assertEqual(pc_sav.read_bytes(), b"PC-POST-SYNC-EDIT")

    def test_switch_pc_sync_filters_and_switches_jksv_profiles(self):
        import shutil
        import tempfile
        import zipfile

        mod = self._load_script("switch-pc-sync.py")
        tmp = Path(tempfile.mkdtemp(prefix="memcard-swprof-"))
        self.addCleanup(lambda: shutil.rmtree(tmp, ignore_errors=True))

        remote_root = tmp / "remote"
        game_remote = remote_root / "Super Mario Bros. Wonder"
        game_remote.mkdir(parents=True, exist_ok=True)
        local_dir = tmp / "pc-wonder"
        local_dir.mkdir(parents=True, exist_ok=True)
        state_dir = tmp / "state"

        # Seed 3 zips in the same JKSV folder: Daniel (oldest), MarioWonde (newer), generic PC (newest)
        def _mkzip(path: Path, payload: bytes, ts: int):
            with zipfile.ZipFile(path, "w") as zf:
                zf.writestr(".nx_save_meta.bin", b"WONDER-META")
                zf.writestr("game_data.sav", payload)
            os.utime(path, (ts, ts))

        _mkzip(game_remote / "Daniel - 2026-12-13_10-00-00.zip", b"SAVE-DANIEL-V1", 1700000100)
        _mkzip(
            game_remote / "MarioWonde - 2026-12-13_11-00-00.zip", b"SAVE-MARIOWONDE-V1", 1700000200
        )
        _mkzip(game_remote / "PC - 2026-12-13_12-00-00.zip", b"SAVE-GENERIC-PC", 1700000300)

        # PC already has a freshly created test save
        (local_dir / "game_data.sav").write_bytes(b"PC-INITIAL-TEST")

        class ProfFakeBackend:
            def __init__(self, root: Path):
                self.root = root
                self.seq = 0

            def list_subfolders(self, jksv_folder: str):
                base = self.root / jksv_folder if jksv_folder else self.root
                if not base.is_dir():
                    return []
                return sorted(p.name for p in base.iterdir() if p.is_dir())

            def list_zips(self, jksv_folder: str):
                folder = self.root / jksv_folder
                if not folder.is_dir():
                    return []
                out = [
                    mod.RemoteZipEntry(
                        name=p.name, mod_time=f"{p.stat().st_mtime_ns}", size=p.stat().st_size
                    )
                    for p in sorted(folder.glob("*.zip"))
                ]
                out.sort(key=lambda e: (e.mod_time, e.name))
                return out

            def download_file(self, jksv_folder: str, filename: str, dest: Path):
                shutil.copy2(self.root / jksv_folder / filename, dest)

            def upload_file(self, src: Path, jksv_folder: str, filename: str):
                dest = self.root / jksv_folder / filename
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dest)
                self.seq += 1
                ts = 1700000500 + self.seq * 10
                os.utime(dest, (ts, ts))

            def delete_file(self, jksv_folder: str, filename: str):
                (self.root / jksv_folder / filename).unlink(missing_ok=True)

        # Also seed an older legacy timestamped PC zip for Daniel to confirm auto-cleanup
        _mkzip(
            game_remote / "PC - Daniel - 2026-12-13_09-00-00.zip", b"LEGACY-PC-DANIEL", 1700000050
        )

        backend = ProfFakeBackend(remote_root)
        game = mod.GameMapping(
            name="Super Mario Bros. Wonder",
            jksv_folder="Super Mario Bros. Wonder",
            local_dir=local_dir,
        )
        cfg_daniel = mod.SyncConfig(
            remote="memcard-jksv:",
            state_dir=state_dir,
            pc_prefix="PC - ",
            games=(game,),
            # Existing opt-in fixed-name installations retain their legacy behavior.
            pc_zip_mode="fixed",
            cleanup_old_pc_zips=True,
            jksv_profile="daniel",
        )
        state: dict = {"games": {}}

        # 1. Selecting profile "daniel" pulls Daniel's zip (ignoring newer MarioWonde & generic PC) and backs up local save
        res1 = mod.sync_game(
            game, config=cfg_daniel, backend=backend, state=state, process_checker=lambda _: []
        )
        self.assertEqual(res1.action, "pulled")
        self.assertEqual(res1.remote_zip, "Daniel - 2026-12-13_10-00-00.zip")
        self.assertEqual((local_dir / "game_data.sav").read_bytes(), b"SAVE-DANIEL-V1")

        # 2. Playing on PC pushes as fixed "PC - daniel.zip" AND cleans up old timestamped PC zip for Daniel
        #    while preserving Switch's Daniel zip and MarioWonde zip!
        (local_dir / "game_data.sav").write_bytes(b"SAVE-DANIEL-FROM-PC")
        res2 = mod.sync_game(
            game, config=cfg_daniel, backend=backend, state=state, process_checker=lambda _: []
        )
        self.assertEqual(res2.action, "pushed")
        self.assertEqual(res2.remote_zip, "PC - daniel.zip")
        self.assertTrue((game_remote / "PC - daniel.zip").is_file())
        self.assertFalse((game_remote / "PC - Daniel - 2026-12-13_09-00-00.zip").exists())
        self.assertTrue((game_remote / "Daniel - 2026-12-13_10-00-00.zip").is_file())
        self.assertTrue((game_remote / "MarioWonde - 2026-12-13_11-00-00.zip").is_file())

        # 3. Even if MarioWonde makes a newer backup (or JKSV uploads an AUTO pre-restore backup),
        #    profile "daniel" stays up_to_date AND unprofiled mode also ignores AUTO backups!
        _mkzip(
            game_remote / "MarioWonde - 2026-12-14_10-00-00.zip", b"SAVE-MARIOWONDE-V2", 1700001000
        )
        _mkzip(
            game_remote / "AUTO - Daniel - 2026-12-14_11-00-00.zip",
            b"OLD-PRE-RESTORE-SAVE",
            1700002000,
        )
        res3 = mod.sync_game(
            game, config=cfg_daniel, backend=backend, state=state, process_checker=lambda _: []
        )
        self.assertEqual(res3.action, "up_to_date")
        self.assertEqual((local_dir / "game_data.sav").read_bytes(), b"SAVE-DANIEL-FROM-PC")
        _, unprof_entries = mod._resolve_remote_folder_and_zips(
            backend, "Super Mario Bros. Wonder", "", "PC - "
        )
        self.assertTrue(all(not e.name.startswith("AUTO - ") for e in unprof_entries))

        # 4. Switching profile in panel to "MarioWonde" pulls MarioWonde V2 cleanly (with backup of Daniel)
        cfg_mw = mod.SyncConfig(
            remote="memcard-jksv:",
            state_dir=state_dir,
            pc_prefix="PC - ",
            games=(game,),
            jksv_profile="MarioWonde",
        )
        res4 = mod.sync_game(
            game, config=cfg_mw, backend=backend, state=state, process_checker=lambda _: []
        )
        self.assertEqual(res4.action, "pulled")
        self.assertEqual(res4.remote_zip, "MarioWonde - 2026-12-14_10-00-00.zip")
        self.assertEqual((local_dir / "game_data.sav").read_bytes(), b"SAVE-MARIOWONDE-V2")
        self.assertEqual(len(list((state_dir / "backups" / game.slug).iterdir())), 2)

        # 5. Cross-device 3-way profile matching (PC <-> Android <-> Switch) & preserve_local_paths
        self.assertTrue(mod._zip_matches_profile("Android - Daniel.zip", "daniel", "PC - "))
        self.assertTrue(mod._zip_matches_profile("PC - Daniel.zip", "daniel", "Android - "))
        import json

        and_cfg_path = tmp / "android-sync.json"
        and_cfg_path.write_text(
            json.dumps(
                {
                    "remote": "memcard-jksv:",
                    "state_dir": str(state_dir),
                    "pc_prefix": "Android - ",
                    "preserve_local_paths": True,
                    "auto_discover_recomps": False,
                    "emulator_save_roots": [
                        {
                            "name": "Eden Android",
                            "root_dir": "/storage/emulated/0/Eden/nand/user/save/0000000000000000",
                            "enabled": True,
                        }
                    ],
                    "games": [],
                }
            ),
            encoding="utf-8",
        )
        (remote_root / mod.REMOTE_CONFIG_FILENAME).write_text(
            json.dumps(
                {
                    "pc_prefix": "PC - ",
                    "auto_discover_recomps": True,
                    "game_profiles": {"Super Mario Bros. Wonder": "Daniel"},
                    "emulator_save_roots": [
                        {"name": "Linux Eden", "root_dir": "~/.local/share/eden", "enabled": True}
                    ],
                }
            ),
            encoding="utf-8",
        )

        class AndCfgBackend:
            def download_root_file(self_b, filename: str, dest: Path) -> bool:
                src = remote_root / filename
                if not src.is_file():
                    return False
                shutil.copy2(src, dest)
                return True

        and_cfg0 = mod.SyncConfig.from_file(and_cfg_path)
        and_cfg1 = mod.refresh_config_from_remote(and_cfg0, and_cfg_path, AndCfgBackend())
        # Adopts server profile map while preserving Android paths & prefix!
        self.assertEqual(and_cfg1.profile_for_folder("Super Mario Bros. Wonder"), "Daniel")
        self.assertEqual(and_cfg1.pc_prefix, "Android - ")
        self.assertFalse(and_cfg1.auto_discover_recomps)
        self.assertEqual(
            str(and_cfg1.emulator_save_roots[0].root_dir),
            "/storage/emulated/0/Eden/nand/user/save/0000000000000000",
        )

    def test_n64_recomp_srm_converter_roundtrip_and_base_preservation(self):
        import shutil
        import tempfile

        mod = self._load_script("n64-recomp-srm.py")
        tmp = Path(tempfile.mkdtemp(prefix="memcard-n64-"))
        self.addCleanup(lambda: shutil.rmtree(tmp, ignore_errors=True))

        # FlashRAM (128 KiB, e.g. Zelda64Recomp / Majora's Mask)
        raw_fla = tmp / "mm.n64.us.1.0.bin"
        fla_bytes = b"ZELDA64!" + bytes(range(256)) * 511 + b"\x00" * (131072 - 8 - 256 * 511)
        raw_fla.write_bytes(fla_bytes)

        srm_out = tmp / "Majora.srm"
        detected = mod.raw_to_srm(raw_fla, srm_out)
        self.assertEqual(detected, "flashram")
        srm_bytes = srm_out.read_bytes()
        self.assertEqual(len(srm_bytes), mod.SRM_TOTAL_SIZE)
        self.assertEqual(srm_bytes[0x28800 : 0x28800 + 8], b"ZELDA64!")

        # Roundtrip srm -> raw with auto-detect
        extracted = tmp / "extracted.bin"
        extracted_type = mod.srm_to_raw(srm_out, extracted)
        self.assertEqual(extracted_type, "flashram")
        self.assertEqual(extracted.read_bytes(), fla_bytes)

        # Inject SRAM (32 KiB) using --base-srm preserves existing FlashRAM region
        raw_sra = tmp / "oot.sra"
        sra_bytes = b"OOT-SRAM" + b"\x12" * (32768 - 8)
        raw_sra.write_bytes(sra_bytes)
        merged_srm = tmp / "merged.srm"
        self.assertEqual(mod.raw_to_srm(raw_sra, merged_srm, base_srm=srm_out), "sram")
        merged_bytes = merged_srm.read_bytes()
        self.assertEqual(merged_bytes[0x20800 : 0x20800 + 8], b"OOT-SRAM")
        self.assertEqual(merged_bytes[0x28800 : 0x28800 + 8], b"ZELDA64!")

        # Word swap 32-bit
        self.assertEqual(
            mod.swap_words_32(b"\x01\x02\x03\x04\xaa\xbb\xcc\xdd"),
            b"\x04\x03\x02\x01\xdd\xcc\xbb\xaa",
        )


class ReliabilityAndWatcherTests(TestCase):
    def setUp(self):
        import shutil
        import tempfile

        self.tmp_root = Path(tempfile.mkdtemp(prefix="memcard-rel-saves-"))
        self.tmp_archive = Path(tempfile.mkdtemp(prefix="memcard-rel-arch-"))
        self.tmp_lock = Path(tempfile.mkdtemp(prefix="memcard-rel-lock-")) / ".scan.lock"
        self.addCleanup(lambda: shutil.rmtree(self.tmp_root, ignore_errors=True))
        self.addCleanup(lambda: shutil.rmtree(self.tmp_archive, ignore_errors=True))
        self.addCleanup(lambda: shutil.rmtree(self.tmp_lock.parent, ignore_errors=True))

        self._override = override_settings(
            SAVES_ROOT=self.tmp_root,
            SNAPSHOT_ARCHIVE_DIR=self.tmp_archive,
            SCAN_LOCK_FILE=self.tmp_lock,
            SCAN_ASYNC_ENABLED=False,
        )
        self._override.enable()
        self.addCleanup(self._override.disable)

        User = get_user_model()
        self.user = User.objects.create_user(username="ops", password="secret-password")
        self.client = Client()

    def test_sqlite_pragmas_configured_on_connection(self):
        from django.db import connection

        if connection.vendor != "sqlite":
            self.skipTest("Teste específico para SQLite")
        with connection.cursor() as cursor:
            cursor.execute("PRAGMA busy_timeout;")
            busy = cursor.fetchone()[0]
            cursor.execute("PRAGMA foreign_keys;")
            fk = cursor.fetchone()[0]
        self.assertGreaterEqual(busy, 30000)
        self.assertEqual(fk, 1)

    def test_scan_lock_prevents_concurrent_scans_and_recovers_stale_running(self):
        from saves.services.scanner import (
            ScanAlreadyRunningError,
            acquire_scan_lock,
            is_scan_locked,
        )

        # Simulate a stale RUNNING scan left over from a crashed process
        stale_run = ScanRun.objects.create(status=ScanRun.Status.RUNNING)

        with acquire_scan_lock():
            self.assertTrue(is_scan_locked())
            with self.assertRaises(ScanAlreadyRunningError):
                scan_saves()
            self.assertIsNone(scan_saves(skip_if_locked=True))

        self.assertFalse(is_scan_locked())
        run = scan_saves()
        self.assertIsNotNone(run)
        self.assertEqual(run.status, ScanRun.Status.OK)
        stale_run.refresh_from_db()
        self.assertEqual(stale_run.status, ScanRun.Status.ERROR)

    def test_api_scan_webhook_auth_and_enqueue(self):
        url = reverse("saves:api_trigger_scan")

        # Disabled when token is empty
        with override_settings(SCAN_WEBHOOK_TOKEN=""):
            resp_off = self.client.post(url)
            self.assertEqual(resp_off.status_code, 503)

        with override_settings(SCAN_WEBHOOK_TOKEN="my-secret-webhook-token"):
            # Missing or invalid token -> 401
            self.assertEqual(self.client.post(url).status_code, 401)
            self.assertEqual(
                self.client.post(url, HTTP_AUTHORIZATION="Bearer wrong").status_code,
                401,
            )

            # Valid Bearer token -> 202
            with patch("saves.views.enqueue_scan", return_value=(True, "ok")) as mock_enq:
                resp_ok = self.client.post(
                    url,
                    data='{"full": true, "notify": false}',
                    content_type="application/json",
                    HTTP_AUTHORIZATION="Bearer my-secret-webhook-token",
                )
                self.assertEqual(resp_ok.status_code, 202)
                self.assertEqual(resp_ok.json()["status"], "accepted")
                mock_enq.assert_called_once_with(
                    full=True,
                    notify=False,
                    prune=False,
                    fetch_covers=False,
                    check_alerts=False,
                )

            # Valid X-MemCard-Token while scan is already running -> 409
            with patch("saves.views.enqueue_scan", return_value=(False, "busy")):
                resp_busy = self.client.post(
                    url,
                    HTTP_X_MEMCARD_TOKEN="my-secret-webhook-token",
                )
                self.assertEqual(resp_busy.status_code, 409)
                self.assertEqual(resp_busy.json()["status"], "already_running")

    def test_trigger_scan_and_cover_fetch_enqueue_and_status_endpoint(self):
        self.client.force_login(self.user)
        game = Game.objects.create(
            name="Chrono Trigger",
            canonical_key="chrono-trigger",
            platform="SNES",
        )

        with patch(
            "saves.views.enqueue_scan", return_value=(True, "Iniciada em background")
        ) as m_scan:
            resp = self.client.post(
                reverse("saves:trigger_scan"),
                {"full": "1", "next": "/scans/"},
            )
            self.assertEqual(resp.status_code, 302)
            self.assertEqual(resp["Location"], "/scans/")
            m_scan.assert_called_once_with(full=True, async_mode=None)

        with override_settings(STEAMGRIDDB_API_KEY="key-123"):
            with patch(
                "saves.views.enqueue_cover_fetch", return_value=(True, "Capa em background")
            ) as m_cov:
                resp_cov = self.client.post(reverse("saves:game_fetch_cover", args=[game.pk]))
                self.assertEqual(resp_cov.status_code, 302)
                m_cov.assert_called_once_with(game.pk, force=True)

        status_resp = self.client.get(reverse("saves:scan_status"))
        self.assertEqual(status_resp.status_code, 200)
        self.assertIn("running", status_resp.json())

    def test_stale_sync_alert_respects_cooldown_and_force(self):
        from datetime import timedelta

        from saves.models import AlertState
        from saves.services.notifications import check_stale_sync_alert

        game = Game.objects.create(
            name="Super Metroid",
            canonical_key="super-metroid",
            platform="SNES",
        )
        ver = SaveVersion.objects.create(
            game=game,
            relative_path="retroarch/saves/Snes9x/Super Metroid (USA).srm",
            sha256="a" * 64,
            size=1024,
            modified_at=timezone.now() - timedelta(days=10),
        )
        SaveVersion.objects.filter(pk=ver.pk).update(
            detected_at=timezone.now() - timedelta(days=10)
        )

        with override_settings(STALE_SYNC_DAYS=7, STALE_SYNC_COOLDOWN_HOURS=24):
            with patch(
                "saves.services.notifications.send_telegram_message",
                return_value=True,
            ) as mock_tg:
                self.assertTrue(check_stale_sync_alert())
                self.assertEqual(mock_tg.call_count, 1)
                self.assertTrue(AlertState.objects.filter(key="stale_sync").exists())

                # Second call inside 24h cooldown must not re-send
                self.assertFalse(check_stale_sync_alert())
                self.assertEqual(mock_tg.call_count, 1)

                # force=True bypasses cooldown
                self.assertTrue(check_stale_sync_alert(force=True))
                self.assertEqual(mock_tg.call_count, 2)

    def test_gc_orphan_snapshots_removes_only_unreferenced_blobs(self):
        from saves.services.retention import gc_orphan_snapshots

        # Create one referenced save via scanner
        save_path = self.tmp_root / "retroarch/saves/Snes9x/EarthBound (USA).srm"
        save_path.parent.mkdir(parents=True, exist_ok=True)
        save_path.write_bytes(b"EARTHBOUND-REAL-SAVE")
        scan_saves()
        sv = SaveVersion.objects.get()
        referenced_blob = self.tmp_archive / sv.archived_path
        self.assertTrue(referenced_blob.is_file())

        # Create an orphan blob and a hidden temp file
        orphan_dir = self.tmp_archive / "ff"
        orphan_dir.mkdir(parents=True, exist_ok=True)
        orphan_blob = orphan_dir / ("f" * 64)
        orphan_blob.write_bytes(b"ORPHAN-DATA-12345")
        hidden_tmp = self.tmp_archive / ".snap-in-progress"
        hidden_tmp.write_bytes(b"TEMP")

        dry = gc_orphan_snapshots(dry_run=True)
        self.assertEqual(dry.blobs_deleted, 1)
        self.assertEqual(dry.bytes_freed, len(b"ORPHAN-DATA-12345"))
        self.assertTrue(orphan_blob.is_file())

        real = gc_orphan_snapshots(dry_run=False)
        self.assertEqual(real.blobs_deleted, 1)
        self.assertEqual(real.empty_dirs_removed, 1)
        self.assertFalse(orphan_blob.exists())
        self.assertFalse(orphan_dir.exists())
        self.assertTrue(referenced_blob.is_file())
        self.assertTrue(hidden_tmp.is_file())

    def test_inotify_tree_watcher_detects_save_and_ignores_noise(self):
        from saves.services.watcher import InotifyTreeWatcher, InotifyUnavailableError

        (self.tmp_root / "retroarch/saves/Snes9x").mkdir(parents=True, exist_ok=True)
        (self.tmp_root / "retroarch/config/Snes9x").mkdir(parents=True, exist_ok=True)

        try:
            watcher = InotifyTreeWatcher(self.tmp_root)
        except InotifyUnavailableError:
            self.skipTest("inotify indisponível neste ambiente")

        with watcher:
            # Ignored file should not appear in returned changed_paths
            (self.tmp_root / "retroarch/config/Snes9x/Snes9x.slangp").write_text(
                'shaders = "1"\n', encoding="utf-8"
            )
            # Real save should be detected
            (self.tmp_root / "retroarch/saves/Snes9x/Chrono Trigger (USA).srm").write_bytes(
                b"CT-SAVE"
            )
            events = watcher.poll_events(timeout=1.0)

        self.assertIn("retroarch/saves/Snes9x/Chrono Trigger (USA).srm", events)
        self.assertNotIn("retroarch/config/Snes9x/Snes9x.slangp", events)


class OrganizationCoversAndSerialsTests(TestCase):
    def setUp(self):
        import shutil
        import tempfile

        self.tmp_root = Path(tempfile.mkdtemp(prefix="memcard-s2-saves-"))
        self.tmp_archive = Path(tempfile.mkdtemp(prefix="memcard-s2-arch-"))
        self.tmp_media = Path(tempfile.mkdtemp(prefix="memcard-s2-media-"))
        self.tmp_lock = Path(tempfile.mkdtemp(prefix="memcard-s2-lock-")) / ".scan.lock"
        self.addCleanup(lambda: shutil.rmtree(self.tmp_root, ignore_errors=True))
        self.addCleanup(lambda: shutil.rmtree(self.tmp_archive, ignore_errors=True))
        self.addCleanup(lambda: shutil.rmtree(self.tmp_media, ignore_errors=True))
        self.addCleanup(lambda: shutil.rmtree(self.tmp_lock.parent, ignore_errors=True))

        self._override = override_settings(
            SAVES_ROOT=self.tmp_root,
            SNAPSHOT_ARCHIVE_DIR=self.tmp_archive,
            MEDIA_ROOT=self.tmp_media,
            SCAN_LOCK_FILE=self.tmp_lock,
            SCAN_ASYNC_ENABLED=False,
        )
        self._override.enable()
        self.addCleanup(self._override.disable)

        User = get_user_model()
        self.user = User.objects.create_user(username="curator", password="secret-password")
        self.client = Client()
        self.client.force_login(self.user)

    def _make_png_bytes(self) -> bytes:
        from io import BytesIO

        from PIL import Image

        buf = BytesIO()
        Image.new("RGB", (32, 48), color=(91, 140, 255)).save(buf, format="PNG")
        return buf.getvalue()

    @patch("saves.services.covers.requests.get")
    def test_banner_fetches_hero_from_steamgriddb(self, mock_get):
        from saves.services.covers import fetch_banner_for_game

        game = Game.objects.create(
            name="Hades II",
            canonical_key="hades-ii",
            platform="PC",
        )

        class DummyResp:
            status_code = 200

            def __init__(self, payload=None, content=b""):
                self._payload = payload
                self.content = content

            def raise_for_status(self):
                return None

            def json(self):
                return self._payload

        image_bytes = self._make_png_bytes()
        mock_get.side_effect = [
            DummyResp(payload={"data": [{"id": 1234, "name": "Hades II"}]}),
            DummyResp(
                payload={"data": [{"url": "https://cdn2.steamgriddb.com/hero/hades-ii.png"}]}
            ),
            DummyResp(content=image_bytes),
        ]

        with override_settings(STEAMGRIDDB_API_KEY="test-key"):
            self.assertTrue(fetch_banner_for_game(game))

        game.refresh_from_db()
        self.assertTrue(bool(game.banner))
        self.assertEqual(game.banner_source_id, "1234")
        self.assertTrue(game.banner_checked_at)
        self.assertEqual(mock_get.call_args_list[1].args[0].rsplit("/", 1)[-1], "1234")

    def test_game_detail_shows_saved_banner_and_fetch_endpoint(self):
        from django.core.files.base import ContentFile

        game = Game.objects.create(
            name="Hades II",
            canonical_key="hades-ii",
            platform="PC",
        )
        game.banner.save(
            "hades-ii-banner.png",
            ContentFile(self._make_png_bytes()),
            save=True,
        )
        banner_url = reverse("saves:game_banner", args=[game.pk])

        detail = self.client.get(reverse("saves:game_detail", args=[game.pk]))
        self.assertContains(detail, "has-game-banner")
        self.assertContains(detail, banner_url)

        with (
            override_settings(STEAMGRIDDB_API_KEY="test-key"),
            patch("saves.views_legacy.fetch_banner_for_game", return_value=True),
        ):
            response = self.client.post(
                reverse("saves:game_fetch_banner", args=[game.pk]),
                {"force": "1"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["banner_url"], banner_url)
        self.assertEqual(
            self.client.get(banner_url)["Content-Type"],
            "image/png",
        )

    def test_expanded_core_platform_map_and_libretro_suffixes(self):
        from saves.services.parser import infer_platform

        self.assertEqual(infer_platform("aethersx2"), "PS2")
        self.assertEqual(infer_platform("nethersx2"), "PS2")
        self.assertEqual(infer_platform("cemu"), "Wii U")
        self.assertEqual(infer_platform("eden"), "Nintendo Switch")
        self.assertEqual(infer_platform("ryujinx"), "Nintendo Switch")
        self.assertEqual(infer_platform("sudachi"), "Nintendo Switch")
        self.assertEqual(infer_platform("rpcs3"), "PS3")
        self.assertEqual(infer_platform("xemu"), "Xbox")
        self.assertEqual(infer_platform("vita3k"), "PS Vita")
        self.assertEqual(infer_platform("snes9x_libretro.so"), "SNES")
        self.assertEqual(infer_platform("mgba_libretro"), "GBA")

    def test_serial_mapping_translates_ps2_psp_switch_and_reprocesses_existing(self):
        from saves.models import TitleSerial
        from saves.services.scanner import reprocess_serial_games

        ps2_1 = parse_save_path("memcards/ps2-saves.ps2/BASLUS-20624Save1/BASLUS-20624Save1")
        ps2_2 = parse_save_path("memcards/ps2-saves.ps2/BASLUS-20624Save2/BASLUS-20624Save2")
        self.assertEqual(ps2_1.game_name, "The Simpsons: Hit & Run")
        self.assertEqual(ps2_1.canonical_key, ps2_2.canonical_key)

        ps2_kart = parse_save_path("memcards/ps2-saves.ps2/BASLUS-20649all/BASLUS-20649all")
        self.assertEqual(ps2_kart.game_name, "Crash Nitro Kart")

        psp = parse_save_path("standalone/PPSSPP-Ext/ULUS10336DATA00/DATA.BIN")
        self.assertEqual(psp.platform, "PSP")
        sw = parse_save_path("standalone/eden/0100000000010000/File1.bin")
        self.assertEqual(sw.platform, "Nintendo Switch")

        # Custom DB serial override + reprocess existing games
        TitleSerial.objects.create(serial="SLUS-99999", title="Custom PS2 Classic")
        g1 = Game.objects.create(
            name="BASLUS-99999Save1",
            canonical_key="baslus-99999save1",
            platform="PS2",
            core="PCSX2",
        )
        g2 = Game.objects.create(
            name="BASLUS-99999Save2",
            canonical_key="baslus-99999save2",
            platform="PS2",
            core="PCSX2",
        )
        SaveVersion.objects.create(
            game=g1,
            relative_path="memcards/ps2.ps2/BASLUS-99999Save1/s1",
            sha256="1" * 64,
            size=10,
            modified_at=timezone.now(),
        )
        SaveVersion.objects.create(
            game=g2,
            relative_path="memcards/ps2.ps2/BASLUS-99999Save2/s2",
            sha256="2" * 64,
            size=10,
            modified_at=timezone.now(),
        )
        res = reprocess_serial_games()
        self.assertEqual(res, {"renamed": 1, "merged": 1})
        merged = Game.objects.get(platform="PS2")
        self.assertEqual(merged.name, "Custom PS2 Classic")
        self.assertEqual(merged.versions.count(), 2)

    def test_rename_and_merge_games_persist_aliases_across_rescans(self):
        p1 = self.tmp_root / "file/gpSP/Pokemon - Fire Red (BR).srm"
        p2 = self.tmp_root / "file/gpSP/Pokemon - FireRed Version (USA).srm"
        p1.parent.mkdir(parents=True, exist_ok=True)
        p1.write_bytes(b"FIRE-RED-BR")
        p2.write_bytes(b"FIRERED-USA")
        scan_saves()
        self.assertEqual(Game.objects.count(), 2)

        g_br = Game.objects.get(name="Pokemon - Fire Red")
        g_usa = Game.objects.get(name="Pokemon - FireRed Version")

        # Merge g_br into g_usa via view
        resp_merge = self.client.post(
            reverse("saves:game_merge", args=[g_br.pk]),
            {"target_game_id": g_usa.pk},
        )
        self.assertEqual(resp_merge.status_code, 302)
        self.assertEqual(Game.objects.count(), 1)
        self.assertEqual(g_usa.versions.count(), 2)

        # Rename merged game
        resp_ren = self.client.post(
            reverse("saves:game_rename", args=[g_usa.pk]),
            {"name": "Pokemon FireRed"},
        )
        self.assertEqual(resp_ren.status_code, 302)
        g_usa.refresh_from_db()
        self.assertEqual(g_usa.name, "Pokemon FireRed")

        # New save under old BR filename must route to the same merged/renamed Game via GameAlias
        p1.write_bytes(b"FIRE-RED-BR-UPDATED")
        os.utime(p1, (1700005000, 1700005000))
        scan_saves()
        self.assertEqual(Game.objects.count(), 1)
        self.assertEqual(g_usa.versions.count(), 3)

    def test_platform_aware_cover_ranking_picker_and_manual_upload(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        from saves.services.covers import apply_cover_from_url, rank_sgdb_results

        # 1993 GB release vs 2019 Switch remake
        raw_results = [
            {
                "id": 2019,
                "name": "The Legend of Zelda: Link's Awakening",
                "release_date": 1568937600,  # 2019
                "verified": True,
            },
            {
                "id": 1993,
                "name": "The Legend of Zelda: Link's Awakening",
                "release_date": 739324800,  # 1993
                "verified": True,
            },
        ]
        gb_ranked = rank_sgdb_results(
            raw_results, "The Legend of Zelda: Link's Awakening", "GB / GBC"
        )
        sw_ranked = rank_sgdb_results(
            raw_results, "The Legend of Zelda: Link's Awakening", "Nintendo Switch"
        )
        self.assertEqual(gb_ranked[0]["id"], 1993)
        self.assertEqual(sw_ranked[0]["id"], 2019)

        game = Game.objects.create(
            name="Link's Awakening",
            canonical_key="links-awakening",
            platform="GB / GBC",
        )

        # SSRF protection on apply_cover_from_url
        with self.assertRaises(ValueError):
            apply_cover_from_url(game, "http://127.0.0.1:8080/internal.png")

        # Manual upload via view
        png_data = self._make_png_bytes()
        upload = SimpleUploadedFile("cover.png", png_data, content_type="image/png")
        resp_up = self.client.post(
            reverse("saves:game_cover_upload", args=[game.pk]),
            {"cover": upload},
        )
        self.assertEqual(resp_up.status_code, 302)
        game.refresh_from_db()
        self.assertTrue(bool(game.cover))
        self.assertEqual(game.cover_source_id, "manual-upload")

        # Interactive search + select endpoints
        with override_settings(STEAMGRIDDB_API_KEY="test-key"):
            with patch(
                "saves.views.search_cover_candidates",
                return_value=[
                    {
                        "sgdb_game_id": "1993",
                        "sgdb_game_name": "Link's Awakening",
                        "release_year": 1993,
                        "url": "https://cdn2.steamgriddb.com/grid/sample.png",
                        "thumb": "https://cdn2.steamgriddb.com/thumb/sample.png",
                    }
                ],
            ):
                sr = self.client.get(
                    reverse("saves:game_cover_search", args=[game.pk]), {"q": "Zelda"}
                )
                self.assertEqual(sr.status_code, 200)
                self.assertEqual(len(sr.json()["candidates"]), 1)

            class DummyImgResp:
                content = png_data

                def raise_for_status(self):
                    return None

            with patch("saves.services.covers.requests.get", return_value=DummyImgResp()):
                sel = self.client.post(
                    reverse("saves:game_cover_select", args=[game.pk]),
                    {
                        "image_url": "https://cdn2.steamgriddb.com/grid/sample.png",
                        "sgdb_game_id": "1993",
                    },
                )
                self.assertEqual(sel.status_code, 302)
                game.refresh_from_db()
                self.assertEqual(game.cover_source_id, "1993")

    def test_configurable_ignore_rules_and_cleanup_action(self):
        from saves.models import IgnoreRule

        f_keep = self.tmp_root / "retroarch/saves/Snes9x/Super Mario World (USA).srm"
        f_junk = self.tmp_root / "retroarch/saves/Snes9x/Super Mario World (USA).bsv"
        f_keep.parent.mkdir(parents=True, exist_ok=True)
        f_keep.write_bytes(b"REAL-SAVE")
        f_junk.write_bytes(b"MOVIE-REPLAY")
        scan_saves()
        self.assertEqual(SaveVersion.objects.count(), 2)

        # Add ignore rule via UI; the next scan now performs cleanup automatically.
        self.client.post(
            reverse("saves:ignore_rule_add"),
            {"pattern": ".bsv", "notes": "Replays RetroArch"},
        )
        self.assertTrue(IgnoreRule.objects.filter(pattern=".bsv", enabled=True).exists())

        scan_saves(full=True)
        self.assertEqual(SaveVersion.objects.count(), 1)
        self.assertFalse(SaveVersion.objects.filter(relative_path__endswith=".bsv").exists())

        # Further scans must not re-index ignored files.
        scan_saves(full=True)
        self.assertEqual(SaveVersion.objects.count(), 1)

    def test_cleanup_removes_previously_indexed_pc_shader_cache(self):
        game = Game.objects.create(
            name="Lego Harry Potter Years 5-7",
            canonical_key="lego-harry-potter-years-5-7",
            platform="PC",
        )
        rel = "pc/Lego Harry Potter Years 5-7/CachedShaders/engineHash.dat"
        cache_file = self.tmp_root / rel
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        cache_file.write_bytes(b"cache")
        SaveVersion.objects.create(
            game=game,
            relative_path=rel,
            sha256="a" * 64,
            size=8,
            modified_at=timezone.now(),
            kind=SaveVersion.Kind.PC,
        )
        TrackedFile.objects.create(
            relative_path=rel,
            size=8,
            mtime_ns=1,
            last_sha256="a" * 64,
        )

        import zipfile

        real_save_rel = "pc/Lego Harry Potter Years 5-7/Lego_17-12-2026_10-00-00.zip"
        real_save_file = self.tmp_root / real_save_rel
        real_save_file.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(real_save_file, "w") as archive:
            archive.writestr("savegame.sav", b"REAL-SAVE")
        scan = scan_saves()

        self.assertEqual(scan.status, ScanRun.Status.OK)
        self.assertFalse(SaveVersion.objects.filter(relative_path=rel).exists())
        self.assertFalse(TrackedFile.objects.filter(relative_path=rel).exists())
        self.assertTrue(SaveVersion.objects.filter(relative_path=real_save_rel).exists())
        self.assertTrue(Game.objects.filter(pk=game.pk).exists())

    def test_save_state_screenshot_archived_served_and_protected_from_gc(self):
        from saves.services.retention import gc_orphan_snapshots

        state_file = self.tmp_root / "retroarch/states/Snes9x/Super Mario World (USA).state1"
        shot_file = self.tmp_root / "retroarch/states/Snes9x/Super Mario World (USA).state1.png"
        state_file.parent.mkdir(parents=True, exist_ok=True)
        png_bytes = self._make_png_bytes()
        state_file.write_bytes(b"STATE-DATA")
        shot_file.write_bytes(png_bytes)

        scan_saves()
        sv = SaveVersion.objects.get()
        self.assertTrue(bool(sv.screenshot_path))

        # Even if live screenshot is deleted, archived screenshot is served and kept by GC
        shot_file.unlink()
        gc_rep = gc_orphan_snapshots(dry_run=False)
        self.assertEqual(gc_rep.blobs_deleted, 0)

        shot_resp = self.client.get(reverse("saves:version_screenshot", args=[sv.pk]))
        self.assertEqual(shot_resp.status_code, 200)
        self.assertEqual(shot_resp["Content-Type"], "image/png")
        self.assertEqual(b"".join(shot_resp.streaming_content), png_bytes)

        detail = self.client.get(reverse("saves:game_detail", args=[sv.game_id]))
        self.assertContains(detail, reverse("saves:version_screenshot", args=[sv.pk]))


class ConflictsRestoreAndBatchZipTests(TestCase):
    def setUp(self):
        import shutil
        import tempfile

        self.tmp_root = Path(tempfile.mkdtemp(prefix="memcard-s3-saves-"))
        self.tmp_archive = Path(tempfile.mkdtemp(prefix="memcard-s3-arch-"))
        self.tmp_lock = Path(tempfile.mkdtemp(prefix="memcard-s3-lock-")) / ".scan.lock"
        self.tmp_log = Path(tempfile.mkdtemp(prefix="memcard-s3-log-")) / "webdav.log"
        self.addCleanup(lambda: shutil.rmtree(self.tmp_root, ignore_errors=True))
        self.addCleanup(lambda: shutil.rmtree(self.tmp_archive, ignore_errors=True))
        self.addCleanup(lambda: shutil.rmtree(self.tmp_lock.parent, ignore_errors=True))
        self.addCleanup(lambda: shutil.rmtree(self.tmp_log.parent, ignore_errors=True))

        self._override = override_settings(
            SAVES_ROOT=self.tmp_root,
            SNAPSHOT_ARCHIVE_DIR=self.tmp_archive,
            SCAN_LOCK_FILE=self.tmp_lock,
            ALLOW_RESTORE=True,
            CONFLICT_WINDOW_MINUTES=30,
            SCAN_ASYNC_ENABLED=False,
        )
        self._override.enable()
        self.addCleanup(self._override.disable)

        User = get_user_model()
        self.user = User.objects.create_user(username="player3", password="secret-password")
        self.client = Client()
        self.client.force_login(self.user)

    def test_webdav_access_log_detects_devices_and_triggers_two_hashes_conflict(self):
        rel = "retroarch/saves/Snes9x/Chrono Trigger (USA).srm"
        target = self.tmp_root / rel
        target.parent.mkdir(parents=True, exist_ok=True)

        # First write from user 'pc' (Combined Log Format)
        self.tmp_log.write_text(
            "192.168.0.12 - pc [13/Dec/2026:12:00:00 -0300] "
            '"PUT /retroarch/saves/Snes9x/Chrono%20Trigger%20(USA).srm HTTP/1.1" 201 0 "-" "RetroArch"\n',
            encoding="utf-8",
        )
        target.write_bytes(b"PC-SAVE-V1")
        os.utime(target, (1700000000, 1700000000))

        with override_settings(
            WEBDAV_ACCESS_LOG=str(self.tmp_log),
            WEBDAV_USER="memcard",
            WEBDAV_IP_DEVICE_MAP="192.168.0.25=rg35xx",
        ):
            scan_saves()
            v1 = SaveVersion.objects.get()
            self.assertEqual(v1.device.name, "pc")

            # Second write 2 minutes later from IP mapped to 'rg35xx' (JSON log line)
            with self.tmp_log.open("a", encoding="utf-8") as fh:
                fh.write(
                    '{"method":"PUT","uri":"/retroarch/saves/Snes9x/Chrono%20Trigger%20(USA).srm",'
                    '"remote_user":"memcard","remote_ip":"192.168.0.25","status":204}\n'
                )
            target.write_bytes(b"RG35XX-SAVE-V2-LONGER")
            os.utime(target, (1700000120, 1700000120))
            run2 = scan_saves()

        self.assertEqual(run2.conflicts_opened, 1)
        conflict = Conflict.objects.get()
        self.assertEqual(conflict.reason, Conflict.Reason.TWO_HASHES)
        devices = set(conflict.versions.values_list("device__name", flat=True))
        self.assertEqual(devices, {"pc", "rg35xx"})

    def test_restore_deleted_copy_directly_from_game_detail(self):
        active_rel = "retroarch/saves/Snes9x/Super Mario World (USA).srm"
        deleted_rel = "retroarch/deleted/saves/Snes9x/Super Mario World (USA).srm"
        (self.tmp_root / active_rel).parent.mkdir(parents=True, exist_ok=True)
        (self.tmp_root / deleted_rel).parent.mkdir(parents=True, exist_ok=True)
        (self.tmp_root / active_rel).write_bytes(b"ACTIVE-BYTES")
        (self.tmp_root / deleted_rel).write_bytes(b"DELETED-GOOD-BYTES")
        scan_saves()

        game = Game.objects.get()
        del_ver = SaveVersion.objects.get(is_deleted_copy=True)

        detail = self.client.get(reverse("saves:game_detail", args=[game.pk]))
        self.assertContains(detail, reverse("saves:version_restore", args=[del_ver.pk]))

        resp = self.client.post(reverse("saves:version_restore", args=[del_ver.pk]))
        self.assertEqual(resp.status_code, 302)
        self.assertEqual((self.tmp_root / active_rel).read_bytes(), b"DELETED-GOOD-BYTES")

    def test_conflict_detail_deltas_bundle_zip_and_sync_conflict_cleanup(self):
        import io
        import zipfile

        active_rel = "file/gpSP/Metroid Fusion (USA).srm"
        sc_rel = "file/gpSP/Metroid Fusion (USA).sync-conflict-20261213-120000-ABCDEFG.srm"
        active_path = self.tmp_root / active_rel
        sc_path = self.tmp_root / sc_rel
        active_path.parent.mkdir(parents=True, exist_ok=True)
        active_path.write_bytes(b"A" * 100)
        os.utime(active_path, (1700000600, 1700000600))
        sc_path.write_bytes(b"B" * 356)
        os.utime(sc_path, (1700000000, 1700000000))
        scan_saves()

        conflict = Conflict.objects.get()
        page = self.client.get(reverse("saves:conflict_detail", args=[conflict.pk]))
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Ativo no disco agora")
        self.assertContains(page, "+256 B")
        self.assertContains(page, "-10min")
        self.assertContains(page, 'name="cleanup_sync_conflicts"')

        # Download all candidates bundle
        bundle_resp = self.client.get(reverse("saves:conflict_download_bundle", args=[conflict.pk]))
        self.assertEqual(bundle_resp.status_code, 200)
        zbytes = b"".join(bundle_resp.streaming_content)
        with zipfile.ZipFile(io.BytesIO(zbytes), "r") as zf:
            names = zf.namelist()
            self.assertIn("LEIAME.txt", names)
            self.assertEqual(len(names), 3)  # 2 candidates + LEIAME.txt

        # Resolve choosing sync-conflict version AND cleaning .sync-conflict-* file
        sc_ver = SaveVersion.objects.get(relative_path=sc_rel)
        res = self.client.post(
            reverse("saves:conflict_resolve", args=[conflict.pk]),
            {
                "chosen_version_id": sc_ver.pk,
                "action": "restore",
                "cleanup_sync_conflicts": "1",
                "confirm_text": "CONFIRMAR",
            },
        )
        self.assertEqual(res.status_code, 302)
        self.assertFalse(sc_path.exists())
        self.assertEqual(active_path.read_bytes(), b"B" * 356)
        # Historical snapshot of the cleaned .sync-conflict-* remains downloadable
        dl = self.client.get(reverse("saves:version_download", args=[sc_ver.pk]))
        self.assertEqual(dl.status_code, 200)
        self.assertEqual(b"".join(dl.streaming_content), b"B" * 356)

    def test_manual_save_upload_and_batch_zip_exports(self):
        import io
        import json
        import zipfile

        from django.core.files.uploadedfile import SimpleUploadedFile

        snes_rel = "retroarch/saves/Snes9x/Star Fox (USA).srm"
        gba_rel = "retroarch/saves/gpSP/Golden Sun (USA).srm"
        for rel, content in ((snes_rel, b"STARFOX-OLD"), (gba_rel, b"GOLDENSUN-V1")):
            p = self.tmp_root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(content)
        scan_saves()

        star_fox = Game.objects.get(name="Star Fox")
        page = self.client.get(reverse("saves:game_detail", args=[star_fox.pk]))
        selected = f"{star_fox.versions.get().sha256}:{snes_rel}"
        self.assertContains(page, f'value="{selected}"')
        upload = SimpleUploadedFile("Star Fox.srm", b"STARFOX-UPLOADED-NEW")
        up_resp = self.client.post(
            reverse("saves:game_upload_save", args=[star_fox.pk]),
            {"versioned_target": selected, "save_file": upload},
        )
        self.assertEqual(up_resp.status_code, 302)
        self.assertEqual((self.tmp_root / snes_rel).read_bytes(), b"STARFOX-UPLOADED-NEW")
        self.assertEqual(star_fox.versions.count(), 2)

        stale = self.client.post(
            reverse("saves:game_upload_save", args=[star_fox.pk]),
            {"versioned_target": selected, "save_file": SimpleUploadedFile("slot.srm", b"STALE-EDIT" * 32)},
            follow=True,
        )
        self.assertContains(stale, "O save mudou")
        self.assertEqual((self.tmp_root / snes_rel).read_bytes(), b"STARFOX-UPLOADED-NEW")

        # Per-game ZIP export (latest save)
        g_zip = self.client.get(reverse("saves:game_download_zip", args=[star_fox.pk]))
        self.assertEqual(g_zip.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(b"".join(g_zip.streaming_content)), "r") as zf:
            self.assertEqual(zf.read(snes_rel), b"STARFOX-UPLOADED-NEW")
            manifest = json.loads(zf.read("memcard-manifest.json").decode("utf-8"))
            self.assertEqual(manifest["files_count"], 1)

        # Platform ZIP export (SNES only)
        p_zip = self.client.get(reverse("saves:export_saves_zip"), {"platform": "SNES"})
        self.assertEqual(p_zip.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(b"".join(p_zip.streaming_content)), "r") as zf:
            self.assertIn(snes_rel, zf.namelist())
            self.assertNotIn(gba_rel, zf.namelist())

        # Full backup ZIP export (all platforms)
        all_zip = self.client.get(reverse("saves:export_saves_zip"))
        self.assertEqual(all_zip.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(b"".join(all_zip.streaming_content)), "r") as zf:
            self.assertIn(snes_rel, zf.namelist())
            self.assertIn(gba_rel, zf.namelist())


class UxDevicesStorageAndDiagnosticsTests(TestCase):
    def setUp(self):
        import shutil
        import tempfile

        self.tmp_root = Path(tempfile.mkdtemp(prefix="memcard-s4-saves-"))
        self.tmp_archive = Path(tempfile.mkdtemp(prefix="memcard-s4-arch-"))
        self.tmp_media = Path(tempfile.mkdtemp(prefix="memcard-s4-media-"))
        self.tmp_lock = Path(tempfile.mkdtemp(prefix="memcard-s4-lock-")) / ".scan.lock"
        self.addCleanup(lambda: shutil.rmtree(self.tmp_root, ignore_errors=True))
        self.addCleanup(lambda: shutil.rmtree(self.tmp_archive, ignore_errors=True))
        self.addCleanup(lambda: shutil.rmtree(self.tmp_media, ignore_errors=True))
        self.addCleanup(lambda: shutil.rmtree(self.tmp_lock.parent, ignore_errors=True))

        self._override = override_settings(
            SAVES_ROOT=self.tmp_root,
            SNAPSHOT_ARCHIVE_DIR=self.tmp_archive,
            MEDIA_ROOT=self.tmp_media,
            SCAN_LOCK_FILE=self.tmp_lock,
            SCAN_ASYNC_ENABLED=False,
        )
        self._override.enable()
        self.addCleanup(self._override.disable)

        User = get_user_model()
        self.user = User.objects.create_user(username="uxuser", password="secret-password")
        self.client = Client()
        self.client.force_login(self.user)

    def test_dashboard_pagination_and_device_kind_filters(self):
        dev_pc, _ = Device.objects.get_or_create(name="pc")
        dev_sw, _ = Device.objects.get_or_create(name="switch")
        now = timezone.now()

        for i in range(26):
            g = Game.objects.create(
                name=f"Game {i:02d}",
                canonical_key=f"game-{i:02d}",
                platform="SNES" if i < 20 else "Nintendo Switch",
            )
            SaveVersion.objects.create(
                game=g,
                device=dev_pc if i < 20 else dev_sw,
                relative_path=f"retroarch/saves/Snes9x/Game_{i:02d}.srm",
                sha256=f"{i:064x}",
                size=512,
                modified_at=now,
                kind=SaveVersion.Kind.SRM if i < 20 else SaveVersion.Kind.JKSV,
            )

        p1 = self.client.get(reverse("saves:dashboard"))
        self.assertEqual(p1.status_code, 200)
        self.assertContains(p1, "Página 1 de 2")
        self.assertContains(p1, '<meta name="color-scheme" content="dark light">')
        self.assertNotContains(p1, 'id="btn-theme-toggle"')

        p2 = self.client.get(reverse("saves:dashboard"), {"page": "2"})
        self.assertEqual(p2.status_code, 200)
        self.assertContains(p2, "Página 2 de 2")

        # Filter by device + kind
        filtered = self.client.get(
            reverse("saves:dashboard"),
            {"device": str(dev_sw.pk), "kind": SaveVersion.Kind.JKSV},
        )
        self.assertEqual(filtered.status_code, 200)
        self.assertContains(filtered, "Game 25")
        self.assertNotContains(filtered, "Game 00")

    def test_game_detail_pagination(self):
        game = Game.objects.create(
            name="Super Mario World",
            canonical_key="super-mario-world",
            platform="SNES",
        )
        now = timezone.now()
        for i in range(35):
            SaveVersion.objects.create(
                game=game,
                relative_path="retroarch/saves/Snes9x/SMW.srm",
                sha256=f"{i:064x}",
                size=1024,
                modified_at=now,
            )

        r1 = self.client.get(reverse("saves:game_detail", args=[game.pk]))
        self.assertContains(r1, "Página 1 de 2")
        r2 = self.client.get(reverse("saves:game_detail", args=[game.pk]), {"page": "2"})
        self.assertContains(r2, "Página 2 de 2")

    def test_device_management_crud_views(self):
        r_create = self.client.post(
            reverse("saves:device_create"),
            {"name": "steam-deck", "notes": "Arch / SteamOS"},
        )
        self.assertEqual(r_create.status_code, 302)
        dev = Device.objects.get(name="steam-deck")
        self.assertEqual(dev.notes, "Arch / SteamOS")

        r_upd = self.client.post(
            reverse("saves:device_update", args=[dev.pk]),
            {"name": "steam-deck-oled", "notes": "Atualizado"},
        )
        self.assertEqual(r_upd.status_code, 302)
        dev.refresh_from_db()
        self.assertEqual(dev.name, "steam-deck-oled")
        self.assertEqual(dev.notes, "Atualizado")

        page = self.client.get(reverse("saves:device_list"))
        self.assertContains(page, "steam-deck-oled")

        r_del = self.client.post(reverse("saves:device_delete", args=[dev.pk]))
        self.assertEqual(r_del.status_code, 302)
        self.assertFalse(Device.objects.filter(pk=dev.pk).exists())

    def test_storage_dashboard_dry_run_and_apply_prune(self):
        from saves.models import AuditEvent

        rel = "retroarch/states/Snes9x/Star Fox (USA).state"
        for i in range(4):
            p = self.tmp_root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(f"STATE-VERSION-{i}".encode())
            os.utime(p, (1700000000 + i * 3600, 1700000000 + i * 3600))
            scan_saves()

        dash = self.client.get(reverse("saves:storage_dashboard"))
        self.assertEqual(dash.status_code, 200)
        self.assertContains(dash, "Star Fox")
        self.assertContains(dash, "Verificação automática desativada")

        # Dry run shows preview without pruning
        dry = self.client.post(
            reverse("saves:storage_prune"),
            {"keep_saves": "5", "keep_states": "2", "gc_orphans": "1", "mode": "dry_run"},
        )
        self.assertEqual(dry.status_code, 200)
        self.assertContains(dry, "Resultado da simulação")
        self.assertContains(dry, "Prévia detalhada dos arquivos")
        self.assertEqual(SaveVersion.objects.filter(pruned_at__isnull=True).count(), 4)
        preview = dry.context["prune_preview"]
        self.assertEqual(preview.candidates_total, 2)
        self.assertTrue(all(item["path"] and item["reason"] for item in preview.candidates))

        unconfirmed = self.client.post(
            reverse("saves:storage_prune"),
            {"keep_saves": "5", "keep_states": "2", "gc_orphans": "1", "mode": "apply"},
        )
        self.assertEqual(unconfirmed.status_code, 302)
        self.assertEqual(SaveVersion.objects.filter(pruned_at__isnull=True).count(), 4)

        # Apply actually prunes down to 2
        apply_resp = self.client.post(
            reverse("saves:storage_prune"),
            {
                "keep_saves": "5",
                "keep_states": "2",
                "gc_orphans": "1",
                "mode": "apply",
                "confirm_destructive": "1",
            },
        )
        self.assertEqual(apply_resp.status_code, 302)
        self.assertEqual(SaveVersion.objects.filter(pruned_at__isnull=True).count(), 2)
        self.assertTrue(
            AuditEvent.objects.filter(
                action=AuditEvent.Action.STORAGE_MAINTENANCE,
                target="retention_gc",
            ).exists()
        )

    def test_connect_active_diagnostics_and_create_folders(self):
        # Create missing provider folders
        resp_mk = self.client.post(reverse("saves:connect_create_folders"))
        self.assertEqual(resp_mk.status_code, 302)
        for folder in ("retroarch", "jksv", "pc", "standalone"):
            self.assertTrue((self.tmp_root / folder).is_dir())

        class DummyPropfindResp:
            def __init__(self, status_code: int):
                self.status_code = status_code

        with patch("saves.views.requests.request", return_value=DummyPropfindResp(207)):
            ok_resp = self.client.post(
                reverse("saves:connect_test_webdav"),
                {
                    "origin": "http://192.168.0.10:8080",
                    "username": "memcard",
                    "password": "secret",
                    "folder": "retroarch",
                },
            )
            self.assertEqual(ok_resp.status_code, 200)
            self.assertTrue(ok_resp.json()["ok"])
            self.assertEqual(ok_resp.json()["status_code"], 207)

        with patch("saves.views.requests.request", return_value=DummyPropfindResp(401)):
            bad_resp = self.client.post(
                reverse("saves:connect_test_webdav"),
                {"origin": "http://192.168.0.10:8080", "folder": "jksv"},
            )
            self.assertEqual(bad_resp.status_code, 200)
            self.assertFalse(bad_resp.json()["ok"])
            self.assertEqual(bad_resp.json()["status_code"], 401)


class SecurityNotificationsAndOpsTests(TestCase):
    def setUp(self):
        from django.core.cache import cache

        cache.clear()
        User = get_user_model()
        self.user = User.objects.create_user(username="secuser", password="secret-password")
        self.client = Client()

    def test_secret_key_production_validation(self):
        from config.settings import (
            DEFAULT_DEV_SECRET_KEY,
            validate_production_secret_key,
        )
        from django.core.exceptions import ImproperlyConfigured

        # Insecure keys rejected when DEBUG=False
        for bad in ("", DEFAULT_DEV_SECRET_KEY, "django-insecure-abc", "short"):
            with self.assertRaises(ImproperlyConfigured):
                validate_production_secret_key(bad, debug=False)

        # Allowed in DEBUG=True or strong key in production
        validate_production_secret_key(DEFAULT_DEV_SECRET_KEY, debug=True)
        validate_production_secret_key("prod-key-super-strong-0123456789", debug=False)

    def test_rate_limit_middleware_protects_login_and_reveal(self):
        from django.core.cache import cache

        cache.clear()
        with override_settings(
            RATE_LIMIT_ENABLED=True,
            LOGIN_RATE_LIMIT_MAX=2,
            LOGIN_RATE_LIMIT_WINDOW=60,
            SENSITIVE_RATE_LIMIT_MAX=2,
            SENSITIVE_RATE_LIMIT_WINDOW=60,
        ):
            login_url = reverse("login")
            r1 = self.client.post(login_url, {"username": "secuser", "password": "wrong"})
            r2 = self.client.post(login_url, {"username": "secuser", "password": "wrong"})
            r3 = self.client.post(login_url, {"username": "secuser", "password": "wrong"})
            self.assertEqual(r1.status_code, 200)
            self.assertEqual(r2.status_code, 200)
            self.assertEqual(r3.status_code, 429)
            self.assertIn("Retry-After", r3)

            # Reveal password rate limit returns JSON 429
            cache.clear()
            self.client.force_login(self.user)
            rev_url = reverse("saves:connect_reveal_password")
            self.assertEqual(self.client.post(rev_url).status_code, 200)
            self.assertEqual(self.client.post(rev_url).status_code, 200)
            rev3 = self.client.post(rev_url)
            self.assertEqual(rev3.status_code, 429)
            self.assertEqual(rev3.json()["status"], "rate_limited")

    def test_multi_provider_notifications_scan_error_and_low_disk_alerts(self):
        from collections import namedtuple

        from saves.services.notifications import (
            check_low_disk_alert,
            notify_scan_error,
            send_notification,
        )

        class DummyResp:
            def raise_for_status(self):
                return None

        with override_settings(
            TELEGRAM_BOT_TOKEN="",
            TELEGRAM_CHAT_ID="",
            DISCORD_WEBHOOK_URL="https://discord.com/api/webhooks/1/abc",
            NTFY_URL="https://ntfy.sh/memcard-test",
            NTFY_TOKEN="tk_secret",
            DISK_LOW_FREE_GB=5.0,
            DISK_ALERT_COOLDOWN_HOURS=24,
            SCAN_ERROR_COOLDOWN_MINUTES=60,
        ):
            with patch(
                "saves.services.notifications.requests.post", return_value=DummyResp()
            ) as m_post:
                self.assertTrue(send_notification("Teste multi-canal", title="MemCard"))
                self.assertEqual(m_post.call_count, 2)  # Discord + ntfy

                # Test notification view
                self.client.force_login(self.user)
                resp = self.client.post(reverse("saves:test_notification"))
                self.assertEqual(resp.status_code, 302)

                # Scan error alert respects cooldown
                err_run = ScanRun.objects.create(
                    status=ScanRun.Status.ERROR,
                    error_message="Disk mount error",
                )
                self.assertTrue(notify_scan_error(err_run))
                self.assertFalse(notify_scan_error(err_run))  # cooldown

                # Low disk alert triggers once and respects cooldown
                DiskUsage = namedtuple("DiskUsage", ["total", "used", "free"])
                low_du = DiskUsage(
                    total=100 * 1024**3,
                    used=99 * 1024**3,
                    free=1 * 1024**3,
                )
                with patch("saves.services.notifications.shutil.disk_usage", return_value=low_du):
                    self.assertTrue(check_low_disk_alert())
                    self.assertFalse(check_low_disk_alert())  # cooldown
                    self.assertTrue(check_low_disk_alert(force=True))

    def test_runtime_settings_ui_overrides_env_and_hides_secrets(self):
        from saves.models import AppSetting
        from saves.services.runtime_settings import get_setting

        self.client.force_login(self.user)
        url = reverse("saves:settings_hub")

        page = self.client.get(url)
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "<h1 class=\"page-title\">Configurações</h1>")

        # Save overrides via UI (including a secret token, int, float, list, and bool)
        resp = self.client.post(
            url,
            {
                "setting_CONFLICT_WINDOW_MINUTES": "45",
                "setting_RETENTION_KEEP_SAVES": "30",
                "setting_RETENTION_KEEP_STATES": "8",
                "setting_RETENTION_KEEP_OTHER": "15",
                "setting_STALE_SYNC_DAYS": "14",
                "setting_STALE_SYNC_COOLDOWN_HOURS": "24",
                "setting_DISK_LOW_FREE_GB": "3.5",
                "setting_DISK_ALERT_COOLDOWN_HOURS": "24",
                "setting_SCAN_ERROR_COOLDOWN_MINUTES": "60",
                "setting_LOGIN_RATE_LIMIT_MAX": "10",
                "setting_LOGIN_RATE_LIMIT_WINDOW": "300",
                "setting_EXTRA_IGNORED_PATTERNS": ".bsv, *.bak",
                "setting_SCAN_WEBHOOK_TOKEN": "ui-super-secret-webhook-token",
                "setting_SCAN_ASYNC_ENABLED": "1",
                "setting_RATE_LIMIT_ENABLED": "1",
            },
        )
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(get_setting("CONFLICT_WINDOW_MINUTES"), 45)
        self.assertEqual(get_setting("RETENTION_KEEP_SAVES"), 30)
        self.assertEqual(get_setting("DISK_LOW_FREE_GB"), 3.5)
        self.assertEqual(get_setting("EXTRA_IGNORED_PATTERNS"), [".bsv", "*.bak"])
        self.assertEqual(get_setting("SCAN_WEBHOOK_TOKEN"), "ui-super-secret-webhook-token")

        # Secret must NEVER be echoed back in GET HTML
        page_after = self.client.get(url)
        self.assertNotContains(page_after, "ui-super-secret-webhook-token")
        self.assertContains(page_after, "Personalizado")

        # Webhook API immediately honors the UI-configured token
        with patch("saves.views.enqueue_scan", return_value=(True, "ok")):
            wh = self.client.post(
                reverse("saves:api_trigger_scan"),
                HTTP_AUTHORIZATION="Bearer ui-super-secret-webhook-token",
            )
            self.assertEqual(wh.status_code, 202)

        # Clear secret checkbox empties it
        self.client.post(url, {"clear_SCAN_WEBHOOK_TOKEN": "1"})
        self.assertEqual(get_setting("SCAN_WEBHOOK_TOKEN"), "")

        # Reset all removes all AppSetting overrides
        self.client.post(url, {"action": "reset_all"})
        self.assertEqual(AppSetting.objects.count(), 0)
        self.assertEqual(get_setting("CONFLICT_WINDOW_MINUTES"), 30)


class SwitchAgentCycle2Tests(TestCase):
    """Cobre todos os 10 itens da Seção 1 de melhorias.md (Steam Cloud & switch-pc-sync)."""

    def setUp(self):
        import tempfile

        self.tmp_root = Path(tempfile.mkdtemp(prefix="memcard-c2-saves-"))
        self.tmp_data = Path(tempfile.mkdtemp(prefix="memcard-c2-data-"))
        (self.tmp_root / "jksv").mkdir(parents=True, exist_ok=True)
        User = get_user_model()
        self.user = User.objects.create_superuser(
            username="c2admin", email="c2@example.com", password="password123"
        )
        self.client.login(username="c2admin", password="password123")
        self.override = override_settings(
            SAVES_ROOT=self.tmp_root,
            DATA_DIR=self.tmp_data,
            SNAPSHOT_ARCHIVE_DIR=self.tmp_data / "snapshots",
            SCAN_LOCK_FILE=self.tmp_data / ".scan.lock",
            WEBDAV_USER="memcard",
            WEBDAV_PASS="secret123",
        )
        self.override.enable()

    def tearDown(self):
        import shutil

        self.override.disable()
        shutil.rmtree(self.tmp_root, ignore_errors=True)
        shutil.rmtree(self.tmp_data, ignore_errors=True)

    def _load_agent(self):
        import importlib.util
        import sys

        repo_root = Path(__file__).resolve().parents[2]
        script_path = repo_root / "scripts" / "switch-pc-sync.py"
        spec = importlib.util.spec_from_file_location("switch_pc_sync_c2", script_path)
        mod = importlib.util.module_from_spec(spec)
        assert spec and spec.loader
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
        return mod

    def test_single_source_of_truth_parity(self):
        repo_root = Path(__file__).resolve().parents[2]
        canonical = repo_root / "panel" / "saves" / "client_scripts" / "switch_pc_sync.py"
        script_link = repo_root / "scripts" / "switch-pc-sync.py"
        self.assertTrue(canonical.is_file())
        self.assertTrue(script_link.exists())
        self.assertEqual(canonical.read_bytes(), script_link.read_bytes())
        self.assertEqual(script_link.resolve(), canonical.resolve())

    def test_desktop_exec_quoting_freedesktop_spec_and_unwrap(self):
        import shutil as _shutil
        import subprocess

        mod = self._load_agent()
        desktop_dir = self.tmp_data / "apps"
        desktop_dir.mkdir(parents=True, exist_ok=True)
        game_dir = self.tmp_data / "LinksAwakeningRecomp" / "save"
        game_dir.mkdir(parents=True, exist_ok=True)

        desk = desktop_dir / "zelda-la.desktop"
        orig_content = (
            "[Desktop Entry]\n"
            "Type=Application\n"
            "Name=The Legend of Zelda Link's Awakening\n"
            "Exec=/opt/LinksAwakeningRecomp/LinksAwakeningRecomp\n"
        )
        desk.write_text(orig_content, encoding="utf-8")

        game_name = "The Legend of Zelda Link's Awakening"
        mapping = mod.GameMapping(
            name=game_name,
            jksv_folder=game_name,
            local_dir=game_dir,
        )
        fake_bin = self.tmp_data / "bin with space" / "memcard-switch-sync"
        reports = mod.install_desktop_wrappers(
            [mapping], desktop_dirs=(desktop_dir,), sync_bin=fake_bin
        )
        self.assertEqual(len(reports), 1)
        wrapped_text = desk.read_text(encoding="utf-8")
        # Must use double quotes, NOT POSIX single-quote escaping
        self.assertIn(f'--game "{game_name}" --wrap -- ', wrapped_text)
        self.assertNotIn("'\"'\"'", wrapped_text)

        # Validate with real desktop-file-validate if installed on host
        validator = _shutil.which("desktop-file-validate")
        if validator:
            proc = subprocess.run([validator, str(desk)], capture_output=True, text=True)
            self.assertEqual(
                proc.returncode, 0, f"desktop-file-validate failed: {proc.stdout} {proc.stderr}"
            )

        # Verify quote_desktop_exec_arg escapes special characters cleanly
        quoted_special = mod.quote_desktop_exec_arg('Game "HD" 100% $1')
        self.assertEqual(quoted_special, '"Game \\\\"HD\\\\" 100%% \\\\$1"')

        # Test --unwrap restores exact original content and deletes .memcard.bak
        bak = desktop_dir / "zelda-la.desktop.memcard.bak"
        self.assertTrue(bak.is_file())
        unwrapped = mod.unwrap_desktop_entries(desktop_dirs=(desktop_dir,))
        self.assertEqual(len(unwrapped), 1)
        self.assertFalse(bak.exists())
        self.assertEqual(desk.read_text(encoding="utf-8"), orig_content)

    def test_wrap_offline_resilience_and_notifications(self):
        import sys
        import types

        mod = self._load_agent()
        save_dir = self.tmp_data / "odyssey-save"
        save_dir.mkdir(parents=True, exist_ok=True)
        (save_dir / "File1.bin").write_bytes(b"LOCAL-SAVE")
        state_dir = self.tmp_data / "state"
        state_file = state_dir / "state.json"

        mapping = mod.GameMapping(
            name="Super Mario Odyssey",
            jksv_folder="Super Mario Odyssey",
            local_dir=save_dir,
        )
        config = mod.SyncConfig(
            remote="memcard-jksv:",
            state_dir=state_dir,
            pc_prefix="PC - ",
            games=(mapping,),
            notify_on_sync=True,
        )

        class OfflineBackend:
            def list_zips(self, jksv_folder: str):
                raise RuntimeError("connection refused")

        notifications: list[tuple[str, str, str, bool]] = []

        def fake_notify(title, body, *, urgency="normal", enabled=True):
            notifications.append((title, body, urgency, enabled))

        args = types.SimpleNamespace(
            force_pull=False,
            force_push=False,
            dry_run=False,
            ignore_running=True,
            profile=None,
            no_notify=False,
        )

        with patch.object(mod, "notify_desktop", side_effect=fake_notify):
            rc = mod._run_wrap_mode(
                target_games=[mapping],
                wrap_cmd=[sys.executable, "-c", "import sys; sys.exit(0)"],
                config=config,
                backend=OfflineBackend(),
                state_file=state_file,
                args=args,
                label=mapping.name,
            )

        # Even completely offline, game MUST launch and return exit code 0!
        self.assertEqual(rc, 0)
        bodies = [b for _, b, _, _ in notifications]
        self.assertTrue(any("Modo offline" in b and "save local" in b for b in bodies))
        self.assertTrue(any("Modo offline" in b and "salvo localmente" in b for b in bodies))

    def test_status_table_and_emulator_wrappers_and_launch_options(self):
        mod = self._load_agent()
        desktop_dir = self.tmp_data / "emu-apps"
        desktop_dir.mkdir(parents=True, exist_ok=True)
        eden_desk = desktop_dir / "eden.desktop"
        eden_desk.write_text(
            "[Desktop Entry]\nType=Application\nName=Eden\nExec=/usr/bin/eden %f\n",
            encoding="utf-8",
        )
        emu_root = mod.EmulatorSaveRoot(name="Eden", root_dir=self.tmp_data / "eden-saves")
        wrapped = mod.install_emulator_desktop_wrappers(
            (emu_root,),
            desktop_dirs=(desktop_dir,),
            sync_bin=Path("/usr/local/bin/memcard-switch-sync"),
        )
        self.assertEqual(len(wrapped), 1)
        self.assertIn(
            "--emulator Eden --wrap -- /usr/bin/eden %f",
            eden_desk.read_text(encoding="utf-8"),
        )

        # Launch options for Steam / Steam Deck / Lutris / Heroic
        opts = mod.format_launch_options("Super Mario Odyssey", is_appimage=True)
        self.assertIn("%command%", opts["steam"])
        self.assertIn("APPIMAGE_EXTRACT_AND_RUN=1", opts["steam_deck_appimage"])
        self.assertIn("--wrap --", opts["lutris_command_prefix"])
        self.assertIn("--wrap --", opts["heroic_wrapper_args"])

        # Status table
        g = mod.GameMapping(
            name="Super Mario Odyssey",
            jksv_folder="Super Mario Odyssey",
            local_dir=self.tmp_data / "smo",
        )
        cfg = mod.SyncConfig(
            remote="memcard-jksv:",
            state_dir=self.tmp_data / "st",
            pc_prefix="PC - ",
            games=(g,),
            jksv_profile="Daniel",
        )
        rows = mod.collect_status_rows(
            [(g, "manual")],
            config=cfg,
            state={"games": {g.slug: {"last_sync_at": "2026-12-14T10:00:00+00:00"}}},
            desktop_dirs=(desktop_dir,),
        )
        table = mod.render_status_table(rows)
        self.assertIn("Super Mario Odyssey", table)
        self.assertIn("Daniel", table)
        self.assertIn("2026-12-14 10:00:00", table)

    def test_local_lock_prevents_concurrent_access(self):
        mod = self._load_agent()
        lock_dir = self.tmp_data / "lock-state"
        with mod.acquire_local_lock(lock_dir, blocking=False):
            with self.assertRaises(mod.SyncLockBusyError):
                with mod.acquire_local_lock(lock_dir, blocking=False):
                    pass

    def test_local_save_watcher_inotify_and_mtime_fallback(self):
        mod = self._load_agent()
        gdir = self.tmp_data / "watch-game"
        gdir.mkdir(parents=True, exist_ok=True)
        g = mod.GameMapping(name="Metroid Dread", jksv_folder="Metroid Dread", local_dir=gdir)

        # inotify watcher (Linux)
        watcher = mod.LocalSaveWatcher([g], enable_inotify=True)
        try:
            (gdir / "save0.bin").write_bytes(b"NEW-SAVE")
            changed = watcher.wait_for_changes(0.2)
            self.assertIn(g.slug, changed)
        finally:
            watcher.close()

        # Fallback mtime watcher
        fb = mod.LocalSaveWatcher([g], enable_inotify=False)
        try:
            (gdir / "save1.bin").write_bytes(b"SECOND-SAVE")
            changed_fb = fb.wait_for_changes(0.01)
            self.assertIn(g.slug, changed_fb)
        finally:
            fb.close()

    def test_cross_platform_process_parsers(self):
        mod = self._load_agent()
        win_csv = (
            '"System Idle Process","0","Services","0","8 K"\n'
            '"OdysseyRecomp.exe","4120","Console","1","250,000 K"\n'
            '"python.exe","9999","Console","1","20,000 K"\n'
        )
        self.assertEqual(
            mod._parse_windows_tasklist_csv(win_csv, ["odysseyrecomp", "ryujinx"], my_pid=9999),
            ["odysseyrecomp"],
        )

        mac_ps = (
            "  501 Ryujinx /Applications/Ryujinx.app/Contents/MacOS/Ryujinx\n"
            "  502 python3 python3 /Users/u/.local/bin/memcard-switch-sync --game Odyssey --wrap -- Ryujinx\n"
        )
        self.assertEqual(
            mod._parse_posix_ps_output(mac_ps, ["ryujinx", "eden"], my_pid=1),
            ["ryujinx"],
        )

    def test_agent_endpoint_headers_meta_self_update_and_multi_client_telemetry(self):
        import hashlib
        import json
        import shutil

        from saves.services.providers import read_all_client_statuses, read_pc_sync_status

        mod = self._load_agent()

        # 1. Agent endpoint exposes version + SHA-256 headers and ?meta=1 JSON
        agent_url = reverse("saves:connect_switch_sync_agent")
        resp = self.client.get(agent_url)
        self.assertEqual(resp.status_code, 200)
        body = resp.content
        expected_sha = hashlib.sha256(body).hexdigest()
        self.assertEqual(resp["X-MemCard-Agent-Version"], mod.AGENT_VERSION)
        self.assertEqual(resp["X-MemCard-Agent-SHA256"], expected_sha)

        meta_resp = self.client.get(f"{agent_url}?meta=1")
        self.assertEqual(meta_resp.status_code, 200)
        meta = meta_resp.json()
        self.assertEqual(meta["version"], mod.AGENT_VERSION)
        self.assertEqual(meta["sha256"], expected_sha)

        # 2. self_update_agent verifies SHA-256 and replaces atomically
        fake_installed = self.tmp_data / "installed-agent.py"
        fake_installed.write_text("# old\nAGENT_VERSION = '1.0.0'\n", encoding="utf-8")
        new_src = b"#!/usr/bin/env python3\nAGENT_VERSION = '2.9.9'\n"
        new_sha = hashlib.sha256(new_src).hexdigest()

        class _FakeHTTPResp:
            def __init__(self, payload: bytes, sha: str, ver: str):
                self._payload = payload
                self.headers = {
                    "X-MemCard-Agent-Version": ver,
                    "X-MemCard-Agent-SHA256": sha,
                }

            def read(self):
                return self._payload

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        # Reject mismatched SHA-256
        with patch.object(
            mod.urllib.request,
            "urlopen",
            return_value=_FakeHTTPResp(new_src, "0" * 64, "2.9.9"),
        ):
            with self.assertRaises(RuntimeError):
                mod.self_update_agent(
                    "http://127.0.0.1:8000/connect/agent/switch-pc-sync.py",
                    target_path=fake_installed,
                )

        # Accept valid SHA-256
        with patch.object(
            mod.urllib.request,
            "urlopen",
            return_value=_FakeHTTPResp(new_src, new_sha, "2.9.9"),
        ):
            updated, msg = mod.self_update_agent(
                "http://127.0.0.1:8000/connect/agent/switch-pc-sync.py",
                target_path=fake_installed,
            )
            self.assertTrue(updated)
            self.assertIn("2.9.9", msg)
            self.assertEqual(fake_installed.read_bytes(), new_src)

        # 3. Multi-client telemetry (.memcard-clients/<device-id>.json) without collision
        class MultiClientBackend:
            def __init__(self, jksv_root: Path):
                self.jksv_root = jksv_root

            def upload_root_file(self, src: Path, filename: str):
                dest = self.jksv_root / filename
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dest)

        backend = MultiClientBackend(self.tmp_root / "jksv")
        g = mod.GameMapping(
            name="Super Mario Odyssey",
            jksv_folder="Super Mario Odyssey",
            local_dir=self.tmp_data / "smo",
        )
        res_ok = mod.GameSyncResult(
            game=g.name, action="pulled", detail="ok", remote_zip="Daniel.zip"
        )
        mod.publish_pc_sync_status(
            backend,
            [(g, res_ok, "Daniel")],
            config=mod.SyncConfig(
                remote="memcard-jksv:",
                state_dir=self.tmp_data / "st1",
                pc_prefix="PC - ",
                games=(),
                device_id="desktop-linux",
            ),
        )
        mod.publish_pc_sync_status(
            backend,
            [(g, res_ok, "Daniel")],
            config=mod.SyncConfig(
                remote="memcard-jksv:",
                state_dir=self.tmp_data / "st2",
                pc_prefix="Android - ",
                games=(),
                device_id="pixel-android",
            ),
        )

        # Simulate an older client version on pixel-android to test outdated detection
        old_cli_path = self.tmp_root / "jksv" / ".memcard-clients" / "pixel-android.json"
        old_data = json.loads(old_cli_path.read_text(encoding="utf-8"))
        old_data["agent_version"] = "1.0.0"
        old_cli_path.write_text(json.dumps(old_data), encoding="utf-8")

        clients = read_all_client_statuses()
        self.assertEqual({c["device_id"] for c in clients}, {"desktop-linux", "pixel-android"})
        agg = read_pc_sync_status()
        self.assertEqual(len(agg["clients"]), 2)
        self.assertEqual(len(agg["outdated_clients"]), 1)
        self.assertEqual(agg["outdated_clients"][0]["device_id"], "pixel-android")

        # Connect page shows agent version, outdated alert, and Windows/macOS installers work
        connect_page = self.client.get(reverse("saves:connect_hub"), {"advanced": "1"})
        self.assertEqual(connect_page.status_code, 200)
        self.assertContains(connect_page, f"Agente v{mod.AGENT_VERSION}")
        self.assertContains(connect_page, "Agente desatualizado detectado")
        self.assertContains(connect_page, "APPIMAGE_EXTRACT_AND_RUN=1")

        win_dl = self.client.post(
            reverse("saves:connect_download", kwargs={"artifact": "switch-sync-windows"}),
            {"origin": "http://192.168.0.10:8080", "username": "memcard", "use_env_password": "1"},
        )
        self.assertEqual(win_dl.status_code, 200)
        self.assertIn("Unregister-ScheduledTask", win_dl.content.decode("utf-8"))
        self.assertNotIn("Register-ScheduledTask", win_dl.content.decode("utf-8"))
        self.assertIn("memcard-switch-sync.cmd", win_dl.content.decode("utf-8"))

        mac_dl = self.client.post(
            reverse("saves:connect_download", kwargs={"artifact": "switch-sync-macos"}),
            {"origin": "http://192.168.0.10:8080", "username": "memcard", "use_env_password": "1"},
        )
        self.assertEqual(mac_dl.status_code, 200)
        self.assertIn("launchctl unload -w", mac_dl.content.decode("utf-8"))
        self.assertIn("com.memcard.switch-sync-watch.plist", mac_dl.content.decode("utf-8"))
        self.assertNotIn("<key>StartInterval</key>", mac_dl.content.decode("utf-8"))

    def test_publish_agent_command_and_webdav_auto_update(self):
        import hashlib
        import json
        import shutil

        from django.core.management import call_command

        mod = self._load_agent()

        # 1. Server publishes agent on startup (manage.py publish_agent)
        call_command("publish_agent")
        agent_dir = self.tmp_root / "jksv" / ".memcard-agent"
        self.assertTrue((agent_dir / "switch-pc-sync.py").is_file())
        self.assertTrue((agent_dir / "version.json").is_file())
        meta = json.loads((agent_dir / "version.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["version"], mod.AGENT_VERSION)
        self.assertEqual(
            meta["sha256"],
            hashlib.sha256((agent_dir / "switch-pc-sync.py").read_bytes()).hexdigest(),
        )

        # 2. Client auto-updates from /jksv/.memcard-agent/ via rclone backend
        class AutoUpdateBackend:
            def __init__(self, jksv_root: Path):
                self.jksv_root = jksv_root

            def download_root_file(self, filename: str, dest: Path) -> bool:
                src = self.jksv_root / filename
                if not src.is_file():
                    return False
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dest)
                return True

        backend = AutoUpdateBackend(self.tmp_root / "jksv")
        fake_installed = self.tmp_data / "local-bin" / "memcard-switch-sync"
        fake_installed.parent.mkdir(parents=True, exist_ok=True)
        fake_installed.write_text(
            "#!/usr/bin/env python3\nAGENT_VERSION = '1.0.0'\n", encoding="utf-8"
        )

        updated, msg = mod.check_and_apply_remote_agent_update(backend, target_path=fake_installed)
        self.assertTrue(updated)
        self.assertIn(mod.AGENT_VERSION, msg)
        self.assertEqual(
            fake_installed.read_bytes(),
            (agent_dir / "switch-pc-sync.py").read_bytes(),
        )

        # Second call sees identical SHA-256 and skips cleanly
        updated2, _ = mod.check_and_apply_remote_agent_update(backend, target_path=fake_installed)
        self.assertFalse(updated2)

        # Tampered script must be rejected by SHA-256 check
        (agent_dir / "switch-pc-sync.py").write_text("# tampered\n", encoding="utf-8")
        with self.assertRaises(RuntimeError):
            mod.check_and_apply_remote_agent_update(backend, target_path=fake_installed, force=True)

        # Guard: running from inside MemCard git checkout must never overwrite repo source,
        # while installed copies under a user's dotfiles/.git (GNU Stow) ARE allowed to auto-update
        self.assertTrue(mod._is_running_from_git_checkout(Path(__file__).resolve()))
        fake_dotfiles_bin = (
            self.tmp_data / "dotfiles" / "scripts" / ".local" / "bin" / "memcard-switch-sync"
        )
        (self.tmp_data / "dotfiles" / ".git").mkdir(parents=True, exist_ok=True)
        fake_dotfiles_bin.parent.mkdir(parents=True, exist_ok=True)
        fake_dotfiles_bin.write_text("#!/usr/bin/env python3\n", encoding="utf-8")
        self.assertFalse(mod._is_running_from_git_checkout(fake_dotfiles_bin))

        # Argparse help strings must build cleanly (including Python 3.14 _check_help)
        parser = mod.build_arg_parser()
        help_text = parser.format_help()
        self.assertIn("--self-update", help_text)
        self.assertIn("%command%", help_text)


class PanelUxCycle2Tests(TestCase):
    """Cobre todos os 8 itens da Seção 2 de melhorias.md (Painel Web, Visibilidade e UX)."""

    def setUp(self):
        import tempfile

        self.tmp_root = Path(tempfile.mkdtemp(prefix="memcard-ux2-saves-"))
        self.tmp_data = Path(tempfile.mkdtemp(prefix="memcard-ux2-data-"))
        (self.tmp_root / "jksv").mkdir(parents=True, exist_ok=True)
        (self.tmp_root / "retroarch").mkdir(parents=True, exist_ok=True)
        User = get_user_model()
        self.user = User.objects.create_superuser(
            username="ux2admin", email="ux2@example.com", password="password123"
        )
        self.client.login(username="ux2admin", password="password123")
        self.override = override_settings(
            SAVES_ROOT=self.tmp_root,
            DATA_DIR=self.tmp_data,
            SNAPSHOT_ARCHIVE_DIR=self.tmp_data / "snapshots",
            SCAN_LOCK_FILE=self.tmp_data / ".scan.lock",
            WEBDAV_USER="memcard",
            WEBDAV_PASS="secret123",
        )
        self.override.enable()

    def tearDown(self):
        import shutil

        self.override.disable()
        shutil.rmtree(self.tmp_root, ignore_errors=True)
        shutil.rmtree(self.tmp_data, ignore_errors=True)

    def _create_zip_save(self, rel_path: str, files: dict[str, bytes], mtime: int):
        import zipfile

        full = self.tmp_root / rel_path
        full.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(full, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for name, payload in files.items():
                zf.writestr(name, payload)
        os.utime(full, (mtime, mtime))

    def test_steam_cloud_badge_connected_agents_and_remote_scan_trigger(self):
        import json
        from datetime import datetime
        from datetime import timezone as dt_tz

        self._create_zip_save(
            "jksv/Super Mario Odyssey/Daniel - 2026-12-14.zip",
            {"Common.bin": b"COMMON1", "File1.bin": b"SLOT1"},
            mtime=1700000100,
        )
        scan_saves(self.tmp_root)
        game = Game.objects.get(name="Super Mario Odyssey")

        clients_dir = self.tmp_root / "jksv" / ".memcard-clients"
        clients_dir.mkdir(parents=True, exist_ok=True)
        (clients_dir / "pc-linux.json").write_text(
            json.dumps(
                {
                    "device_id": "pc-linux",
                    "hostname": "gaming-pc",
                    "os": "linux",
                    "agent_version": "2.1.0",
                    "updated_at": datetime.now(dt_tz.utc).isoformat(),
                    "wrapped_games": ["Super Mario Odyssey"],
                    "games": {
                        "super mario odyssey": {
                            "game": "Super Mario Odyssey",
                            "jksv_folder": "Super Mario Odyssey",
                            "local_dir": "/home/u/Games/Odyssey/save",
                            "wrapped": True,
                            "desktop_entry": "odyssey.desktop",
                            "synced_at": datetime.now(dt_tz.utc).isoformat(),
                        }
                    },
                }
            ),
            encoding="utf-8",
        )

        dash = self.client.get(reverse("saves:dashboard"))
        self.assertEqual(dash.status_code, 200)
        self.assertContains(dash, "gaming-pc")
        self.assertContains(dash, "Atalho MemCard")
        self.assertNotContains(dash, "Sincronizado")

        detail = self.client.get(reverse("saves:game_detail", args=[game.pk]))
        self.assertEqual(detail.status_code, 200)
        self.assertContains(detail, "Atalho MemCard configurado")
        self.assertContains(detail, "odyssey.desktop")

        # Remote --scan trigger publishes remote_scan_requested_at into /jksv/.memcard-switch-sync.json
        rscan = self.client.post(reverse("saves:connect_trigger_remote_scan"))
        self.assertEqual(rscan.status_code, 200)
        data = rscan.json()
        self.assertTrue(data["ok"])
        self.assertTrue(data["published"])
        remote_cfg = json.loads(
            (self.tmp_root / "jksv" / ".memcard-switch-sync.json").read_text(encoding="utf-8")
        )
        self.assertEqual(remote_cfg["remote_scan_requested_at"], data["requested_at"])

    def test_favorites_save_pinning_notes_and_retention_protection(self):
        raw_path = self.tmp_root / "retroarch" / "saves" / "Snes9x" / "Chrono Trigger.srm"
        raw_path.parent.mkdir(parents=True, exist_ok=True)
        for idx in range(1, 5):
            raw_path.write_bytes(f"SAVE-VERSION-{idx}".encode("ascii"))
            os.utime(raw_path, (1700000000 + idx * 60, 1700000000 + idx * 60))
            scan_saves(self.tmp_root)

        game = Game.objects.get(name="Chrono Trigger")
        versions = list(game.versions.order_by("modified_at"))
        self.assertEqual(len(versions), 4)
        oldest = versions[0]

        # Toggle favorite
        fav_resp = self.client.post(
            reverse("saves:game_toggle_favorite", args=[game.pk]),
            HTTP_ACCEPT="application/json",
        )
        self.assertEqual(fav_resp.status_code, 200)
        self.assertTrue(fav_resp.json()["is_favorite"])
        game.refresh_from_db()
        self.assertTrue(game.is_favorite)

        # Pin oldest version with a note
        pin_resp = self.client.post(
            reverse("saves:version_update_pin", args=[oldest.pk]),
            {"action": "note", "note": "Antes do chefe final"},
        )
        self.assertEqual(pin_resp.status_code, 302)
        oldest.refresh_from_db()
        self.assertTrue(oldest.pinned)
        self.assertEqual(oldest.note, "Antes do chefe final")

        # Retention with keep_saves=1 MUST protect the pinned oldest version!
        prune_old_versions(keep_saves=1, dry_run=False)
        oldest.refresh_from_db()
        self.assertIsNone(oldest.pruned_at)
        self.assertTrue(oldest.archived_path)

        # Unpinned middle versions ARE pruned
        middle = versions[1]
        middle.refresh_from_db()
        self.assertIsNotNone(middle.pruned_at)

    def test_zip_inspector_and_diff_between_versions_and_conflict_detail(self):
        self._create_zip_save(
            "jksv/Metroid Dread/Daniel - 2026-12-13.zip",
            {"common.bmssv": b"AAA", "old.bin": b"REMOVED", "same.bin": b"SAME"},
            mtime=1700000100,
        )
        self._create_zip_save(
            "jksv/Metroid Dread/Daniel - 2026-12-14.zip",
            {"common.bmssv": b"AAAAA-MOD", "new.bin": b"ADDED", "same.bin": b"SAME"},
            mtime=1700000200,
        )
        scan_saves(self.tmp_root)
        game = Game.objects.get(name="Metroid Dread")
        vers = list(game.versions.order_by("modified_at"))
        self.assertEqual(len(vers), 2)

        insp = self.client.get(reverse("saves:version_inspect_zip", args=[vers[0].pk]))
        self.assertEqual(insp.status_code, 200)
        insp_data = insp.json()
        self.assertTrue(insp_data["ok"])
        self.assertEqual(insp_data["total_files"], 3)

        diff = self.client.get(f"{reverse('saves:version_diff_zip')}?a={vers[0].pk}&b={vers[1].pk}")
        self.assertEqual(diff.status_code, 200)
        d = diff.json()
        self.assertTrue(d["ok"])
        self.assertTrue(d["has_changes"])
        self.assertEqual([x["name"] for x in d["added"]], ["new.bin"])
        self.assertEqual([x["name"] for x in d["removed"]], ["old.bin"])
        self.assertEqual([x["name"] for x in d["modified"]], ["common.bmssv"])
        self.assertEqual(d["unchanged_count"], 1)

        # Conflict detail also renders inline zip diff
        conflict = Conflict.objects.create(
            game=game,
            relative_path=vers[1].relative_path,
            reason=Conflict.Reason.TWO_HASHES,
        )
        conflict.versions.add(vers[0], vers[1])
        cpage = self.client.get(reverse("saves:conflict_detail", args=[conflict.pk]))
        self.assertEqual(cpage.status_code, 200)
        self.assertContains(cpage, "Diff interno dos .zip")
        self.assertContains(cpage, "new.bin")
        self.assertContains(cpage, "common.bmssv")

    def test_bulk_actions_dashboard_and_conflicts_activity_quick_search_and_pwa(self):
        import zipfile

        for name, content in [
            ("Game Alpha.srm", b"ALPHA-SAVE"),
            ("Game Beta.srm", b"BETA-SAVE"),
        ]:
            p = self.tmp_root / "retroarch" / "saves" / "Snes9x" / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(content)
            os.utime(p, (1700000100, 1700000100))
        scan_saves(self.tmp_root)
        g_alpha = Game.objects.get(name="Game Alpha")
        g_beta = Game.objects.get(name="Game Beta")

        # Bulk export ZIP of selected games
        zip_resp = self.client.post(
            reverse("saves:games_bulk_action"),
            {"bulk_action": "export_zip", "game_ids": [str(g_alpha.pk)]},
        )
        self.assertEqual(zip_resp.status_code, 200)
        import io

        with zipfile.ZipFile(io.BytesIO(b"".join(zip_resp.streaming_content)), "r") as zf:
            names = zf.namelist()
            self.assertTrue(any("Game Alpha.srm" in n for n in names))
            self.assertFalse(any("Game Beta.srm" in n for n in names))

        # Bulk favorite
        fav_bulk = self.client.post(
            reverse("saves:games_bulk_action"),
            {"bulk_action": "favorite", "game_ids": [str(g_alpha.pk), str(g_beta.pk)]},
        )
        self.assertEqual(fav_bulk.status_code, 302)
        self.assertEqual(Game.objects.filter(is_favorite=True).count(), 2)

        # Bulk merge
        merge_bulk = self.client.post(
            reverse("saves:games_bulk_action"),
            {"bulk_action": "merge", "game_ids": [str(g_alpha.pk), str(g_beta.pk)]},
        )
        self.assertEqual(merge_bulk.status_code, 302)
        self.assertEqual(Game.objects.count(), 1)

        # Bulk conflict resolution (keep_newest)
        merged_game = Game.objects.first()
        vers = list(merged_game.versions.order_by("modified_at"))
        c1 = Conflict.objects.create(
            game=merged_game,
            relative_path=vers[0].relative_path,
            reason=Conflict.Reason.TWO_HASHES,
        )
        c1.versions.add(*vers)
        cbulk = self.client.post(
            reverse("saves:conflicts_bulk_resolve"),
            {"strategy": "keep_newest", "conflict_ids": [str(c1.pk)]},
        )
        self.assertEqual(cbulk.status_code, 302)
        c1.refresh_from_db()
        self.assertIsNotNone(c1.resolved_at)
        self.assertEqual(c1.chosen_id, vers[-1].pk)

        # Activity feed renders timeline & charts
        act = self.client.get(reverse("saves:activity_feed"))
        self.assertEqual(act.status_code, 200)
        self.assertContains(act, "Saves nos últimos 14 dias")
        self.assertContains(act, "Por Plataforma")

        # Quick search API (/ or Ctrl+K)
        qs = self.client.get(f"{reverse('saves:api_quick_search')}?q=Alpha")
        self.assertEqual(qs.status_code, 200)
        qs_data = qs.json()
        self.assertEqual(len(qs_data["games"]), 1)
        self.assertEqual(qs_data["games"][0]["title"], "Game Alpha")

        # PWA manifest & Service Worker
        man = self.client.get(reverse("saves:pwa_manifest"))
        self.assertEqual(man.status_code, 200)
        self.assertEqual(man["Content-Type"], "application/manifest+json; charset=utf-8")
        self.assertEqual(man.json()["short_name"], "MemCard")

        sw = self.client.get(reverse("saves:pwa_service_worker"))
        self.assertEqual(sw.status_code, 200)
        self.assertEqual(sw["Service-Worker-Allowed"], "/")
        from saves.version import PWA_CACHE_NAME

        self.assertIn(PWA_CACHE_NAME, sw.content.decode("utf-8"))

        # Icon SVG has no "MC" text and adapts to light/dark device theme
        icon_svg = (
            Path(__file__).resolve().parents[1] / "static" / "icons" / "icon.svg"
        ).read_text(encoding="utf-8")
        self.assertNotIn(">MC<", icon_svg)
        self.assertIn("prefers-color-scheme: light", icon_svg)

        dash = self.client.get(reverse("saves:dashboard"))
        self.assertContains(dash, 'media="(prefers-color-scheme: light)"')
        self.assertContains(dash, 'media="(prefers-color-scheme: dark)"')
        self.assertNotContains(dash, ">MC<")


class Section3IntegrityConvertersGfsTests(TestCase):
    """Cobre todos os 7 itens da Seção 3 de melhorias.md (Integridade, Conflitos e Compatibilidade)."""

    def setUp(self):
        import tempfile

        self.tmp_root = Path(tempfile.mkdtemp(prefix="memcard-sec3-saves-"))
        self.tmp_data = Path(tempfile.mkdtemp(prefix="memcard-sec3-data-"))
        (self.tmp_root / "jksv").mkdir(parents=True, exist_ok=True)
        (self.tmp_root / "retroarch").mkdir(parents=True, exist_ok=True)
        User = get_user_model()
        self.user = User.objects.create_superuser(
            username="sec3admin", email="sec3@example.com", password="password123"
        )
        self.client.login(username="sec3admin", password="password123")
        self.override = override_settings(
            SAVES_ROOT=self.tmp_root,
            DATA_DIR=self.tmp_data,
            SNAPSHOT_ARCHIVE_DIR=self.tmp_data / "snapshots",
            SCAN_LOCK_FILE=self.tmp_data / ".scan.lock",
            ALLOW_RESTORE=True,
            SNAPSHOT_COMPRESSION="gzip",
            WEBDAV_USER="memcard",
            WEBDAV_PASS="secret123",
        )
        self.override.enable()

    def tearDown(self):
        import shutil

        self.override.disable()
        shutil.rmtree(self.tmp_root, ignore_errors=True)
        shutil.rmtree(self.tmp_data, ignore_errors=True)

    def _load_agent_module(self):
        import importlib.util
        import sys

        script_path = (
            Path(__file__).resolve().parents[1] / "saves" / "client_scripts" / "switch_pc_sync.py"
        )
        spec = importlib.util.spec_from_file_location("switch_pc_sync_sec3", script_path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
        return mod

    def test_retroarch_manifest_server_updated_on_restore_and_upload(self):
        import hashlib
        import json

        from django.core.files.uploadedfile import SimpleUploadedFile

        from saves.services.archive import (
            restore_version_to_active,
            update_retroarch_manifest,
        )

        rel = "retroarch/saves/Snes9x/Chrono Trigger (USA).srm"
        save_path = self.tmp_root / rel
        save_path.parent.mkdir(parents=True, exist_ok=True)

        v1_bytes = b"CHRONO-V1-PROGRESS-" * 16
        v2_bytes = b"CHRONO-V2-PROGRESS-" * 16
        save_path.write_bytes(v1_bytes)
        os.utime(save_path, (1700000100, 1700000100))
        scan_saves(self.tmp_root)

        save_path.write_bytes(v2_bytes)
        os.utime(save_path, (1700005000, 1700005000))
        scan_saves(self.tmp_root)

        manifest = self.tmp_root / "retroarch" / "manifest.server"
        manifest.write_text(
            json.dumps(
                [
                    {
                        "path": "saves/Snes9x/Chrono Trigger (USA).srm",
                        "hash": hashlib.md5(v2_bytes).hexdigest(),
                    }
                ]
            ),
            encoding="utf-8",
        )

        v1 = SaveVersion.objects.filter(relative_path=rel).order_by("modified_at").first()
        restore_version_to_active(v1)
        loaded = json.loads(manifest.read_text(encoding="utf-8"))
        self.assertEqual(loaded[0]["hash"], hashlib.md5(v1_bytes).hexdigest())

        # Upload via view também deve atualizar manifest.server (formato dict)
        manifest.write_text(
            json.dumps(
                {
                    "saves/Snes9x/Chrono Trigger (USA).srm": {
                        "hash": hashlib.md5(v1_bytes).hexdigest(),
                        "size": len(v1_bytes),
                    }
                }
            ),
            encoding="utf-8",
        )
        v3_bytes = b"CHRONO-V3-UPLOADED-" * 20
        up_resp = self.client.post(
            reverse("saves:game_upload_save", args=[v1.game_id]),
            {
                "target_path": rel,
                "save_file": SimpleUploadedFile("Chrono Trigger (USA).srm", v3_bytes),
            },
        )
        self.assertEqual(up_resp.status_code, 302)
        loaded_dict = json.loads(manifest.read_text(encoding="utf-8"))
        self.assertEqual(
            loaded_dict["saves/Snes9x/Chrono Trigger (USA).srm"]["hash"],
            hashlib.md5(v3_bytes).hexdigest(),
        )
        # Arquivo fora de retroarch/ retorna False
        self.assertFalse(update_retroarch_manifest("jksv/Game/a.zip", b"abc"))

    def test_switch_sync_conflict_published_resolved_in_panel_and_applied_by_agent(self):
        import shutil
        import zipfile

        mod = self._load_agent_module()
        jksv_root = self.tmp_root / "jksv"
        local_dir = self.tmp_data / "pc-zelda"
        state_dir = self.tmp_data / "agent-state"

        class LocalJksvBackend:
            def __init__(self, root: Path):
                self.root = root
                self.counter = 0

            def list_zips(self, jksv_folder: str):
                folder = self.root / jksv_folder
                if not folder.is_dir():
                    return []
                out = []
                for p in sorted(folder.glob("*.zip")):
                    st = p.stat()
                    out.append(
                        mod.RemoteZipEntry(
                            name=p.name,
                            mod_time=f"{st.st_mtime_ns}",
                            size=st.st_size,
                        )
                    )
                out.sort(key=lambda e: (e.mod_time, e.name))
                return out

            def download_file(self, jksv_folder: str, filename: str, dest: Path):
                shutil.copy2(self.root / jksv_folder / filename, dest)

            def upload_file(self, src: Path, jksv_folder: str, filename: str):
                dest = self.root / jksv_folder / filename
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dest)
                self.counter += 1
                ts = 1700001000 + self.counter * 20
                os.utime(dest, (ts, ts))

            def upload_root_file(self, src: Path, rel_name: str):
                dest = self.root / rel_name
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dest)

            def download_root_file(self, rel_name: str, dest: Path) -> bool:
                src = self.root / rel_name
                if not src.is_file():
                    return False
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dest)
                return True

        backend = LocalJksvBackend(jksv_root)
        game_cfg = mod.GameMapping(
            name="Super Mario Odyssey",
            jksv_folder="Super Mario Odyssey",
            local_dir=local_dir,
            slot_map={},
            required_files=("File1.bin",),
        )
        cfg = mod.SyncConfig(
            remote="memcard:jksv",
            state_dir=state_dir,
            pc_prefix="PC",
            games=(game_cfg,),
            initial_conflict_policy="ask",
        )

        # 1. Seed baseline remote zip & initial pull to establish baseline state
        base_zip = jksv_root / "Super Mario Odyssey" / "Daniel - 2026-12-10.zip"
        base_zip.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(base_zip, "w") as zf:
            zf.writestr("File1.bin", b"BASELINE-SAVE-DATA-" * 8)
        os.utime(base_zip, (1700000100, 1700000100))

        state: dict = {}
        r1 = mod.sync_game(game_cfg, config=cfg, backend=backend, state=state)
        self.assertEqual(r1.action, "pulled")

        # 2. Divergência simultânea: Switch gera novo zip E PC edita File1.bin
        sw_zip = jksv_root / "Super Mario Odyssey" / "Daniel - 2026-12-14.zip"
        with zipfile.ZipFile(sw_zip, "w") as zf:
            zf.writestr("File1.bin", b"SWITCH-NEW-SAVE-DATA-" * 8)
        os.utime(sw_zip, (1700005000, 1700005000))
        (local_dir / "File1.bin").write_bytes(b"PC-NEW-SAVE-DATA-" * 8)

        r2 = mod.sync_game(game_cfg, config=cfg, backend=backend, state=state)
        self.assertEqual(r2.action, "conflict")
        self.assertTrue((jksv_root / ".memcard-conflicts" / "super-mario-odyssey.json").is_file())

        # 3. Scanner do painel ingere o conflito Switch <-> PC
        scan_saves(self.tmp_root)
        conflict = Conflict.objects.filter(
            reason=Conflict.Reason.SWITCH_CONFLICT, resolved_at__isnull=True
        ).first()
        self.assertIsNotNone(conflict)
        candidates = list(conflict.versions.all())
        self.assertEqual(len(candidates), 2)
        switch_ver = next(v for v in candidates if v.kind == SaveVersion.Kind.JKSV)

        # 4. Usuário resolve no painel escolhendo o save do Switch
        res_resp = self.client.post(
            reverse("saves:conflict_resolve", args=[conflict.pk]),
            {"chosen_version_id": str(switch_ver.pk), "action": "mark"},
        )
        self.assertEqual(res_resp.status_code, 302)
        conflict.refresh_from_db()
        self.assertIsNotNone(conflict.resolved_at)
        self.assertTrue(
            (jksv_root / ".memcard-conflicts" / "super-mario-odyssey.resolved.json").is_file()
        )

        # 5. Próximo ciclo do agente aplica automaticamente a decisão do painel (puxa Switch)
        r3 = mod.sync_game(game_cfg, config=cfg, backend=backend, state=state)
        self.assertEqual(r3.action, "pulled")
        self.assertEqual((local_dir / "File1.bin").read_bytes(), b"SWITCH-NEW-SAVE-DATA-" * 8)

    def test_save_sanity_check_scanner_upload_and_agent_guard(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        # 1. Arquivo preenchido com zeros é marcado como corrupt no scanner
        zero_rel = "retroarch/saves/mGBA/Zeroed Game.srm"
        zero_path = self.tmp_root / zero_rel
        zero_path.parent.mkdir(parents=True, exist_ok=True)
        zero_path.write_bytes(b"\x00" * 512)
        os.utime(zero_path, (1700000100, 1700000100))

        # 2. ZIP corrompido é marcado como corrupt no scanner
        bad_zip_rel = "jksv/Broken Game/Daniel - 2026-12-14.zip"
        bad_zip_path = self.tmp_root / bad_zip_rel
        bad_zip_path.parent.mkdir(parents=True, exist_ok=True)
        bad_zip_path.write_bytes(b"NOT-A-VALID-ZIP-PAYLOAD")
        os.utime(bad_zip_path, (1700000200, 1700000200))

        # 3. Queda brusca de tamanho é marcada como warning
        drop_rel = "retroarch/saves/Snes9x/Drop Test.srm"
        drop_path = self.tmp_root / drop_rel
        drop_path.parent.mkdir(parents=True, exist_ok=True)
        drop_path.write_bytes(b"VALID-DATA-BLOCK-" * 200)
        os.utime(drop_path, (1700000300, 1700000300))
        scan_saves(self.tmp_root)

        drop_path.write_bytes(b"TINY-VALID-BLOCK")
        os.utime(drop_path, (1700005000, 1700005000))
        scan_saves(self.tmp_root)

        v_zero = SaveVersion.objects.get(relative_path=zero_rel)
        self.assertEqual(v_zero.integrity_status, SaveVersion.IntegrityStatus.CORRUPT)
        v_badzip = SaveVersion.objects.get(relative_path=bad_zip_rel)
        self.assertEqual(v_badzip.integrity_status, SaveVersion.IntegrityStatus.CORRUPT)
        v_drop = SaveVersion.objects.filter(relative_path=drop_rel).order_by("-modified_at").first()
        self.assertEqual(v_drop.integrity_status, SaveVersion.IntegrityStatus.WARNING)

        # Página do jogo exibe badge de integridade
        detail_resp = self.client.get(reverse("saves:game_detail", args=[v_zero.game_id]))
        self.assertContains(detail_resp, "Corrompido")

        # Upload manual bloqueia save zerado sem force_corrupt=1
        before_count = SaveVersion.objects.filter(relative_path=drop_rel).count()
        blocked = self.client.post(
            reverse("saves:game_upload_save", args=[v_drop.game_id]),
            {
                "target_path": drop_rel,
                "save_file": SimpleUploadedFile("Drop Test.srm", b"\x00" * 512),
            },
        )
        self.assertEqual(blocked.status_code, 302)
        self.assertEqual(SaveVersion.objects.filter(relative_path=drop_rel).count(), before_count)

        # Agente bloqueia push de payload totalmente zerado
        mod = self._load_agent_module()
        sanity_err = mod.check_payload_sanity({"File1.bin": b"\x00" * 256})
        self.assertIsNotNone(sanity_err)
        self.assertIsNone(mod.check_payload_sanity({"File1.bin": b"REAL-SAVE-CONTENT"}))

    def test_save_format_converters_and_http_endpoints(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        from saves.services.converters import (
            DESMUME_FOOTER_TOTAL_LEN,
            N64_SRM_TOTAL_SIZE,
            convert_save_bytes,
            gba_sav_to_srm,
            gba_srm_to_sav,
            n64_raw_to_srm,
            n64_srm_to_raw,
            nds_dsv_to_sav,
            nds_sav_to_dsv,
        )

        # N64 EEPROM raw <-> RetroArch .srm
        raw_eep = bytes((i % 251 for i in range(2048)))
        srm, resolved = n64_raw_to_srm(raw_eep, source_ext=".eep")
        self.assertEqual(resolved, "eeprom")
        self.assertEqual(len(srm), N64_SRM_TOTAL_SIZE)
        back_raw, back_type, back_ext = n64_srm_to_raw(srm)
        self.assertEqual(back_type, "eeprom")
        self.assertEqual(back_ext, ".eep")
        self.assertEqual(back_raw, raw_eep)

        # NDS .sav <-> DeSmuME .dsv
        raw_nds = b"NDS-SAVE-BLOCK-" * 64
        dsv = nds_sav_to_dsv(raw_nds)
        self.assertEqual(len(dsv), len(raw_nds) + DESMUME_FOOTER_TOTAL_LEN)
        self.assertEqual(nds_dsv_to_sav(dsv), raw_nds)

        # GBA .sav com RTC (16 B) -> .srm sem RTC
        raw_gba = b"\x12\x34" * (32768 // 2)
        gba_with_rtc = raw_gba + b"\xaa" * 16
        self.assertEqual(len(gba_srm_to_sav(gba_with_rtc, strip_rtc=True)), 32768)
        self.assertEqual(len(gba_sav_to_srm(gba_with_rtc, strip_rtc=False)), 32768 + 16)

        # convert_save_bytes + endpoint version_convert_download
        out_bytes, out_name, _ = convert_save_bytes(
            dsv, source_name="Pokemon Platinum.dsv", conversion="nds_dsv_to_sav"
        )
        self.assertEqual(out_name, "Pokemon Platinum.sav")
        self.assertEqual(out_bytes, raw_nds)

        rel = "retroarch/saves/DeSmuME/Pokemon Platinum.dsv"
        p = self.tmp_root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(dsv)
        scan_saves(self.tmp_root)
        ver = SaveVersion.objects.get(relative_path=rel)

        conv_resp = self.client.get(
            f"{reverse('saves:version_convert_download', args=[ver.pk])}?target=nds_dsv_to_sav"
        )
        self.assertEqual(conv_resp.status_code, 200)
        self.assertEqual(b"".join(conv_resp.streaming_content), raw_nds)

        # Endpoint tools_convert_upload
        up_conv = self.client.post(
            reverse("saves:tools_convert_upload"),
            {
                "conversion": "nds_sav_to_dsv",
                "save_file": SimpleUploadedFile("New Super Mario Bros.sav", raw_nds),
            },
        )
        self.assertEqual(up_conv.status_code, 200)
        self.assertEqual(b"".join(up_conv.streaming_content), dsv)

    def test_transparent_snapshot_compression_and_retroactive_compress(self):
        from saves.models import AuditEvent
        from saves.services.archive import (
            compress_existing_snapshots,
            compute_sha256,
            is_compressed_blob,
            read_version_bytes,
            restore_version_to_active,
            store_snapshot,
        )

        # Save grande e altamente compressível armazenado automaticamente em .gz
        rel = "retroarch/saves/Snes9x/EarthBound.srm"
        p = self.tmp_root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        payload = b"EARTHBOUND-COMPRESSIBLE-BLOCK-0123456789" * 100
        p.write_bytes(payload)
        scan_saves(self.tmp_root)

        ver = SaveVersion.objects.get(relative_path=rel)
        self.assertTrue(is_compressed_blob(ver.archived_path))
        self.assertEqual(ver.sha256, compute_sha256(p))
        self.assertEqual(read_version_bytes(ver), payload)

        # Download transparente retorna os bytes descomprimidos originais
        dl = self.client.get(reverse("saves:version_download", args=[ver.pk]))
        self.assertEqual(dl.status_code, 200)
        self.assertEqual(b"".join(dl.streaming_content), payload)

        # Restore transparente grava os bytes originais descomprimidos no disco
        p.write_bytes(b"OVERWRITTEN-DIFFERENT")
        restore_version_to_active(ver)
        self.assertEqual(p.read_bytes(), payload)

        # Compressão retroativa de blob legado sem compressão
        with override_settings(SNAPSHOT_COMPRESSION="none"):
            legacy_file = self.tmp_data / "legacy.srm"
            legacy_payload = b"LEGACY-UNCOMPRESSED-SAVE-" * 120
            legacy_file.write_bytes(legacy_payload)
            legacy_sha = compute_sha256(legacy_file)
            legacy_rel = store_snapshot(legacy_file, legacy_sha)
            self.assertFalse(is_compressed_blob(legacy_rel))

        legacy_ver = SaveVersion.objects.create(
            game=ver.game,
            relative_path="retroarch/saves/Snes9x/Legacy.srm",
            sha256=legacy_sha,
            size=len(legacy_payload),
            modified_at=timezone.now(),
            archived_path=legacy_rel,
        )
        dry = compress_existing_snapshots(dry_run=True)
        self.assertGreaterEqual(dry["compressed"], 1)
        self.assertGreater(dry["bytes_saved"], 0)

        unconfirmed_comp = self.client.post(reverse("saves:storage_compress_snapshots"))
        self.assertEqual(unconfirmed_comp.status_code, 302)
        legacy_ver.refresh_from_db()
        self.assertFalse(legacy_ver.archived_path.endswith(".gz"))

        resp_comp = self.client.post(
            reverse("saves:storage_compress_snapshots"),
            {"confirm_destructive": "1"},
        )
        self.assertEqual(resp_comp.status_code, 302)
        legacy_ver.refresh_from_db()
        self.assertTrue(legacy_ver.archived_path.endswith(".gz"))
        self.assertEqual(read_version_bytes(legacy_ver), legacy_payload)
        self.assertTrue(
            AuditEvent.objects.filter(
                action=AuditEvent.Action.STORAGE_MAINTENANCE,
                target="snapshot_compression",
            ).exists()
        )

    def test_gfs_retention_policy_and_per_game_override(self):
        from datetime import timedelta

        from saves.services.retention import prune_old_versions

        game = Game.objects.create(
            name="Super Metroid",
            canonical_key="super-metroid",
            platform="SNES",
        )
        # Offsets of 1 h and 4 h must stay on the same UTC date, even on a night run.
        now = timezone.now().replace(hour=12, minute=0, second=0, microsecond=0) - timedelta(days=1)
        # Cria versões em 3 faixas:
        # - 2 recentes (hoje)
        # - 2 no mesmo dia passado (há 3 dias) -> GFS mantém apenas 1 desse dia
        # - 1 em outro dia passado (há 5 dias) -> GFS mantém 1 desse dia
        # - 2 na mesma semana antiga (há 21 dias e 21 dias + 2h) -> GFS mantém apenas 1 dessa semana
        # - 1 muito antiga (há 200 dias), não pinada -> GFS poda
        # - 1 muito antiga (há 210 dias), pinada -> sempre preservada
        offsets = [
            timedelta(hours=1),
            timedelta(hours=2),
            timedelta(days=3, hours=1),
            timedelta(days=3, hours=4),
            timedelta(days=5, hours=1),
            timedelta(days=21, hours=1),
            timedelta(days=21, hours=3),
            timedelta(days=200),
            timedelta(days=210),
        ]
        from saves.services.archive import store_snapshot

        created_vers = []
        for idx, delta in enumerate(offsets):
            tmp_src = self.tmp_data / f"gfs-{idx}.srm"
            tmp_src.write_bytes(f"GFS-VERSION-{idx:02d}".encode() * 8)
            sha = hashlib.sha256(tmp_src.read_bytes()).hexdigest()
            arch_rel = store_snapshot(tmp_src, sha)
            v = SaveVersion.objects.create(
                game=game,
                relative_path="retroarch/saves/Snes9x/Super Metroid.srm",
                sha256=sha,
                size=tmp_src.stat().st_size,
                modified_at=now - delta,
                kind=SaveVersion.Kind.SRM,
                archived_path=arch_rel,
                pinned=(idx == len(offsets) - 1),
            )
            created_vers.append(v)

        report = prune_old_versions(
            keep_saves=2,
            policy="gfs",
            daily_days=14,
            weekly_weeks=8,
            dry_run=False,
        )
        # Devem ser podadas: duplicata do dia -3 (idx 3), duplicata da semana -21 (idx 6) e a de -200d (idx 7) = 3 podadas
        self.assertEqual(report.versions_pruned, 3)
        for idx, v in enumerate(created_vers):
            v.refresh_from_db()
            if idx in {3, 6, 7}:
                self.assertIsNotNone(v.pruned_at, f"idx {idx} deveria ser podado")
            else:
                self.assertIsNone(v.pruned_at, f"idx {idx} deveria ser preservado")

        # Retenção personalizada por jogo via view + respeito no prune linear
        set_resp = self.client.post(
            reverse("saves:game_set_retention", args=[game.pk]),
            {"retention_keep_override": "2"},
        )
        self.assertEqual(set_resp.status_code, 302)
        game.refresh_from_db()
        self.assertEqual(game.retention_keep_override, 2)

        # Mesmo com keep_saves global=50, o override=2 do jogo poda as excedentes (exceto pinada)
        report2 = prune_old_versions(keep_saves=50, policy="linear", dry_run=False)
        self.assertEqual(report2.versions_pruned, 3)
        remaining_unpinned = SaveVersion.objects.filter(
            game=game, pruned_at__isnull=True, pinned=False
        ).count()
        self.assertEqual(remaining_unpinned, 2)
        self.assertTrue(created_vers[-1].pinned)

    def test_serial_catalog_import_gc_wii_3ds_and_switch_nx_meta_matching(self):
        import json
        import struct
        import zipfile

        from saves.services.serials import (
            extract_serial,
            extract_switch_title_id_from_nx_meta,
            resolve_serial_title,
        )

        # 1. Importar GameTDB + Switch TitleDB JSON via view title_serial_import
        gametdb_txt = "TITLES = GameTDB\nGALE01 = Super Smash Bros. Melee Custom\nRMGE01 = Super Mario Galaxy\n"
        r_txt = self.client.post(
            reverse("saves:title_serial_import"),
            {"catalog_text": gametdb_txt},
        )
        self.assertEqual(r_txt.status_code, 302)
        self.assertEqual(extract_serial("GALE01.gci"), "GALE01")
        self.assertEqual(
            resolve_serial_title("GALE01"),
            ("GALE01", "Super Smash Bros. Melee Custom"),
        )

        titledb_json = json.dumps(
            {
                "01007EF00011E000": {
                    "id": "01007EF00011E000",
                    "name": "The Legend of Zelda: Breath of the Wild",
                },
                "0004000000055D00": "Pokemon X",
            }
        )
        r_json = self.client.post(
            reverse("saves:title_serial_import"),
            {"catalog_text": titledb_json},
        )
        self.assertEqual(r_json.status_code, 302)
        self.assertEqual(extract_serial("0004000000055D00/main"), "0004000000055D00")
        self.assertEqual(
            resolve_serial_title("0004000000055D00"),
            ("0004000000055D00", "Pokemon X"),
        )

        # 2. Dois backups JKSV com nomes de pasta diferentes mas mesmo Title ID em .nx_save_meta.bin
        #    devem unificar automaticamente no MESMO Game!
        tid_int = int("01007EF00011E000", 16)
        nx_meta = struct.pack("<4sBQ", b"JKSV", 1, tid_int) + b"\x00" * 16
        self.assertEqual(extract_switch_title_id_from_nx_meta(nx_meta), "01007EF00011E000")

        z1 = self.tmp_root / "jksv" / "Zelda BOTW" / "Daniel - 2026-12-10.zip"
        z1.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(z1, "w") as zf:
            zf.writestr(".nx_save_meta.bin", nx_meta)
            zf.writestr("0/game_data.sav", b"ZELDA-SAVE-A")
        os.utime(z1, (1700000100, 1700000100))

        z2 = self.tmp_root / "jksv" / "Breath of the Wild Alt" / "Daniel - 2026-12-14.zip"
        z2.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(z2, "w") as zf:
            zf.writestr(".nx_save_meta.bin", nx_meta)
            zf.writestr("0/game_data.sav", b"ZELDA-SAVE-B")
        os.utime(z2, (1700005000, 1700005000))

        scan_saves(self.tmp_root)
        zelda_games = list(Game.objects.filter(platform="Nintendo Switch"))
        self.assertEqual(len(zelda_games), 1)
        self.assertEqual(zelda_games[0].versions.count(), 2)


class Section4SecurityWebdavAuthTests(TestCase):
    """Cobre todos os 7 itens da Seção 4 de melhorias.md (WebDAV, Autenticação e Segurança)."""

    def setUp(self):
        import tempfile

        self.tmp_root = Path(tempfile.mkdtemp(prefix="memcard-sec4-saves-"))
        self.tmp_data = Path(tempfile.mkdtemp(prefix="memcard-sec4-data-"))
        (self.tmp_root / "retroarch").mkdir(parents=True, exist_ok=True)
        (self.tmp_root / "jksv").mkdir(parents=True, exist_ok=True)
        User = get_user_model()
        self.user = User.objects.create_superuser(
            username="sec4admin", email="sec4@example.com", password="password123"
        )
        self.client.login(username="sec4admin", password="password123")
        self.override = override_settings(
            SAVES_ROOT=self.tmp_root,
            DATA_DIR=self.tmp_data,
            SNAPSHOT_ARCHIVE_DIR=self.tmp_data / "snapshots",
            SCAN_LOCK_FILE=self.tmp_data / ".scan.lock",
            WEBDAV_HTPASSWD_FILE=self.tmp_data / "webdav.htpasswd",
            ALLOW_RESTORE=True,
            WEBDAV_USER="memcard",
            WEBDAV_PASS="master-secret-pass",
            TRUSTED_PROXIES=[],
            REQUIRE_AGENT_TOKEN=False,
        )
        self.override.enable()

    def tearDown(self):
        import shutil

        self.override.disable()
        shutil.rmtree(self.tmp_root, ignore_errors=True)
        shutil.rmtree(self.tmp_data, ignore_errors=True)

    def test_webdav_htpasswd_management_and_per_device_connect_snippets(self):
        from saves.services.htpasswd import (
            list_htpasswd_users,
            verify_htpasswd_password,
        )

        dev = Device.objects.create(name="Anbernic RG35XX", slug="anbernic-rg35xx")
        resp = self.client.post(
            reverse("saves:device_webdav_upsert", args=[dev.pk]),
            {"webdav_username": "anbernic", "webdav_password": "device-pass-99"},
        )
        self.assertEqual(resp.status_code, 302)
        dev.refresh_from_db()
        self.assertEqual(dev.webdav_username, "anbernic")

        ht_path = self.tmp_data / "webdav.htpasswd"
        self.assertTrue(ht_path.is_file())
        lines = dict(
            ln.split(":", 1) for ln in ht_path.read_text(encoding="utf-8").splitlines() if ":" in ln
        )
        # Preserva usuário padrão do .env + novo usuário do dispositivo
        self.assertIn("memcard", lines)
        self.assertIn("anbernic", lines)
        self.assertTrue(verify_htpasswd_password("device-pass-99", lines["anbernic"]))
        self.assertFalse(verify_htpasswd_password("wrong-pass", lines["anbernic"]))
        self.assertTrue(verify_htpasswd_password("master-secret-pass", lines["memcard"]))

        # Aba Conectar personalizada para o dispositivo preenche o usuário individual
        conn = self.client.get(f"{reverse('saves:connect_hub')}?device={dev.pk}")
        self.assertEqual(conn.status_code, 200)
        self.assertContains(conn, 'value="anbernic"')

        # Revogação remove o usuário de webdav.htpasswd e limpa Device.webdav_username
        rev = self.client.post(reverse("saves:device_webdav_revoke", args=[dev.pk]))
        self.assertEqual(rev.status_code, 302)
        dev.refresh_from_db()
        self.assertEqual(dev.webdav_username, "")
        remaining = {u["username"] for u in list_htpasswd_users()}
        self.assertNotIn("anbernic", remaining)
        self.assertIn("memcard", remaining)

    def test_native_rclone_webdav_log_auto_detection_and_device_mapping(self):
        import json

        from saves.services.webdav_audit import load_webdav_device_hints

        Device.objects.create(name="Steam Deck", slug="steam-deck", webdav_username="deckuser")
        log_file = self.tmp_data / "webdav-access.log"
        entries = [
            json.dumps(
                {
                    "level": "info",
                    "msg": "PUT from 192.168.0.44:53122",
                    "object": "retroarch/saves/Snes9x/SMW.srm",
                }
            ),
            json.dumps(
                {
                    "level": "info",
                    "msg": "PUT from 192.168.0.50:44444",
                    "object": "retroarch/saves/mGBA/Minish.srm",
                    "remote_user": "deckuser",
                }
            ),
        ]
        log_file.write_text("\n".join(entries) + "\n", encoding="utf-8")

        with override_settings(
            WEBDAV_ACCESS_LOG="",
            WEBDAV_IP_DEVICE_MAP="192.168.0.44=rg35xx",
        ):
            hints = load_webdav_device_hints()
        self.assertEqual(hints.get("retroarch/saves/Snes9x/SMW.srm"), "rg35xx")
        self.assertEqual(hints.get("retroarch/saves/mGBA/Minish.srm"), "Steam Deck")

    def test_trusted_proxies_xff_spoof_protection_and_shared_cache_config(self):
        from django.test import RequestFactory

        from saves.middleware import get_client_ip

        rf = RequestFactory()
        req_spoof = rf.post(
            "/accounts/login/",
            REMOTE_ADDR="203.0.113.99",
            HTTP_X_FORWARDED_FOR="1.2.3.4",
        )
        # Sem TRUSTED_PROXIES: ignora X-Forwarded-For forjado
        with override_settings(TRUSTED_PROXIES=[]):
            self.assertEqual(get_client_ip(req_spoof), "203.0.113.99")

        # Com TRUSTED_PROXIES cobrindo 172.16.0.0/12 (Docker/NPM): resolve IP real caminhando da direita p/ esquerda
        req_proxied = rf.post(
            "/accounts/login/",
            REMOTE_ADDR="172.18.0.5",
            HTTP_X_FORWARDED_FOR="198.51.100.7, 172.18.0.2",
        )
        with override_settings(TRUSTED_PROXIES=["172.16.0.0/12", "127.0.0.1"]):
            self.assertEqual(get_client_ip(req_proxied), "198.51.100.7")
            # Requisição vinda fora dos proxies confiáveis ainda ignora XFF
            self.assertEqual(get_client_ip(req_spoof), "203.0.113.99")

    def test_scoped_api_tokens_scan_and_agent_endpoint_protection(self):
        from saves.models import ApiToken
        from saves.services.audit import create_api_token

        tok_scan, raw_scan = create_api_token(
            name="Webhook CI", scopes=["scan"], created_by=self.user
        )
        tok_agent, raw_agent = create_api_token(
            name="Agente PC", scopes=["agent"], created_by=self.user
        )
        _tok_ro, raw_ro = create_api_token(
            name="Somente leitura", scopes=["readonly"], created_by=self.user
        )

        # POST /api/scan/ aceita token com escopo 'scan' e recusa 'readonly'
        with override_settings(SCAN_WEBHOOK_TOKEN="", SCAN_ASYNC_ENABLED=False):
            r_bad = self.client.post(
                reverse("saves:api_trigger_scan"),
                HTTP_AUTHORIZATION=f"Bearer {raw_ro}",
            )
            self.assertEqual(r_bad.status_code, 401)

            r_ok = self.client.post(
                reverse("saves:api_trigger_scan"),
                HTTP_AUTHORIZATION=f"Bearer {raw_scan}",
            )
            self.assertEqual(r_ok.status_code, 202)
            tok_scan.refresh_from_db()
            self.assertIsNotNone(tok_scan.last_used_at)

        # Endpoint do agente exige token quando REQUIRE_AGENT_TOKEN=True (para clientes anônimos)
        self.client.logout()
        agent_url = reverse("saves:connect_switch_sync_agent")
        with override_settings(REQUIRE_AGENT_TOKEN=True, SCAN_WEBHOOK_TOKEN=""):
            self.assertEqual(self.client.get(agent_url).status_code, 401)
            self.assertEqual(
                self.client.get(agent_url, HTTP_AUTHORIZATION=f"Bearer {raw_scan}").status_code,
                401,
            )
            r_agent = self.client.get(agent_url, HTTP_AUTHORIZATION=f"Bearer {raw_agent}")
            self.assertEqual(r_agent.status_code, 200)
            self.assertIn("AGENT_VERSION", r_agent.content.decode("utf-8"))

            # Revogar token bloqueia imediatamente
            self.client.login(username="sec4admin", password="password123")
            self.client.post(reverse("saves:api_token_revoke", args=[tok_agent.pk]))
            self.client.logout()
            self.assertEqual(
                self.client.get(agent_url, HTTP_AUTHORIZATION=f"Bearer {raw_agent}").status_code,
                401,
            )
            self.assertFalse(ApiToken.objects.get(pk=tok_agent.pk).is_active)

    def test_totp_2fa_login_flow_recovery_and_readonly_user_rbac(self):
        from saves.middleware import TOTP_SESSION_KEY
        from saves.models import UserAccessProfile
        from saves.services.crypto import decrypt_secret, totp_code

        # 1. Ativa 2FA na conta admin
        self.assertEqual(self.client.post(reverse("saves:totp_setup")).status_code, 302)
        pending = self.client.session["pending_totp_secret"]
        self.assertTrue(len(pending) >= 16)

        code_now = totp_code(pending)
        en = self.client.post(reverse("saves:totp_enable"), {"code": code_now})
        self.assertEqual(en.status_code, 302)
        recovery_codes = list(self.client.session.get("fresh_recovery_codes") or [])
        self.assertEqual(len(recovery_codes), 8)

        prof = UserAccessProfile.objects.get(user=self.user)
        self.assertTrue(prof.totp_enabled)
        # Segredo armazenado criptografado no banco
        self.assertTrue(prof.totp_secret_encrypted.startswith("enc:v1:"))
        self.assertEqual(decrypt_secret(prof.totp_secret_encrypted), pending)

        # 2. Novo login sem verificação 2FA é redirecionado para /accounts/2fa/
        self.client.logout()
        self.client.login(username="sec4admin", password="password123")
        r_dash = self.client.get(reverse("saves:dashboard"))
        self.assertEqual(r_dash.status_code, 302)
        self.assertIn(reverse("saves:totp_verify"), r_dash["Location"])

        # Código errado mantém bloqueado
        r_wrong = self.client.post(reverse("saves:totp_verify"), {"code": "000000"})
        self.assertEqual(r_wrong.status_code, 200)

        # Código de recuperação válido destrava a sessão e é consumido (uso único)
        rec = recovery_codes[0]
        r_rec = self.client.post(reverse("saves:totp_verify"), {"code": rec})
        self.assertEqual(r_rec.status_code, 302)
        self.assertEqual(self.client.session.get(TOTP_SESSION_KEY), self.user.pk)
        self.assertEqual(self.client.get(reverse("saves:dashboard")).status_code, 200)

        # Tentar reutilizar o mesmo código de recuperação falha
        sess = self.client.session
        sess.pop(TOTP_SESSION_KEY, None)
        sess.save()
        r_rec_again = self.client.post(reverse("saves:totp_verify"), {"code": rec})
        self.assertEqual(r_rec_again.status_code, 200)

        # Usa segundo código de recuperação para destravar e criar usuário somente leitura
        self.assertEqual(
            self.client.post(reverse("saves:totp_verify"), {"code": recovery_codes[1]}).status_code,
            302,
        )

        # 3. Cria usuário Somente Leitura e verifica RBAC
        r_u = self.client.post(
            reverse("saves:panel_user_create"),
            {"username": "familia", "password": "readonly123", "role": "readonly"},
        )
        self.assertEqual(r_u.status_code, 302)

        self.client.logout()
        self.client.login(username="familia", password="readonly123")
        # Pode navegar no dashboard e segurança (próprio 2FA)
        self.assertEqual(self.client.get(reverse("saves:dashboard")).status_code, 200)
        self.assertEqual(self.client.get(reverse("saves:security_hub")).status_code, 200)
        # Bloqueado com HTTP 403 em configurações, revelar senha, criar dispositivo e criar token
        self.assertEqual(self.client.get(reverse("saves:settings_hub")).status_code, 403)
        self.assertEqual(
            self.client.post(reverse("saves:connect_reveal_password")).status_code, 403
        )
        self.assertEqual(
            self.client.post(reverse("saves:device_create"), {"name": "hack"}).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                reverse("saves:api_token_create"), {"name": "t", "scopes": ["scan"]}
            ).status_code,
            403,
        )

    def test_audit_events_recorded_and_filterable_in_security_hub(self):
        from saves.models import AuditEvent

        # Ações sensíveis geram AuditEvent
        self.assertEqual(
            self.client.post(reverse("saves:connect_reveal_password")).status_code, 200
        )
        g = Game.objects.create(name="Chrono", canonical_key="chrono", platform="SNES")
        self.assertEqual(
            self.client.post(
                reverse("saves:game_rename", args=[g.pk]), {"name": "Chrono Trigger"}
            ).status_code,
            302,
        )
        self.assertTrue(
            AuditEvent.objects.filter(
                action=AuditEvent.Action.REVEAL_PASSWORD, actor_username="sec4admin"
            ).exists()
        )
        self.assertTrue(
            AuditEvent.objects.filter(
                action=AuditEvent.Action.GAME_RENAME, target="Chrono Trigger"
            ).exists()
        )

        # Tela Segurança & Auditoria exibe e filtra os eventos
        sec_resp = self.client.get(
            f"{reverse('saves:security_hub')}?action={AuditEvent.Action.GAME_RENAME}"
        )
        self.assertEqual(sec_resp.status_code, 200)
        self.assertContains(sec_resp, "Chrono Trigger")

    def test_app_setting_secrets_encrypted_at_rest_and_reencrypt_legacy(self):
        from saves.models import AppSetting
        from saves.services.crypto import is_encrypted_secret
        from saves.services.runtime_settings import (
            count_plaintext_secrets,
            get_setting,
            save_runtime_settings,
        )

        changed, errors = save_runtime_settings(
            {
                "setting_TELEGRAM_BOT_TOKEN": "123456:SECRET-BOT-TOKEN",
                "setting_STEAMGRIDDB_API_KEY": "sgdb-super-secret-999",
                "setting_SCAN_ASYNC_ENABLED": "1",
                "setting_RATE_LIMIT_ENABLED": "1",
            }
        )
        self.assertEqual(errors, [])
        self.assertEqual(changed, 2)

        row_tg = AppSetting.objects.get(key="TELEGRAM_BOT_TOKEN")
        self.assertTrue(is_encrypted_secret(row_tg.value))
        self.assertNotIn("SECRET-BOT-TOKEN", row_tg.value)
        self.assertEqual(get_setting("TELEGRAM_BOT_TOKEN"), "123456:SECRET-BOT-TOKEN")
        self.assertEqual(get_setting("STEAMGRIDDB_API_KEY"), "sgdb-super-secret-999")

        # Simula segredo legado salvo em texto plano e migra pelo botão de re-criptografia
        AppSetting.objects.create(key="NTFY_TOKEN", value="legacy-plain-ntfy")
        self.assertEqual(count_plaintext_secrets(), 1)
        resp = self.client.post(reverse("saves:security_reencrypt_secrets"))
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(count_plaintext_secrets(), 0)
        row_ntfy = AppSetting.objects.get(key="NTFY_TOKEN")
        self.assertTrue(is_encrypted_secret(row_ntfy.value))
        self.assertEqual(get_setting("NTFY_TOKEN"), "legacy-plain-ntfy")


class Section5OpsApiMetricsBackupTests(TestCase):
    """Cobre todos os 8 itens da Seção 5 de melhorias.md (Arquitetura, Confiabilidade, Backup e Operação)."""

    def setUp(self):
        import tempfile

        self.tmp_root = Path(tempfile.mkdtemp(prefix="memcard-sec5-saves-"))
        self.tmp_data = Path(tempfile.mkdtemp(prefix="memcard-sec5-data-"))
        (self.tmp_root / "retroarch").mkdir(parents=True, exist_ok=True)
        (self.tmp_root / "jksv").mkdir(parents=True, exist_ok=True)
        User = get_user_model()
        self.user = User.objects.create_superuser(
            username="sec5admin", email="sec5@example.com", password="password123"
        )
        self.client.login(username="sec5admin", password="password123")
        self.override = override_settings(
            SAVES_ROOT=self.tmp_root,
            DATA_DIR=self.tmp_data,
            SNAPSHOT_ARCHIVE_DIR=self.tmp_data / "snapshots",
            SCAN_LOCK_FILE=self.tmp_data / ".scan.lock",
            SCAN_ASYNC_ENABLED=False,
        )
        self.override.enable()

    def tearDown(self):
        import shutil

        self.override.disable()
        shutil.rmtree(self.tmp_root, ignore_errors=True)
        shutil.rmtree(self.tmp_data, ignore_errors=True)

    def test_persistent_background_job_queue_processing_and_recovery(self):
        from saves.models import BackgroundJob
        from saves.services.jobs import (
            enqueue_job,
            process_pending_jobs,
            recover_stale_running_jobs,
        )

        # Simula container memcard-scanner vivo via heartbeat para que enqueue deixe PENDING
        (self.tmp_data / ".scanner-heartbeat").touch()
        p = self.tmp_root / "retroarch" / "saves" / "Snes9x" / "EarthBound.srm"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"EB-SAVE-DATA-" * 16)

        with override_settings(SCAN_ASYNC_ENABLED=True):
            started, _msg, job = enqueue_job(
                BackgroundJob.JobType.SCAN, {"full": False}, dedupe_running=True
            )
            self.assertTrue(started)
            self.assertIsNotNone(job)
            self.assertEqual(job.status, BackgroundJob.Status.PENDING)

            # Deduplicação impede segundo job igual enquanto pendente
            started2, _msg2, _ = enqueue_job(
                BackgroundJob.JobType.SCAN, {"full": False}, dedupe_running=True
            )
            self.assertFalse(started2)

        processed = process_pending_jobs(limit=5)
        self.assertEqual(processed, 1)
        job.refresh_from_db()
        self.assertEqual(job.status, BackgroundJob.Status.OK)
        self.assertEqual(job.progress_pct, 100)
        self.assertIn("Varredura", job.result_summary)

        # Recuperação de job preso em RUNNING após reinício do worker
        stuck = BackgroundJob.objects.create(
            job_type=BackgroundJob.JobType.PRUNE,
            status=BackgroundJob.Status.RUNNING,
        )
        self.assertEqual(recover_stale_running_jobs(), 1)
        stuck.refresh_from_db()
        self.assertEqual(stuck.status, BackgroundJob.Status.PENDING)

        # Endpoint /scans/jobs/ retorna lista JSON
        j_resp = self.client.get(reverse("saves:jobs_status"))
        self.assertEqual(j_resp.status_code, 200)
        self.assertTrue(j_resp.json()["ok"])
        self.assertGreaterEqual(len(j_resp.json()["jobs"]), 2)

    def test_rest_api_v1_endpoints_and_token_auth(self):
        from saves.services.audit import create_api_token

        p = self.tmp_root / "retroarch" / "saves" / "mGBA" / "Metroid Fusion.srm"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"METROID-FUSION-SAVE-" * 8)
        scan_saves(self.tmp_root)
        game = Game.objects.get(name="Metroid Fusion")

        _tok, raw_tok = create_api_token(
            name="HomeAssistant", scopes=["readonly"], created_by=self.user
        )
        self.client.logout()

        # Sem autenticação -> 401
        self.assertEqual(self.client.get(reverse("saves:api_v1_games")).status_code, 401)

        headers = {"HTTP_AUTHORIZATION": f"Bearer {raw_tok}"}
        idx = self.client.get(reverse("saves:api_v1_index"), **headers)
        self.assertEqual(idx.status_code, 200)
        self.assertEqual(idx.json()["api"], "memcard-v1")

        games_r = self.client.get(reverse("saves:api_v1_games"), **headers)
        self.assertEqual(games_r.status_code, 200)
        self.assertEqual(games_r.json()["total"], 1)
        self.assertEqual(games_r.json()["games"][0]["name"], "Metroid Fusion")

        detail_r = self.client.get(reverse("saves:api_v1_game_detail", args=[game.pk]), **headers)
        self.assertEqual(detail_r.status_code, 200)
        self.assertEqual(len(detail_r.json()["versions"]), 1)

        for url_name in (
            "saves:api_v1_conflicts",
            "saves:api_v1_storage",
            "saves:api_v1_agents",
            "saves:api_v1_jobs",
        ):
            r = self.client.get(reverse(url_name), **headers)
            self.assertEqual(r.status_code, 200, url_name)
            self.assertTrue(r.json()["ok"])

    def test_backup_and_restore_scripts_plus_stale_backup_alert(self):
        import json
        import shutil
        import sqlite3
        import subprocess
        import tempfile

        from saves.services.maintenance import (
            backup_age_hours,
            check_backup_stale_alert,
            read_backup_status,
        )

        # Alerta de backup atrasado/ausente dispara quando BACKUP_DEST está configurado
        sent_messages: list[str] = []
        with override_settings(BACKUP_DEST="/tmp/dest-fake", BACKUP_MAX_AGE_HOURS=24):
            with patch(
                "saves.services.notifications.send_notification",
                side_effect=lambda msg, **kw: sent_messages.append(msg) or True,
            ):
                self.assertTrue(check_backup_stale_alert(force=True))
                self.assertEqual(len(sent_messages), 1)
                self.assertIn("Backup Externo", sent_messages[0])

        with override_settings(BACKUP_DEST="", BACKUP_REQUIRED=True):
            with patch(
                "saves.services.notifications.send_notification",
                side_effect=lambda msg, **kw: sent_messages.append(msg) or True,
            ):
                self.assertTrue(check_backup_stale_alert(force=True))
                self.assertIn("BACKUP_DEST está vazio", sent_messages[-1])

        # Se rclone estiver disponível no host, testa backup-server.sh + restore-server.sh de ponta a ponta
        if shutil.which("rclone"):
            repo_root = Path(__file__).resolve().parents[2]
            backup_sh = repo_root / "scripts" / "backup-server.sh"
            restore_sh = repo_root / "scripts" / "restore-server.sh"
            dest_dir = Path(tempfile.mkdtemp(prefix="memcard-bkdest-"))
            restore_saves = Path(tempfile.mkdtemp(prefix="memcard-rsaves-"))
            restore_data = Path(tempfile.mkdtemp(prefix="memcard-rdata-"))
            self.addCleanup(lambda: shutil.rmtree(dest_dir, ignore_errors=True))
            self.addCleanup(lambda: shutil.rmtree(restore_saves, ignore_errors=True))
            self.addCleanup(lambda: shutil.rmtree(restore_data, ignore_errors=True))

            sample_save = self.tmp_root / "retroarch" / "saves" / "Snes9x" / "DRTest.srm"
            sample_save.parent.mkdir(parents=True, exist_ok=True)
            sample_save.write_bytes(b"DISASTER-RECOVERY-OK")
            (self.tmp_data / "snapshots" / "aa").mkdir(parents=True, exist_ok=True)
            (self.tmp_data / "snapshots" / "aa" / "blob").write_bytes(b"SNAP-BLOB")
            (self.tmp_data / "media" / "covers").mkdir(parents=True, exist_ok=True)
            (self.tmp_data / "media" / "covers" / "sample.jpg").write_bytes(b"MEDIA-COVER")
            db_path = self.tmp_data / "db.sqlite3"
            with sqlite3.connect(db_path) as db:
                db.execute("CREATE TABLE backup_probe (value TEXT)")
                db.execute("INSERT INTO backup_probe VALUES ('sqlite-backup-ok')")

            env_bk = os.environ.copy()
            env_bk["SAVES_DIR"] = str(self.tmp_root)
            env_bk["PANEL_DATA_DIR"] = str(self.tmp_data)
            env_bk["BACKUP_DEST"] = str(dest_dir)
            env_bk["ARCHIVE_KEEP_DAYS"] = "30"
            p_bk = subprocess.run(
                ["bash", str(backup_sh)], env=env_bk, capture_output=True, text=True, check=False
            )
            self.assertEqual(p_bk.returncode, 0, p_bk.stderr)
            st = read_backup_status()
            self.assertIsNotNone(st)
            self.assertEqual(st["status"], "ok")
            self.assertGreaterEqual(st["duration_seconds"], 0)
            self.assertLess(backup_age_hours(st), 1)
            self.assertEqual(
                (dest_dir / "current" / "panel" / "snapshots" / "aa" / "blob").read_bytes(),
                b"SNAP-BLOB",
            )
            self.assertEqual(
                (dest_dir / "current" / "panel" / "media" / "covers" / "sample.jpg").read_bytes(),
                b"MEDIA-COVER",
            )
            with sqlite3.connect(dest_dir / "current" / "panel" / "db.sqlite3") as db:
                self.assertEqual(db.execute("PRAGMA quick_check").fetchone()[0], "ok")
                self.assertEqual(
                    db.execute("SELECT value FROM backup_probe").fetchone()[0],
                    "sqlite-backup-ok",
                )

            # Backup recente OK não dispara alerta de atraso
            with override_settings(BACKUP_DEST=str(dest_dir), BACKUP_MAX_AGE_HOURS=24):
                self.assertFalse(check_backup_stale_alert(force=True))

            # DRY-RUN não deve criar os diretórios de destino da restauração.
            dry_saves = Path(tempfile.mkdtemp(prefix="memcard-rdry-saves-"))
            dry_data = Path(tempfile.mkdtemp(prefix="memcard-rdry-data-"))
            self.addCleanup(lambda: shutil.rmtree(dry_saves, ignore_errors=True))
            self.addCleanup(lambda: shutil.rmtree(dry_data, ignore_errors=True))
            dry_saves.rmdir()
            dry_data.rmdir()
            env_dry = os.environ.copy()
            env_dry["SAVES_DIR"] = str(dry_saves)
            env_dry["PANEL_DATA_DIR"] = str(dry_data)
            env_dry["BACKUP_DEST"] = str(dest_dir)
            p_dry = subprocess.run(
                ["bash", str(restore_sh), "--dry-run"],
                env=env_dry,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_dry.returncode, 0, p_dry.stderr)
            self.assertFalse(dry_saves.exists())
            self.assertFalse(dry_data.exists())

            # Restaura para diretórios limpos com restore-server.sh --yes
            env_rs = os.environ.copy()
            env_rs["SAVES_DIR"] = str(restore_saves)
            env_rs["PANEL_DATA_DIR"] = str(restore_data)
            env_rs["BACKUP_DEST"] = str(dest_dir)
            p_rs = subprocess.run(
                ["bash", str(restore_sh), "--yes"],
                env=env_rs,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_rs.returncode, 0, p_rs.stderr)
            self.assertEqual(
                (restore_saves / "retroarch" / "saves" / "Snes9x" / "DRTest.srm").read_bytes(),
                b"DISASTER-RECOVERY-OK",
            )
            self.assertEqual(
                (restore_data / "snapshots" / "aa" / "blob").read_bytes(),
                b"SNAP-BLOB",
            )
            self.assertEqual(
                (restore_data / "media" / "covers" / "sample.jpg").read_bytes(),
                b"MEDIA-COVER",
            )
            with sqlite3.connect(restore_data / "db.sqlite3") as db:
                self.assertEqual(db.execute("PRAGMA quick_check").fetchone()[0], "ok")

            # O backup gerenciado pode opcionalmente ler amostra e validar SQLite restaurado.
            from saves.services.maintenance import run_external_backup

            with override_settings(
                BACKUP_DEST=str(dest_dir),
                BACKUP_VERIFY_AFTER=True,
                BACKUP_ARCHIVE_KEEP_DAYS=0,
            ):
                verified = run_external_backup()
            self.assertTrue(verified["verified"])
            self.assertTrue(verified["sample_verified"])
            self.assertEqual(verified["sqlite_integrity"], "ok")
            self.assertGreaterEqual(verified["duration_seconds"], 0)

            # Valida também backup-status.json em caso de erro
            (self.tmp_data / "backup-status.json").write_text(
                json.dumps({"status": "error", "detail": "disk full"}), encoding="utf-8"
            )
            with override_settings(BACKUP_DEST=str(dest_dir), BACKUP_MAX_AGE_HOURS=24):
                with patch("saves.services.notifications.send_notification", return_value=True):
                    self.assertTrue(check_backup_stale_alert(force=True))

    def test_granular_notification_routing_direct_links_and_weekly_summary(self):
        from saves.services.notifications import notify_open_conflicts, send_weekly_summary

        g = Game.objects.create(name="Chrono Trigger", canonical_key="chrono", platform="SNES")
        c = Conflict.objects.create(
            game=g,
            relative_path="retroarch/saves/Snes9x/Chrono.srm",
            reason=Conflict.Reason.TWO_HASHES,
        )

        tg_calls: list[str] = []
        dc_calls: list[str] = []
        ntfy_calls: list[str] = []

        with override_settings(
            PANEL_PUBLIC_URL="https://saves.example.com",
            NOTIFY_TELEGRAM_EVENTS="conflict",
            NOTIFY_DISCORD_EVENTS="weekly,backup",
            NOTIFY_NTFY_EVENTS="none",
            WEEKLY_SUMMARY_ENABLED=True,
        ):
            with (
                patch(
                    "saves.services.notifications.send_telegram_message",
                    side_effect=lambda txt: tg_calls.append(txt) or True,
                ),
                patch(
                    "saves.services.notifications.send_discord_message",
                    side_effect=lambda txt: dc_calls.append(txt) or True,
                ),
                patch(
                    "saves.services.notifications.send_ntfy_message",
                    side_effect=lambda txt, **kw: ntfy_calls.append(txt) or True,
                ),
            ):
                sent = notify_open_conflicts()
                self.assertEqual(sent, 1)
                self.assertEqual(len(tg_calls), 1)
                self.assertIn(f"https://saves.example.com/conflicts/{c.pk}/", tg_calls[0])
                self.assertEqual(dc_calls, [])
                self.assertEqual(ntfy_calls, [])

                self.assertTrue(send_weekly_summary(force=True))
                self.assertEqual(len(dc_calls), 1)
                self.assertIn("Resumo Semanal", dc_calls[0])
                self.assertIn("https://saves.example.com/activity/", dc_calls[0])
                self.assertEqual(len(tg_calls), 1)
                self.assertEqual(ntfy_calls, [])

    def test_snapshot_verification_detects_wrong_database_reference(self):
        from saves.services.maintenance import verify_snapshots

        path = self.tmp_root / "retroarch/saves/Snes9x/Reference.srm"
        path.parent.mkdir(parents=True)
        path.write_bytes(b"valid content")
        scan_saves(self.tmp_root)
        version = SaveVersion.objects.get()
        version.sha256 = "0" * 64
        version.save(update_fields=["sha256"])
        report = verify_snapshots()
        self.assertFalse(report["ok"])
        self.assertEqual(report["corrupt_count"], 1)
        self.assertEqual(report["corrupt_blobs"][0]["expected"], "0" * 16)

    def test_verify_snapshots_detects_ok_corrupt_and_missing_blobs(self):
        from django.core.management import call_command
        from django.core.management.base import CommandError

        from saves.services.maintenance import read_snapshot_verify_status, verify_snapshots

        p = self.tmp_root / "retroarch" / "saves" / "Snes9x" / "BitRot.srm"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"HEALTHY-SAVE-DATA-BLOCK-" * 40)
        scan_saves(self.tmp_root)

        rep_ok = verify_snapshots()
        self.assertTrue(rep_ok["ok"])
        self.assertEqual(rep_ok["blobs_checked"], 1)
        self.assertEqual(rep_ok["blobs_ok"], 1)
        self.assertEqual(rep_ok["corrupt_count"], 0)
        self.assertEqual(rep_ok["blobs_found"], 1)
        self.assertGreaterEqual(rep_ok["duration_seconds"], 0)
        self.assertEqual(rep_ok["status"], "ok")
        self.assertIsNotNone(read_snapshot_verify_status())

        # Corrompe o arquivo físico do snapshot simulando bit rot
        ver = SaveVersion.objects.get(relative_path="retroarch/saves/Snes9x/BitRot.srm")
        blob_path = self.tmp_data / "snapshots" / ver.archived_path
        raw_blob = bytearray(blob_path.read_bytes())
        raw_blob[-1] ^= 0xFF
        blob_path.write_bytes(bytes(raw_blob))

        rep_bad = verify_snapshots()
        self.assertFalse(rep_bad["ok"])
        self.assertEqual(rep_bad["corrupt_count"], 1)

        with self.assertRaises(CommandError):
            call_command("verify_snapshots")

        zstd_unreadable = self.tmp_data / "snapshots" / "bb" / f"{'a' * 64}.zst"
        zstd_unreadable.parent.mkdir(parents=True, exist_ok=True)
        zstd_unreadable.write_bytes(b"not-a-valid-zstd-frame")
        rep_zstd = verify_snapshots()
        self.assertFalse(rep_zstd["ok"])
        self.assertTrue(any(item["path"].endswith(".zst") for item in rep_zstd["corrupt_blobs"]))

        blob_path.unlink()
        rep_missing = verify_snapshots()
        self.assertFalse(rep_missing["ok"])
        self.assertEqual(rep_missing["missing_count"], 1)
        self.assertEqual(rep_missing["status"], "error")

    def test_snapshot_verification_interruption_lock_and_recovery(self):
        from saves.services.maintenance import (
            _snapshot_verification_lock,
            read_snapshot_verify_status,
            verify_snapshots,
        )

        save_path = self.tmp_root / "retroarch/saves/Snes9x/Interrupted.srm"
        save_path.parent.mkdir(parents=True, exist_ok=True)
        save_path.write_bytes(b"INTERRUPTION-RECOVERY")
        scan_saves()

        with patch(
            "saves.services.maintenance.read_blob_bytes",
            side_effect=KeyboardInterrupt,
        ):
            with self.assertRaises(KeyboardInterrupt):
                verify_snapshots()
        self.assertEqual(read_snapshot_verify_status()["status"], "running")

        recovered = verify_snapshots()
        self.assertTrue(recovered["ok"])
        self.assertEqual(recovered["status"], "ok")

        with _snapshot_verification_lock() as acquired:
            self.assertTrue(acquired)
            skipped = verify_snapshots()
            self.assertTrue(skipped["skipped"])
            self.assertEqual(skipped["status"], "skipped")

    def test_gc_management_command_requires_confirmation_and_audits(self):
        from django.core.management import call_command
        from django.core.management.base import CommandError

        from saves.models import AuditEvent

        orphan = self.tmp_data / "snapshots" / "cc" / ("c" * 64)
        orphan.parent.mkdir(parents=True, exist_ok=True)
        orphan.write_bytes(b"orphaned-snapshot")
        with self.assertRaises(CommandError):
            call_command("gc_snapshots")
        self.assertTrue(orphan.exists())

        call_command("gc_snapshots", dry_run=True)
        self.assertTrue(orphan.exists())
        call_command("gc_snapshots", confirm=True)
        self.assertFalse(orphan.exists())
        self.assertTrue(
            AuditEvent.objects.filter(
                action=AuditEvent.Action.STORAGE_MAINTENANCE,
                target="snapshot_gc_cli",
            ).exists()
        )

    def test_periodic_snapshot_verification_scheduling_and_notification_cooldown(self):
        import json
        from datetime import timedelta

        from saves.models import AlertState, BackgroundJob
        from saves.services.jobs import maybe_enqueue_periodic_snapshot_verification
        from saves.services.maintenance import verify_snapshots

        with override_settings(SNAPSHOT_VERIFY_INTERVAL_DAYS=7):
            with patch("saves.services.jobs.is_scanner_worker_alive", return_value=True):
                self.assertTrue(maybe_enqueue_periodic_snapshot_verification())
                self.assertFalse(maybe_enqueue_periodic_snapshot_verification())
                job = BackgroundJob.objects.get(job_type=BackgroundJob.JobType.VERIFY_SNAPSHOTS)
                job.delete()

            status_path = self.tmp_data / "snapshot-verify-status.json"
            status_path.write_text(
                json.dumps(
                    {
                        "status": "ok",
                        "checked_at": timezone.now().isoformat(),
                    }
                ),
                encoding="utf-8",
            )
            self.assertFalse(maybe_enqueue_periodic_snapshot_verification())
            status_path.write_text(json.dumps({"status": "running"}), encoding="utf-8")
            with patch("saves.services.jobs.is_scanner_worker_alive", return_value=True):
                self.assertTrue(maybe_enqueue_periodic_snapshot_verification())
                BackgroundJob.objects.filter(
                    job_type=BackgroundJob.JobType.VERIFY_SNAPSHOTS
                ).delete()

        save_path = self.tmp_root / "retroarch/saves/Snes9x/NotifyIntegrity.srm"
        save_path.parent.mkdir(parents=True, exist_ok=True)
        save_path.write_bytes(b"NOTIFICATION-CHECK")
        scan_saves()
        version = SaveVersion.objects.get(
            relative_path="retroarch/saves/Snes9x/NotifyIntegrity.srm"
        )
        blob_path = self.tmp_data / "snapshots" / version.archived_path
        blob_bytes = blob_path.read_bytes()
        blob_path.write_bytes(blob_bytes[:-1] + bytes([blob_bytes[-1] ^ 0xFF]))
        sent: list[str] = []
        with override_settings(SNAPSHOT_VERIFY_ALERT_COOLDOWN_HOURS=24):
            with patch(
                "saves.services.notifications.send_notification",
                side_effect=lambda text, **kwargs: sent.append(text) or True,
            ):
                failed = verify_snapshots(notify=True)
                self.assertFalse(failed["ok"])
                self.assertEqual(len(sent), 1)
                verify_snapshots(notify=True)
                self.assertEqual(len(sent), 1)

                AlertState.objects.filter(key="snapshot_verify").update(
                    last_sent_at=timezone.now() - timedelta(hours=25)
                )
                verify_snapshots(notify=True)
                self.assertEqual(len(sent), 2)

                blob_path.write_bytes(blob_bytes)
                AlertState.objects.filter(key="snapshot_verify").update(last_sent_at=timezone.now())
                recovered = verify_snapshots(notify=True)
                self.assertTrue(recovered["ok"])
                self.assertEqual(len(sent), 2)
                AlertState.objects.filter(key="snapshot_verify").update(
                    last_sent_at=timezone.now() - timedelta(hours=25)
                )
                verify_snapshots(notify=True)
                self.assertEqual(len(sent), 3)

    def test_cleanup_old_scan_runs_preserves_errors_and_optimizes_sqlite(self):
        from datetime import timedelta

        from saves.services.maintenance import cleanup_old_scan_runs, optimize_sqlite

        now = timezone.now()
        old_ok = ScanRun.objects.create(status=ScanRun.Status.OK)
        ScanRun.objects.filter(pk=old_ok.pk).update(started_at=now - timedelta(days=45))
        old_ok2 = ScanRun.objects.create(status=ScanRun.Status.OK)
        ScanRun.objects.filter(pk=old_ok2.pk).update(started_at=now - timedelta(days=40))
        recent_ok = ScanRun.objects.create(status=ScanRun.Status.OK)
        old_err = ScanRun.objects.create(status=ScanRun.Status.ERROR, error_message="falha")
        ScanRun.objects.filter(pk=old_err.pk).update(started_at=now - timedelta(days=60))

        deleted = cleanup_old_scan_runs(keep_days=30, keep_min=1)
        self.assertEqual(deleted, 2)
        self.assertTrue(ScanRun.objects.filter(pk=recent_ok.pk).exists())
        self.assertTrue(ScanRun.objects.filter(pk=old_err.pk).exists())
        self.assertTrue(optimize_sqlite())

    def test_prometheus_metrics_and_detailed_healthz(self):
        Game.objects.create(name="Zelda", canonical_key="zelda", platform="SNES")

        hz = self.client.get(reverse("saves:healthz"))
        self.assertEqual(hz.status_code, 200)
        hz_data = hz.json()
        self.assertEqual(hz_data["status"], "ok")
        self.assertTrue(hz_data["db_ok"])
        self.assertEqual(hz_data["games"], 1)
        self.assertIn("disk_free_bytes", hz_data)

        self.client.logout()
        with override_settings(METRICS_TOKEN=""):
            m_open = self.client.get(reverse("saves:metrics_prometheus"))
            self.assertEqual(m_open.status_code, 200)
            body = m_open.content.decode("utf-8")
            self.assertIn("memcard_games_total 1", body)
            self.assertIn("memcard_conflicts_open 0", body)
            self.assertIn("memcard_agents_online", body)

        with override_settings(METRICS_TOKEN="prom-secret-123"):
            self.assertEqual(self.client.get(reverse("saves:metrics_prometheus")).status_code, 401)
            m_auth = self.client.get(
                reverse("saves:metrics_prometheus"),
                HTTP_AUTHORIZATION="Bearer prom-secret-123",
            )
            self.assertEqual(m_auth.status_code, 200)
            self.assertIn("memcard_games_total 1", m_auth.content.decode("utf-8"))
            self.assertIn("memcard_scan_files_hashed_24h", m_auth.content.decode("utf-8"))
            self.assertIn("memcard_background_jobs_result_30d", m_auth.content.decode("utf-8"))
            self.assertIn("memcard_conflicts_open_by_reason", m_auth.content.decode("utf-8"))

    def test_scanner_telemetry_and_admin_operational_diagnostics(self):
        import json
        from unittest.mock import Mock

        from saves.models import BackgroundJob
        from saves.services.observability import build_operational_report

        (self.tmp_data / "snapshots").mkdir(exist_ok=True)
        (self.tmp_data / "media").mkdir(exist_ok=True)
        (self.tmp_data / "cache").mkdir(exist_ok=True)
        save_path = self.tmp_root / "retroarch" / "saves" / "Snes9x" / "Telemetry.srm"
        save_path.parent.mkdir(parents=True, exist_ok=True)
        save_bytes = b"telemetry-save-content"
        save_path.write_bytes(save_bytes)
        (self.tmp_root / "retroarch" / "logs").mkdir(parents=True, exist_ok=True)
        (self.tmp_root / "retroarch" / "logs" / "ignored.txt").write_text("not a save")

        run = scan_saves(self.tmp_root)
        self.assertEqual(run.files_seen, 1)
        self.assertEqual(run.files_hashed, 1)
        self.assertEqual(run.files_skipped, 0)
        self.assertEqual(run.files_ignored, 1)
        self.assertEqual(run.bytes_processed, len(save_bytes))

        now = timezone.now()
        job = BackgroundJob.objects.create(
            job_type=BackgroundJob.JobType.BACKUP,
            status=BackgroundJob.Status.OK,
            started_at=now - timedelta(seconds=8),
            finished_at=now,
        )
        self.assertEqual(job.status, BackgroundJob.Status.OK)

        with (
            override_settings(
                CACHE_DIR=self.tmp_data / "cache",
                MEDIA_ROOT=self.tmp_data / "media",
                DB_PATH=self.tmp_data / "db.sqlite3",
                SNAPSHOT_VERIFY_INTERVAL_DAYS=7,
                WEBDAV_USER="", WEBDAV_PASS="",
            ),
            patch.dict(os.environ, {"WEBDAV_INTERNAL_URL": "http://webdav:8080"}),
            patch(
                "saves.services.observability.requests.request",
                return_value=Mock(status_code=401),
            ) as webdav_probe,
            patch(
                "saves.services.observability.is_scanner_worker_alive",
                return_value=True,
            ),
        ):
            report = build_operational_report()
            self.assertEqual(report["webdav_status"], "ok")
            self.assertIn("files_hashed", report["metrics"]["scan_24h"])
            self.assertEqual(report["metrics"]["scan_24h"]["files_hashed"], 1)
            self.assertEqual(
                report["metrics"]["jobs"][BackgroundJob.JobType.BACKUP]["results_30d"][
                    BackgroundJob.Status.OK
                ],
                1,
            )
            webdav_probe.assert_called_once_with(
                "GET", "http://webdav:8080/",
                auth=None,
                timeout=(1.5, 1.5),
                allow_redirects=False,
                stream=True,
            )

            page = self.client.get(reverse("saves:operations_dashboard"))
            self.assertEqual(page.status_code, 200)
            self.assertContains(page, "Saúde do servidor")

            response = self.client.get(reverse("saves:diagnostics_api"))
            self.assertEqual(response.status_code, 200)
            payload = response.json()
            encoded = json.dumps(payload)
            self.assertNotIn(str(self.tmp_root), encoded)
            self.assertNotIn(str(self.tmp_data), encoded)
            self.assertNotIn("Telemetry.srm", encoded)
            self.assertEqual(payload["metrics"]["scan_24h"]["bytes_processed"], len(save_bytes))

        self.client.logout()
        self.assertEqual(self.client.get(reverse("saves:diagnostics_api")).status_code, 302)

    def test_operational_diagnostics_report_db_disk_webdav_and_scanner_failures(self):
        from django.db import OperationalError
        from requests import ConnectionError

        from saves.services.observability import build_operational_report

        with (
            override_settings(
                SAVES_ROOT=self.tmp_root / "missing-saves",
            ),
            patch.dict(os.environ, {"WEBDAV_INTERNAL_URL": "http://webdav:8080"}),
            patch(
                "saves.services.observability.connection.cursor",
                side_effect=OperationalError("database unavailable"),
            ),
            patch(
                "saves.services.observability.requests.request",
                side_effect=ConnectionError("offline"),
            ),
        ):
            report = build_operational_report()

        states = {check["name"]: check["status"] for check in report["checks"]}
        self.assertEqual(states["Banco de dados"], "error")
        self.assertEqual(states["Diretório de saves"], "error")
        self.assertEqual(states["WebDAV"], "error")
        self.assertEqual(states["Scanner"], "error")
        self.assertIsNone(report["metrics"])

    def test_operational_diagnostics_flags_low_disk(self):
        from saves.services.observability import build_operational_report

        with (
            override_settings(DISK_LOW_FREE_GB=10**9),
            patch(
                "saves.services.storage.get_disk_usage",
                return_value={"free": 1, "total": 10, "used": 9, "used_pct": 90.0},
            ),
            patch(
                "saves.services.observability.is_scanner_worker_alive",
                return_value=True,
            ),
            patch("saves.services.observability.requests.get") as webdav_probe,
        ):
            webdav_probe.return_value.status_code = 401
            report = build_operational_report()

        states = {check["name"]: check["status"] for check in report["checks"]}
        self.assertEqual(states["Espaço em disco"], "error")


class Section6PcSteamCloudTests(TestCase):
    """Cobre todos os 5 itens da Seção 6 de melhorias.md ('Steam Cloud' próprio para jogos de PC)."""

    def setUp(self):
        import tempfile

        self.tmp_root = Path(tempfile.mkdtemp(prefix="memcard-sec6-saves-"))
        self.tmp_data = Path(tempfile.mkdtemp(prefix="memcard-sec6-data-"))
        (self.tmp_root / "pc").mkdir(parents=True, exist_ok=True)
        (self.tmp_root / "jksv").mkdir(parents=True, exist_ok=True)
        User = get_user_model()
        self.user = User.objects.create_superuser(
            username="sec6admin", email="sec6@example.com", password="password123"
        )
        self.client.login(username="sec6admin", password="password123")
        self.override = override_settings(
            SAVES_ROOT=self.tmp_root,
            DATA_DIR=self.tmp_data,
            SNAPSHOT_ARCHIVE_DIR=self.tmp_data / "snapshots",
            SCAN_LOCK_FILE=self.tmp_data / ".scan.lock",
            ALLOW_RESTORE=True,
            WEBDAV_USER="memcard",
            WEBDAV_PASS="secret123",
        )
        self.override.enable()

    def tearDown(self):
        import shutil

        self.override.disable()
        shutil.rmtree(self.tmp_root, ignore_errors=True)
        shutil.rmtree(self.tmp_data, ignore_errors=True)

    def _load_pc_agent(self):
        import importlib.util
        import sys

        script_path = (
            Path(__file__).resolve().parents[1] / "saves" / "client_scripts" / "pc_save_sync.py"
        )
        spec = importlib.util.spec_from_file_location("pc_save_sync_sec6", script_path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
        return mod

    def test_pc_desktop_assistant_creates_and_runs_standalone_launcher(self):
        import json
        import os
        import shutil
        import subprocess
        import tempfile

        response = self.client.post(
            reverse("saves:connect_download", args=["pc-desktop-assistant"]),
        )
        self.assertEqual(response.status_code, 200)

        with tempfile.TemporaryDirectory(prefix="memcard-desktop-assistant-") as temp_dir:
            root = Path(temp_dir)
            home = root / "home with spaces"
            config_dir = home / ".config" / "memcard-pc-sync"
            bin_dir = home / ".local" / "bin"
            fake_bin = root / "bin"
            exe = root / "game files" / "Test Game.exe"
            wine_prefix = root / "wine prefix"
            config_dir.mkdir(parents=True)
            bin_dir.mkdir(parents=True)
            fake_bin.mkdir()
            exe.parent.mkdir()
            wine_prefix.mkdir()
            exe.write_bytes(b"test executable")
            config = {
                "games": [
                    {
                        "name": "Test Game",
                        "launcher": "ludusavi",
                        "enabled": True,
                        "wrapped": False,
                        "save_dirs": [str(root / "save")],
                    }
                ]
            }
            config_path = config_dir / "config.json"
            config_path.write_text(json.dumps(config), encoding="utf-8")

            sync_bin = bin_dir / "memcard-pc-sync"
            sync_bin.write_text(
                "#!/bin/sh\n"
                'printf \'%s\\0\' "$@" > "$SYNC_CALL_LOG"\n'
                'while [ "$#" -gt 0 ] && [ "$1" != \'--\' ]; do shift; done\n'
                '[ "$#" -gt 0 ] && shift\n'
                'exec "$@"\n',
                encoding="utf-8",
            )
            sync_bin.chmod(0o755)
            wine_bin = fake_bin / "wine"
            wine_bin.write_text(
                '#!/bin/sh\nprintf \'%s\\0\' "$@" > "$WINE_CALL_LOG"\n',
                encoding="utf-8",
            )
            wine_bin.chmod(0o755)
            zenity = fake_bin / "zenity"
            zenity.write_text(
                "#!/bin/sh\n"
                'case "$1" in\n'
                "  --list) printf '%s\\n' 'Test Game' ;;\n"
                "  --file-selection) printf '%s\\n' \"$GAME_EXE\" ;;\n"
                "  --entry)\n"
                '    if [ ! -e "$ZENITY_ENTRY_COUNTER" ]; then\n'
                '      touch "$ZENITY_ENTRY_COUNTER"\n'
                "      printf '%s\\n' '--windowed --profile \"Profile One\"'\n"
                "    else\n"
                "      printf '%s\\n' \"$TEST_WINE_PREFIX\"\n"
                "    fi\n"
                "    ;;\n"
                "  *) exit 1 ;;\n"
                "esac\n",
                encoding="utf-8",
            )
            zenity.chmod(0o755)
            systemctl = fake_bin / "systemctl"
            systemctl.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            systemctl.chmod(0o755)

            env = os.environ.copy()
            env.update(
                {
                    "HOME": str(home),
                    "PATH": f"{fake_bin}:/usr/local/bin:/usr/bin:/bin",
                    "DISPLAY": ":test",
                    "GAME_EXE": str(exe),
                    "TEST_WINE_PREFIX": str(wine_prefix),
                    "ZENITY_ENTRY_COUNTER": str(root / "zenity-entry-counter"),
                    "SYNC_CALL_LOG": str(root / "sync-args"),
                    "WINE_CALL_LOG": str(root / "wine-args"),
                }
            )
            installer = root / "assistant.sh"
            installer.write_bytes(response.content)
            installer_result = subprocess.run(
                ["bash", str(installer)],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(
                installer_result.returncode,
                0,
                f"stdout={installer_result.stdout}\nstderr={installer_result.stderr}",
            )

            desktop = home / ".local" / "share" / "applications" / "memcard-test-game.desktop"
            launcher = home / ".local" / "bin" / "memcard-games" / "test-game.sh"
            self.assertTrue(desktop.is_file())
            self.assertTrue(launcher.is_file())
            validator = shutil.which("desktop-file-validate")
            if validator:
                subprocess.run([validator, str(desktop)], check=True)
            updated_config = json.loads(config_path.read_text(encoding="utf-8"))
            self.assertTrue(updated_config["games"][0]["wrapped"])
            self.assertEqual(updated_config["games"][0]["launcher"], "desktop")
            self.assertTrue(config_path.with_name("config.json.before-desktop").is_file())

            launch_result = subprocess.run(
                ["bash", str(launcher)],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(launch_result.returncode, 0, launch_result.stderr)
            sync_args = (root / "sync-args").read_bytes().split(b"\0")[:-1]
            wine_args = (root / "wine-args").read_bytes().split(b"\0")[:-1]
            self.assertEqual(
                sync_args,
                [
                    b"--game",
                    b"Test Game",
                    b"--wrap",
                    b"--",
                    b"env",
                    f"WINEPREFIX={wine_prefix}".encode(),
                    b"wine",
                    str(exe).encode(),
                    b"--windowed",
                    b"--profile",
                    b"Profile One",
                ],
            )
            self.assertEqual(
                wine_args,
                [str(exe).encode(), b"--windowed", b"--profile", b"Profile One"],
            )

    def test_pc_watch_map_excludes_wrapped_games(self):
        mod = self._load_pc_agent()
        wrapped = mod.PcGameEntry(
            name="Cuphead",
            save_dirs=[str(self.tmp_data / "cuphead")],
            wrapped=True,
        )
        manual = mod.PcGameEntry(
            name="Dolphin",
            save_dirs=[str(self.tmp_data / "dolphin")],
            wrapped=False,
        )
        disabled = mod.PcGameEntry(
            name="Disabled",
            save_dirs=[str(self.tmp_data / "disabled")],
            enabled=False,
        )

        watch_map = mod._build_watch_map([wrapped, manual, disabled])

        self.assertEqual(set(watch_map), {manual.slug})

    def test_pc_converged_sync_publishes_resolution_for_stale_conflict(self):
        import json
        import shutil

        mod = self._load_pc_agent()
        remote_dir = self.tmp_data / "converged-remote"
        remote_dir.mkdir()
        (remote_dir / "slot_0.sav").write_bytes(b"IDENTICAL-CUPHEAD-SAVE")
        local_dir = self.tmp_data / "converged-local"
        local_dir.mkdir()
        state_dir = self.tmp_data / "converged-state"
        game = mod.PcGameEntry(name="Cuphead", save_dirs=[str(local_dir)])
        pending = {
            "slug": game.slug,
            "game": game.name,
            "pc_folder": game.name,
            "local_hash": "old-local-hash",
            "remote_hash": "old-remote-hash",
            "pc_conflict_zip": "CONFLICT-cuphead-device.zip",
        }

        class FakeLudusavi:
            def backup(self, game_name: str, dest_root: Path):
                game_dir = dest_root / game_name
                game_dir.mkdir(parents=True, exist_ok=True)
                shutil.copy2(remote_dir / "slot_0.sav", game_dir / "slot_0.sav")

            def restore(self, game_name: str, src_root: Path):
                raise AssertionError("Converged sync must not restore either side.")

        class ConflictBackend:
            def __init__(self):
                self.root_files = {
                    f"{mod.REMOTE_CONFLICTS_DIR}/{game.slug}.json": json.dumps(pending).encode()
                }

            def pull_game_dir(self, game_name: str, dest_dir: Path) -> bool:
                shutil.copytree(remote_dir, dest_dir, dirs_exist_ok=True)
                return True

            def download_root_file(self, rel_name: str, dest: Path) -> bool:
                payload = self.root_files.get(rel_name)
                if payload is None:
                    return False
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(payload)
                return True

            def upload_root_file(self, src: Path, rel_name: str):
                self.root_files[rel_name] = src.read_bytes()

        backend = ConflictBackend()
        cfg = mod.PcSyncConfig(remote="memcard-pc:", state_dir=state_dir, games=[game])

        dry_result = mod.sync_pc_game(
            game,
            config=cfg,
            backend=backend,
            ludusavi=FakeLudusavi(),
            state={},
            dry_run=True,
        )
        self.assertEqual(dry_result.action, "up_to_date")
        self.assertNotIn(
            f"{mod.REMOTE_CONFLICTS_DIR}/{game.slug}.resolved.json",
            backend.root_files,
        )

        result = mod.sync_pc_game(
            game,
            config=cfg,
            backend=backend,
            ludusavi=FakeLudusavi(),
            state={},
        )

        self.assertEqual(result.action, "up_to_date")
        resolution = json.loads(
            backend.root_files[f"{mod.REMOTE_CONFLICTS_DIR}/{game.slug}.resolved.json"]
        )
        self.assertEqual(resolution["chosen_side"], "remote")
        self.assertEqual(resolution["resolution_reason"], "converged")

    def test_pc_runtime_logs_and_crash_dumps_do_not_cause_sync_conflicts(self):
        import zipfile

        mod = self._load_pc_agent()
        game_dir = self.tmp_data / "cuphead-backup"
        crash_dir = game_dir / "drive-0" / "home" / "user" / ".wine" / "Crashes"
        crash_dir.mkdir(parents=True)
        save_file = (
            game_dir
            / "drive-0"
            / "home"
            / "user"
            / ".wine"
            / "AppData"
            / "Roaming"
            / "Cuphead"
            / "slot_0.sav"
        )
        save_file.parent.mkdir(parents=True)
        save_file.write_bytes(b"VALID-CUPHEAD-SAVE")
        mapping = game_dir / "mapping.yaml"
        mapping.write_text("name: Cuphead\n", encoding="utf-8")
        output_log = (
            game_dir
            / "drive-0"
            / "home"
            / "user"
            / ".wine"
            / "AppData"
            / "LocalLow"
            / "Studio MDHR"
            / "Cuphead"
            / "output_log.txt"
        )
        output_log.parent.mkdir(parents=True)
        output_log.write_text("first session log", encoding="utf-8")
        (crash_dir / "error.log").write_text("crash details", encoding="utf-8")
        (crash_dir / "crash.dmp").write_bytes(b"diagnostic dump")

        initial_hash = mod.hash_ludusavi_game_dir(game_dir)
        mapping.write_text("name: Cuphead\nupdated: true\n", encoding="utf-8")
        output_log.write_text("different log from another launch", encoding="utf-8")
        (crash_dir / "error.log").write_text("new crash details", encoding="utf-8")

        self.assertEqual(mod.hash_ludusavi_game_dir(game_dir), initial_hash)
        self.assertIsNone(mod.check_backup_sanity(game_dir))

        archive_path = self.tmp_data / "cuphead.zip"
        mod.pack_dir_to_zip(game_dir, archive_path)
        with zipfile.ZipFile(archive_path) as archive:
            names = set(archive.namelist())
        self.assertIn("mapping.yaml", names)
        self.assertIn(save_file.relative_to(game_dir).as_posix(), names)
        self.assertNotIn(output_log.relative_to(game_dir).as_posix(), names)
        self.assertNotIn((crash_dir / "error.log").relative_to(game_dir).as_posix(), names)
        self.assertNotIn((crash_dir / "crash.dmp").relative_to(game_dir).as_posix(), names)

        save_file.write_bytes(b"VALID-CUPHEAD-SAVE-AFTER-PROGRESS")
        self.assertNotEqual(mod.hash_ludusavi_game_dir(game_dir), initial_hash)

    def test_pc_sync_pushes_local_save_when_remote_is_empty_despite_stale_baseline(self):
        import shutil
        import zipfile

        mod = self._load_pc_agent()
        local_dir = self.tmp_data / "local-empty-remote"
        local_dir.mkdir(parents=True, exist_ok=True)
        (local_dir / "save.dat").write_bytes(b"VALID-LOCAL-SAVE")
        state_dir = self.tmp_data / "stale-pc-state"
        self_root = self.tmp_data

        class FakeLudusavi:
            def backup(self, game_name: str, dest_root: Path):
                game_dir = dest_root / game_name
                game_dir.mkdir(parents=True, exist_ok=True)
                (game_dir / "mapping.yaml").write_text(f"name: {game_name}\n", encoding="utf-8")
                shutil.copy2(local_dir / "save.dat", game_dir / "save.dat")

            def restore(self, game_name: str, src_root: Path):
                raise AssertionError("An empty remote must not trigger restore.")

        class EmptyRemoteBackend:
            def __init__(self):
                self.root = self_root / "empty-remote"
                self.root.mkdir()

            def pull_game_dir(self, game_name: str, dest_dir: Path) -> bool:
                return False

            def push_game_dir(self, src_dir: Path, game_name: str):
                archive_path = self.root / game_name / (f"{game_name}_16-12-2026_19-52-41.zip")
                mod.pack_dir_to_zip(src_dir, archive_path)

        game = mod.PcGameEntry(
            name="Test Game",
            save_dirs=[str(local_dir)],
        )
        cfg = mod.PcSyncConfig(
            remote="memcard-pc:",
            state_dir=state_dir,
            games=[game],
        )
        local_hash = mod.hash_ludusavi_game_dir(local_dir)
        state = {
            "games": {
                game.slug: {
                    "last_synced_hash": local_hash,
                    "last_synced_at": "2026-12-01T00:00:00+00:00",
                }
            }
        }
        backend = EmptyRemoteBackend()

        result = mod.sync_pc_game(
            game,
            config=cfg,
            backend=backend,
            ludusavi=FakeLudusavi(),
            state=state,
        )

        self.assertEqual(result.action, "pushed")
        self.assertEqual(result.remote_hash, local_hash)
        archives = list((backend.root / game.name).glob("*.zip"))
        self.assertEqual(len(archives), 1)
        with zipfile.ZipFile(archives[0]) as archive:
            self.assertEqual(archive.namelist(), ["mapping.yaml", "save.dat"])
            self.assertEqual(archive.read("save.dat"), b"VALID-LOCAL-SAVE")

    def test_pc_sync_restores_remote_save_when_local_backup_is_empty_with_current_baseline(self):
        import shutil

        mod = self._load_pc_agent()
        remote_dir = self.tmp_data / "cuphead-remote"
        remote_dir.mkdir()
        (remote_dir / "slot_0.sav").write_bytes(b"REMOTE-CUPHEAD-PROGRESS")
        remote_hash = mod.hash_ludusavi_game_dir(remote_dir)
        local_dir = self.tmp_data / "cuphead-new-install"
        local_dir.mkdir()
        state_dir = self.tmp_data / "cuphead-state"
        game = mod.PcGameEntry(name="Cuphead", save_dirs=[str(local_dir)])
        restored: list[str] = []

        class FakeLudusavi:
            def backup(self, game_name: str, dest_root: Path):
                (dest_root / game_name).mkdir(parents=True, exist_ok=True)

            def restore(self, game_name: str, src_root: Path):
                source = src_root / game_name / "slot_0.sav"
                shutil.copy2(source, local_dir / source.name)
                restored.append(game_name)

        class ExistingRemoteBackend:
            def pull_game_dir(self, game_name: str, dest_dir: Path) -> bool:
                shutil.copytree(remote_dir, dest_dir, dirs_exist_ok=True)
                return True

        cfg = mod.PcSyncConfig(remote="memcard-pc:", state_dir=state_dir, games=[game])
        state = {
            "games": {
                game.slug: {
                    "last_synced_hash": remote_hash,
                    "last_synced_at": "2026-12-16T00:00:00+00:00",
                }
            }
        }

        result = mod.sync_pc_game(
            game,
            config=cfg,
            backend=ExistingRemoteBackend(),
            ludusavi=FakeLudusavi(),
            state=state,
        )

        self.assertEqual(result.action, "pulled")
        self.assertIn("não havia save local", result.detail)
        self.assertEqual(restored, ["Cuphead"])
        self.assertEqual((local_dir / "slot_0.sav").read_bytes(), b"REMOTE-CUPHEAD-PROGRESS")
        self.assertEqual(state["games"][game.slug]["last_synced_hash"], remote_hash)

    def test_pc_rclone_backend_stores_one_verified_timestamped_zip(self):
        import shutil
        import subprocess
        import zipfile

        mod = self._load_pc_agent()
        remote_root = self.tmp_data / "mock-webdav"
        game_name = "Test Game"
        remote_game_dir = remote_root / game_name
        remote_game_dir.mkdir(parents=True)
        (remote_game_dir / "legacy" / "nested").mkdir(parents=True)
        (remote_game_dir / "legacy" / "nested" / "old.dat").write_bytes(b"OLD-SAVE")
        src_dir = self.tmp_data / "ludusavi-test-game"
        (src_dir / "drive-0" / "saves").mkdir(parents=True)
        (src_dir / "mapping.yaml").write_text("name: Test Game\n", encoding="utf-8")
        (src_dir / "drive-0" / "saves" / "save.dat").write_bytes(b"CURRENT-SAVE")
        cache_dir = src_dir / "drive-0" / "AppData" / "Roaming" / "Test Game" / "CachedShaders"
        cache_dir.mkdir(parents=True)
        cache_file = cache_dir / "shader.cache"
        cache_file.write_bytes(b"REBUILDABLE-SHADER-CACHE" * 1000)
        save_hash = mod.hash_ludusavi_game_dir(src_dir)

        def fake_rclone(args, **kwargs):
            operation = args[1]
            if operation == "lsf":
                remote_path = args[-1].removeprefix("memcard-pc:")
                directory = remote_root / remote_path.strip("/")
                if not directory.is_dir():
                    return subprocess.CompletedProcess(
                        args, 1, stdout="", stderr="directory not found"
                    )
                recursive = "--recursive" in args
                files = sorted(
                    path.relative_to(directory).as_posix()
                    for path in directory.rglob("*")
                    if path.is_file() and (recursive or path.parent == directory)
                )
                return subprocess.CompletedProcess(
                    args, 0, stdout="".join(f"{p}\n" for p in files), stderr=""
                )
            if operation == "copyto":
                source, destination = args[-2:]
                if source.startswith("memcard-pc:"):
                    source_path = remote_root / source.removeprefix("memcard-pc:").lstrip("/")
                    Path(destination).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source_path, destination)
                else:
                    destination_path = remote_root / destination.removeprefix("memcard-pc:").lstrip(
                        "/"
                    )
                    destination_path.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, destination_path)
                return subprocess.CompletedProcess(args, 0, stdout="", stderr="")
            if operation == "deletefile":
                remote_path = args[2].removeprefix("memcard-pc:")
                (remote_root / remote_path.lstrip("/")).unlink()
                return subprocess.CompletedProcess(args, 0, stdout="", stderr="")
            if operation == "sync":
                source, destination = args[-2:]
                source_path = remote_root / source.removeprefix("memcard-pc:").strip("/")
                shutil.copytree(source_path, destination, dirs_exist_ok=True)
                return subprocess.CompletedProcess(args, 0, stdout="", stderr="")
            raise AssertionError(f"Unexpected rclone operation: {args}")

        backend = mod.RclonePcBackend("memcard-pc:")
        with patch.object(mod.subprocess, "run", side_effect=fake_rclone):
            backend.push_game_dir(src_dir, game_name)
            archives = list(remote_game_dir.glob("*.zip"))
            self.assertEqual(len(archives), 1)
            self.assertRegex(
                archives[0].name,
                r"^Test Game_\d{2}-\d{2}-\d{4}_\d{2}-\d{2}-\d{2}\.zip$",
            )
            self.assertEqual((remote_game_dir / "legacy" / "nested" / "old.dat").read_bytes(), b"OLD-SAVE")
            with zipfile.ZipFile(archives[0]) as archive:
                self.assertFalse(
                    any("cachedshaders" in name.lower() for name in archive.namelist())
                )
            cache_file.write_bytes(b"DIFFERENT-REBUILT-CACHE")
            self.assertEqual(mod.hash_ludusavi_game_dir(src_dir), save_hash)
            cache_file.write_bytes(b"REBUILDABLE-SHADER-CACHE" * 1000)

            restored = self.tmp_data / "restored-game"
            self.assertTrue(backend.pull_game_dir(game_name, restored))
            self.assertEqual(
                mod.hash_ludusavi_game_dir(restored),
                mod.hash_ludusavi_game_dir(src_dir),
            )

            legacy_alias = remote_root / "Test: Game"
            legacy_file = legacy_alias / "drive-0" / "old-save.dat"
            legacy_file.parent.mkdir(parents=True)
            legacy_file.write_bytes(b"LEGACY-ALIAS-SAVE")
            backend.pull_game_dir(game_name, self.tmp_data / "second-read")
            self.assertEqual(legacy_file.read_bytes(), b"LEGACY-ALIAS-SAVE")
            self.assertEqual(len(list(remote_game_dir.glob("*.zip"))), 1)

    def test_pc_zip_extraction_rejects_path_traversal(self):
        import zipfile

        mod = self._load_pc_agent()
        archive_path = self.tmp_data / "unsafe-save.zip"
        with zipfile.ZipFile(archive_path, "w") as archive:
            archive.writestr("../outside.dat", b"unsafe")

        with self.assertRaisesRegex(ValueError, "Caminho inválido"):
            mod.extract_game_zip(archive_path, self.tmp_data / "extracted")
        self.assertFalse((self.tmp_data / "outside.dat").exists())

    def test_pc_save_sync_wrap_offline_sanity_and_panel_conflict_resolution(self):
        import shutil
        import zipfile

        mod = self._load_pc_agent()
        pc_remote = self.tmp_root / "pc"
        local_save_dir = self.tmp_data / "local-hollow"
        local_save_dir.mkdir(parents=True, exist_ok=True)
        state_dir = self.tmp_data / "pc-state"

        class FakeLudusavi:
            def __init__(self, save_root: Path):
                self.save_root = save_root

            def backup(self, game_name: str, dest_root: Path):
                gdir = dest_root / game_name
                gdir.mkdir(parents=True, exist_ok=True)
                (gdir / "mapping.yaml").write_text("name: Hollow Knight\n", encoding="utf-8")
                for f in self.save_root.glob("*"):
                    if f.is_file():
                        shutil.copy2(f, gdir / f.name)

            def restore(self, game_name: str, src_root: Path):
                gdir = src_root / game_name
                for f in gdir.glob("*"):
                    if f.is_file() and f.name != "mapping.yaml":
                        shutil.copy2(f, self.save_root / f.name)

        class LocalPcBackend:
            def __init__(self, root: Path):
                self.root = root
                self.offline = False

            def pull_game_dir(self, game_name: str, dest_dir: Path) -> bool:
                if self.offline:
                    raise ConnectionError("connection refused")
                src = self.root / game_name
                if not src.is_dir():
                    return False
                archives = sorted(
                    (
                        archive
                        for archive in src.glob("*.zip")
                        if mod._pc_archive_datetime(archive.name, game_name)
                    ),
                    key=lambda archive: mod._pc_archive_datetime(archive.name, game_name),
                )
                if archives:
                    mod.extract_game_zip(archives[-1], dest_dir)
                else:
                    shutil.copytree(src, dest_dir, dirs_exist_ok=True)
                return True

            def push_game_dir(self, src_dir: Path, game_name: str):
                if self.offline:
                    raise ConnectionError("connection refused")
                dst = self.root / game_name
                dst.mkdir(parents=True, exist_ok=True)
                archive_name = mod._pc_archive_name(
                    game_name,
                    now=mod.datetime(2026, 12, 16, 19, 52, 41),
                    sequence=len(list(dst.glob("*.zip"))),
                )
                mod.pack_dir_to_zip(src_dir, dst / archive_name)
                for entry in list(dst.iterdir()):
                    if entry.is_dir():
                        shutil.rmtree(entry)
                    elif entry.suffix.lower() != ".zip":
                        entry.unlink()

            def upload_root_file(self, src: Path, rel_name: str):
                dst = self.root / rel_name
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)

            def download_root_file(self, rel_name: str, dest: Path) -> bool:
                src = self.root / rel_name
                if not src.is_file():
                    return False
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dest)
                return True

        backend = LocalPcBackend(pc_remote)
        ludusavi = FakeLudusavi(local_save_dir)
        game = mod.PcGameEntry(
            name="Hollow Knight",
            launcher="steam",
            app_id="367520",
            save_dirs=[str(local_save_dir)],
            wrapped=True,
        )
        cfg = mod.PcSyncConfig(
            remote="memcard-pc:",
            state_dir=state_dir,
            notify_on_sync=False,
            games=[game],
        )

        # Seed remote save
        remote_g = pc_remote / "Hollow Knight"
        remote_g.mkdir(parents=True, exist_ok=True)
        seed_dir = self.tmp_data / "seed"
        seed_dir.mkdir()
        (seed_dir / "user1.dat").write_bytes(b"CLOUD-SAVE-V1-" * 8)
        backend.push_game_dir(seed_dir, "Hollow Knight")

        def latest_remote_save() -> bytes:
            archive = max(
                remote_g.glob("*.zip"),
                key=lambda path: mod._pc_archive_datetime(path.name, "Hollow Knight"),
            )
            with zipfile.ZipFile(archive) as zf:
                return zf.read("user1.dat")

        state: dict = {}
        pre_sync = mod.sync_pc_game(
            game, config=cfg, backend=backend, ludusavi=ludusavi, state=state
        )
        self.assertEqual(pre_sync.action, "pulled", pre_sync.detail)

        def fake_game_run(cmd, check=False):
            # Jogo leu o save puxado da nuvem e gravou progresso novo
            self.assertTrue(
                (local_save_dir / "user1.dat").is_file(),
                msg=f"Remote snapshot contents: {latest_remote_save()!r}; state={state!r}",
            )
            self.assertEqual((local_save_dir / "user1.dat").read_bytes(), b"CLOUD-SAVE-V1-" * 8)
            (local_save_dir / "user1.dat").write_bytes(b"AFTER-SESSION-V2-" * 8)

            class _P:
                returncode = 0

            return _P()

        # 1. --wrap: pull -> executa jogo -> push -> telemetria publicada
        rc = mod.run_wrapped_game(
            game,
            ["hollow_knight"],
            config=cfg,
            backend=backend,
            ludusavi=ludusavi,
            state=state,
            runner=fake_game_run,
        )
        self.assertEqual(rc, 0)
        self.assertEqual(latest_remote_save(), b"AFTER-SESSION-V2-" * 8)
        self.assertTrue(all(path.suffix == ".zip" for path in remote_g.iterdir()))
        self.assertTrue(any((pc_remote / ".memcard-clients").glob("*.json")))

        # 2. Modo offline resiliente abre o jogo mesmo sem servidor
        backend.offline = True
        rc_off = mod.run_wrapped_game(
            game,
            ["hollow_knight"],
            config=cfg,
            backend=backend,
            ludusavi=ludusavi,
            state=state,
            runner=lambda cmd, check=False: type("_P", (), {"returncode": 0})(),
        )
        self.assertEqual(rc_off, 0)
        backend.offline = False

        # 3. Save Sanity Check bloqueia envio de save zerado
        (local_save_dir / "user1.dat").write_bytes(b"\x00" * 256)
        r_corrupt = mod.sync_pc_game(
            game, config=cfg, backend=backend, ludusavi=ludusavi, state=state, mode="push"
        )
        self.assertEqual(r_corrupt.action, "skipped_corrupt")

        # 4. Divergência multi-máquina -> conflito no painel -> resolução automática
        remote_update = self.tmp_data / "remote-update"
        remote_update.mkdir()
        (remote_update / "user1.dat").write_bytes(b"STEAM-DECK-SAVE-V3-" * 8)
        backend.push_game_dir(remote_update, "Hollow Knight")
        (local_save_dir / "user1.dat").write_bytes(b"DESKTOP-PC-SAVE-V3-" * 8)
        r_conf = mod.sync_pc_game(
            game, config=cfg, backend=backend, ludusavi=ludusavi, state=state, mode="sync"
        )
        self.assertEqual(r_conf.action, "conflict")
        self.assertTrue((pc_remote / ".memcard-conflicts" / "hollow-knight.json").is_file())

        scan_saves(self.tmp_root)
        conflict = Conflict.objects.filter(
            reason=Conflict.Reason.PC_CONFLICT, resolved_at__isnull=True
        ).first()
        self.assertIsNotNone(conflict)
        remote_ver = conflict.versions.filter(is_deleted_copy=False).first()
        self.assertIsNotNone(remote_ver)

        # Usuário escolhe manter a versão remota (Steam Deck)
        res = self.client.post(
            reverse("saves:conflict_resolve", args=[conflict.pk]),
            {"chosen_version_id": str(remote_ver.pk), "action": "mark"},
        )
        self.assertEqual(res.status_code, 302)
        self.assertTrue(
            (pc_remote / ".memcard-conflicts" / "hollow-knight.resolved.json").is_file()
        )

        # Próximo sync aplica automaticamente a escolha do painel
        r_apply = mod.sync_pc_game(
            game, config=cfg, backend=backend, ludusavi=ludusavi, state=state, mode="sync"
        )
        self.assertEqual(r_apply.action, "pulled")
        self.assertEqual((local_save_dir / "user1.dat").read_bytes(), b"STEAM-DECK-SAVE-V3-" * 8)

    def test_pc_save_sync_auto_discovery_steam_heroic_lutris_and_ludusavi(self):
        import json
        import struct

        mod = self._load_pc_agent()
        # Mock Steam library
        steam_root = self.tmp_data / "Steam"
        (steam_root / "steamapps" / "compatdata" / "1245620").mkdir(parents=True, exist_ok=True)
        (steam_root / "steamapps" / "libraryfolders.vdf").write_text(
            f'"libraryfolders"\n{{\n  "0" {{ "path" "{steam_root}" }}\n}}\n',
            encoding="utf-8",
        )
        (steam_root / "steamapps" / "appmanifest_1245620.acf").write_text(
            '"AppState"\n{\n  "appid" "1245620"\n  "name" "Elden Ring"\n}\n',
            encoding="utf-8",
        )
        (steam_root / "steamapps" / "appmanifest_1030300.acf").write_text(
            '"AppState"\n{\n  "appid" "1030300"\n  "name" "Hollow Knight: Silksong"\n}\n',
            encoding="utf-8",
        )
        shortcuts_vdf = steam_root / "userdata" / "12345" / "config" / "shortcuts.vdf"
        shortcuts_vdf.parent.mkdir(parents=True)
        shortcut_app_id = 7654321
        shortcuts_vdf.write_bytes(
            b"\x00shortcuts\0"
            + b"\x00"
            + b"0\0"
            + b"\x01"
            + b"appname\0Hollow Knight Silksong\0"
            + b"\x02"
            + b"appid\0"
            + struct.pack("<i", shortcut_app_id)
            + b"\x08\x08"
        )

        # Mock Heroic
        heroic_dir = self.tmp_data / "heroic"
        (heroic_dir / "gog_store").mkdir(parents=True, exist_ok=True)
        (heroic_dir / "gog_store" / "installed.json").write_text(
            json.dumps({"installed": [{"appName": "witcher3", "title": "The Witcher 3"}]}),
            encoding="utf-8",
        )

        # Mock Lutris
        lutris_dir = self.tmp_data / "lutris"
        (lutris_dir / "games").mkdir(parents=True, exist_ok=True)
        (lutris_dir / "games" / "celeste.yml").write_text(
            "name: Celeste\nrunner: linux\n", encoding="utf-8"
        )

        fake_ludusavi_json = json.dumps(
            {
                "games": {
                    "Elden Ring": {"files": {"/saves/elden/ER0000.sl2": {"bytes": 100}}},
                    "Hollow Knight: Silksong": {
                        "files": {"/saves/silksong/save.dat": {"bytes": 200}}
                    },
                    "The Witcher 3": {"files": {"/saves/w3/save.sav": {"bytes": 200}}},
                    "Celeste": {"files": {"/saves/celeste/0.celeste": {"bytes": 50}}},
                }
            }
        )

        def fake_runner(cmd, **kw):
            return type("_P", (), {"returncode": 0, "stdout": fake_ludusavi_json, "stderr": ""})()

        found = mod.scan_installed_pc_games(
            steam_roots=[steam_root],
            heroic_dir=heroic_dir,
            lutris_dir=lutris_dir,
            runner=fake_runner,
        )
        by_name = {g.name: g for g in found}
        self.assertEqual(by_name["Elden Ring"].launcher, "steam")
        self.assertEqual(by_name["Elden Ring"].app_id, "1245620")
        self.assertEqual(by_name["Hollow Knight: Silksong"].launcher, "steam")
        self.assertEqual(
            by_name["Hollow Knight: Silksong"].app_ids,
            ["1030300", str(shortcut_app_id)],
        )
        self.assertEqual(by_name["The Witcher 3"].launcher, "heroic")
        self.assertEqual(by_name["Celeste"].launcher, "lutris")

    def test_pc_save_sync_launcher_wrappers_unwrap_and_argparse(self):
        import json

        mod = self._load_pc_agent()
        sync_bin = Path("/home/user/.local/bin/memcard-pc-sync")

        # Steam localconfig.vdf (incluindo sub-bloco aninhado "cloud" { ... })
        vdf = self.tmp_data / "localconfig.vdf"
        vdf.write_text(
            '"apps"\n{\n\t"1245620"\n\t{\n\t\t"LastPlayed"\t\t"1700000000"\n\t\t"cloud"\n\t\t{\n\t\t\t"last_sync_state"\t\t"synchronized"\n\t\t}\n\t}\n}\n',
            encoding="utf-8",
        )
        self.assertTrue(
            mod.wrap_steam_launch_options(
                vdf, app_id="1245620", game_name="Elden Ring", sync_bin=sync_bin
            )
        )
        self.assertTrue((self.tmp_data / "localconfig.vdf.memcard.bak").is_file())
        vdf_after = vdf.read_text(encoding="utf-8")
        self.assertIn("memcard-pc-sync", vdf_after)
        # Garante que LaunchOptions foi inserido ANTES do sub-bloco "cloud" (no nível raiz de 1245620)
        self.assertLess(vdf_after.index('"LaunchOptions"'), vdf_after.index('"cloud"'))
        # Idempotente
        self.assertFalse(
            mod.wrap_steam_launch_options(
                vdf, app_id="1245620", game_name="Elden Ring", sync_bin=sync_bin
            )
        )
        self.assertTrue(mod.unwrap_steam_launch_options(vdf, app_id="1245620"))
        self.assertNotIn("memcard-pc-sync", vdf.read_text(encoding="utf-8"))

        # Heroic GamesConfig JSON
        hjson = self.tmp_data / "witcher3.json"
        hjson.write_text(json.dumps({"witcher3": {"wrapperOptions": []}}), encoding="utf-8")
        self.assertTrue(
            mod.wrap_heroic_game_config(hjson, game_name="The Witcher 3", sync_bin=sync_bin)
        )
        self.assertIn("memcard-pc-sync", hjson.read_text(encoding="utf-8"))
        self.assertTrue(mod.unwrap_heroic_game_config(hjson))
        self.assertNotIn("memcard-pc-sync", hjson.read_text(encoding="utf-8"))

        # Lutris YAML
        lyml = self.tmp_data / "celeste.yml"
        lyml.write_text("name: Celeste\nsystem:\n  reset_desktop: false\n", encoding="utf-8")
        self.assertTrue(mod.wrap_lutris_game_config(lyml, game_name="Celeste", sync_bin=sync_bin))
        self.assertIn("memcard-pc-sync", lyml.read_text(encoding="utf-8"))
        self.assertTrue(mod.unwrap_lutris_game_config(lyml))
        self.assertNotIn("memcard-pc-sync", lyml.read_text(encoding="utf-8"))

        # Python 3.14 argparse help formatting
        help_text = mod.build_arg_parser().format_help()
        self.assertIn("--wrap", help_text)
        self.assertIn("%command%", help_text)

    def test_pc_save_sync_wrapper_toggle_can_target_only_one_game(self):
        mod = self._load_pc_agent()
        sync_bin = Path("/home/user/.local/bin/memcard-pc-sync")
        desktop_dir = self.tmp_data / "applications"
        desktop_dir.mkdir(parents=True, exist_ok=True)
        first = desktop_dir / "hollow-knight.desktop"
        second = desktop_dir / "celeste.desktop"
        first.write_text(
            "[Desktop Entry]\nName=Hollow Knight\nExec=/opt/hollow/start\nType=Application\n",
            encoding="utf-8",
        )
        second.write_text(
            "[Desktop Entry]\nName=Celeste\nExec=/opt/celeste/start\nType=Application\n",
            encoding="utf-8",
        )
        games = [mod.PcGameEntry(name="Hollow Knight"), mod.PcGameEntry(name="Celeste")]
        changed, _pending = mod.apply_wrappers_to_games(
            games[:1], sync_bin=sync_bin, desktop_dirs=(desktop_dir,), check_steam_running=False
        )
        self.assertEqual(changed, 1)
        self.assertIn(' --game "Hollow Knight" --wrap -- ', first.read_text(encoding="utf-8"))
        self.assertNotIn("memcard-pc-sync", second.read_text(encoding="utf-8"))

        removed = mod.remove_wrappers_from_games(
            [games[0]],
            desktop_dirs=(desktop_dir,),
            desktop_game_names={games[0].name},
        )
        self.assertEqual(removed, 1)
        self.assertNotIn("memcard-pc-sync", first.read_text(encoding="utf-8"))
        self.assertNotIn("memcard-pc-sync", second.read_text(encoding="utf-8"))

    def test_pc_save_sync_auto_wrap_all_launchers_and_desktop(self):
        mod = self._load_pc_agent()
        sync_bin = Path("/home/user/.local/bin/memcard-pc-sync")

        # A descoberta fica manual/sob demanda por padrão; o auto-wrap segue habilitado.
        cfg = mod.PcSyncConfig.from_dict({})
        self.assertFalse(cfg.auto_discover)
        self.assertTrue(cfg.auto_wrap)
        legacy_cfg = mod.PcSyncConfig.from_dict({"auto_discover": False})
        self.assertFalse(legacy_cfg.auto_discover)
        opt_in_cfg = mod.PcSyncConfig.from_dict(
            {"config_version": mod.PC_CONFIG_VERSION, "auto_discover": True}
        )
        self.assertTrue(opt_in_cfg.auto_discover)

        # Steam userdata localconfig.vdf
        steam_root = self.tmp_data / "Steam"
        vdf = steam_root / "userdata" / "12345" / "config" / "localconfig.vdf"
        vdf.parent.mkdir(parents=True, exist_ok=True)
        vdf.write_text(
            '"apps"\n{\n'
            '\t"1245620"\n\t{\n\t\t"LastPlayed"\t\t"1700000000"\n\t}\n'
            '\t"7654321"\n\t{\n\t\t"LastPlayed"\t\t"1700000000"\n\t}\n'
            "}\n",
            encoding="utf-8",
        )

        # Heroic/Epic sem arquivo prévio em GamesConfig/ (deve criar automaticamente)
        heroic_cfg = self.tmp_data / "heroic" / "GamesConfig" / "hades-epic.json"

        # Lutris YAML
        lutris_yml = self.tmp_data / "lutris" / "celeste.yml"
        lutris_yml.parent.mkdir(parents=True, exist_ok=True)
        lutris_yml.write_text("name: Celeste\nsystem:\n  reset_desktop: false\n", encoding="utf-8")

        # Jogo standalone de PC via atalho .desktop local
        desk_dir = self.tmp_data / "applications"
        desk_dir.mkdir(parents=True, exist_ok=True)
        desk_file = desk_dir / "hollow-knight.desktop"
        desk_file.write_text(
            "[Desktop Entry]\nName=Hollow Knight\nExec=/opt/HollowKnight/start.sh\nType=Application\n",
            encoding="utf-8",
        )

        games = [
            mod.PcGameEntry(
                name="Elden Ring",
                launcher="steam",
                app_id="1245620",
                app_ids=["1245620", "7654321"],
            ),
            mod.PcGameEntry(
                name="Hades", launcher="heroic", app_id="hades-epic", config_path=str(heroic_cfg)
            ),
            mod.PcGameEntry(
                name="Celeste", launcher="lutris", app_id="celeste", config_path=str(lutris_yml)
            ),
            mod.PcGameEntry(name="Hollow Knight", launcher="ludusavi"),
        ]

        changed, pending = mod.apply_wrappers_to_games(
            games,
            sync_bin=sync_bin,
            steam_roots=[steam_root],
            desktop_dirs=(desk_dir,),
            check_steam_running=False,
        )
        self.assertEqual(changed, 4)
        self.assertFalse(pending)
        self.assertTrue(all(g.wrapped for g in games))
        self.assertIn("memcard-pc-sync", vdf.read_text(encoding="utf-8"))
        self.assertEqual(vdf.read_text(encoding="utf-8").count("memcard-pc-sync"), 2)
        self.assertTrue(heroic_cfg.is_file())
        self.assertIn("memcard-pc-sync", heroic_cfg.read_text(encoding="utf-8"))
        self.assertIn("memcard-pc-sync", lutris_yml.read_text(encoding="utf-8"))
        self.assertIn("memcard-pc-sync", desk_file.read_text(encoding="utf-8"))

        # Reversão completa via remove_wrappers_from_games (--unwrap)
        removed = mod.remove_wrappers_from_games(
            games,
            steam_roots=[steam_root],
            desktop_dirs=(desk_dir,),
        )
        self.assertEqual(removed, 4)
        self.assertNotIn("memcard-pc-sync", vdf.read_text(encoding="utf-8"))
        self.assertNotIn("memcard-pc-sync", heroic_cfg.read_text(encoding="utf-8"))
        self.assertNotIn("memcard-pc-sync", lutris_yml.read_text(encoding="utf-8"))
        self.assertNotIn("memcard-pc-sync", desk_file.read_text(encoding="utf-8"))

        # ensure_ludusavi_roots adiciona Steam/Heroic faltantes em config.yaml (idempotente)
        lud_cfg = self.tmp_data / "ludusavi-config.yaml"
        lud_cfg.write_text(
            "---\nroots:\n  - store: lutris\n    path: /tmp/lutris\n",
            encoding="utf-8",
        )
        added = mod.ensure_ludusavi_roots(
            config_path=lud_cfg,
            steam_roots=[steam_root],
            heroic_dir=self.tmp_data / "heroic",
            lutris_dir=self.tmp_data / "lutris",
        )
        self.assertTrue(any(store == "steam" for store, _ in added))
        self.assertIn("store: steam", lud_cfg.read_text(encoding="utf-8"))
        # Segunda chamada é idempotente (não duplica)
        added_again = mod.ensure_ludusavi_roots(
            config_path=lud_cfg,
            steam_roots=[steam_root],
            heroic_dir=self.tmp_data / "heroic",
            lutris_dir=self.tmp_data / "lutris",
        )
        self.assertEqual(added_again, [])

    def test_pc_save_sync_safe_desktop_matching_guards(self):
        from saves.client_scripts import pc_save_sync as mod

        desk_dir = self.tmp_data / "safe-desktop"
        desk_dir.mkdir(parents=True, exist_ok=True)
        sync_bin = Path("/usr/local/bin/memcard-pc-sync")

        # 1) Nome abreviado/composto ("SuperWonders" -> "Super Mario Bros. Wonder") deve casar com segurança
        super_wonders = desk_dir / "superwonders.desktop"
        super_wonders.write_text(
            "[Desktop Entry]\nType=Application\nName=SuperWonders\n"
            "Exec=/home/user/Games/SuperWonders/SuperWonders.AppImage\nCategories=Game;\n",
            encoding="utf-8",
        )
        # 2) Sequências / jogos parecidos NÃO podem casar errado
        mario_64 = desk_dir / "mario64.desktop"
        mario_64.write_text(
            "[Desktop Entry]\nType=Application\nName=Super Mario 64\n"
            "Exec=/home/user/Games/Mario64/sm64.AppImage\nCategories=Game;\n",
            encoding="utf-8",
        )
        mario_odyssey = desk_dir / "odyssey.desktop"
        mario_odyssey.write_text(
            "[Desktop Entry]\nType=Application\nName=Super Mario Odyssey\n"
            "Exec=/home/user/Games/Odyssey/odyssey.AppImage\nCategories=Game;\n",
            encoding="utf-8",
        )
        # 3) Utilitário com nome parecido NÃO pode ser envolvido (Categories=Utility)
        utility_app = desk_dir / "superwonder-notes.desktop"
        utility_app.write_text(
            "[Desktop Entry]\nType=Application\nName=SuperWonders\n"
            "Exec=/usr/bin/superwonder-notes\nCategories=Utility;Office;\n",
            encoding="utf-8",
        )
        # 4) Subtítulo entre parênteses exato ("Ship of Harkinian") casa com segurança
        soh_desk = desk_dir / "soh.desktop"
        soh_desk.write_text(
            "[Desktop Entry]\nType=Application\nName=Ship of Harkinian\n"
            "Exec=/home/user/Games/SoH/soh.AppImage\nCategories=Game;\n",
            encoding="utf-8",
        )
        # 5) Atalho ambíguo disputado por 2 jogos ("Ocarina of Time") NÃO deve ser envolvido por nenhum dos dois
        oot_ambiguous = desk_dir / "oot.desktop"
        oot_ambiguous.write_text(
            "[Desktop Entry]\nType=Application\nName=Ocarina of Time\n"
            "Exec=/home/user/Games/OoT/oot.AppImage\nCategories=Game;\n",
            encoding="utf-8",
        )

        games = [
            mod.PcGameEntry(name="Super Mario Bros. Wonder", launcher="ludusavi"),
            mod.PcGameEntry(
                name="The Legend of Zelda: Ocarina of Time (Ship of Harkinian)",
                launcher="ludusavi",
            ),
            mod.PcGameEntry(
                name="The Legend of Zelda: Ocarina of Time (Longshot)",
                launcher="ludusavi",
            ),
        ]

        changed, _pending = mod.apply_wrappers_to_games(
            games,
            sync_bin=sync_bin,
            steam_roots=[],
            desktop_dirs=(desk_dir,),
            check_steam_running=False,
        )
        # Apenas SuperWonders e Ship of Harkinian devem ser envolvidos
        self.assertEqual(changed, 2)
        self.assertIn(
            '--game "Super Mario Bros. Wonder" --wrap --', super_wonders.read_text(encoding="utf-8")
        )
        self.assertIn(
            '--game "The Legend of Zelda: Ocarina of Time (Ship of Harkinian)" --wrap --',
            soh_desk.read_text(encoding="utf-8"),
        )
        # Nenhum dos falsos positivos ou ambíguos foi tocado
        self.assertNotIn("memcard-pc-sync", mario_64.read_text(encoding="utf-8"))
        self.assertNotIn("memcard-pc-sync", mario_odyssey.read_text(encoding="utf-8"))
        self.assertNotIn("memcard-pc-sync", utility_app.read_text(encoding="utf-8"))
        self.assertNotIn("memcard-pc-sync", oot_ambiguous.read_text(encoding="utf-8"))

        # 6) Conflito entre dois jogos disputando o mesmo atalho genérico (sem match exato) bloqueia ambos
        conflict_dir = self.tmp_data / "conflict-desktop"
        conflict_dir.mkdir(parents=True, exist_ok=True)
        shared_desk = conflict_dir / "oot.desktop"
        shared_desk.write_text(
            "[Desktop Entry]\nType=Application\nName=Ocarina of Time\n"
            "Exec=/home/user/Games/OoT/oot.AppImage\nCategories=Game;\n",
            encoding="utf-8",
        )
        conflict_games = [
            mod.PcGameEntry(name="The Legend of Zelda: Ocarina of Time (Ship of Harkinian)"),
            mod.PcGameEntry(name="The Legend of Zelda: Ocarina of Time (Longshot)"),
        ]
        changed_conflict, _ = mod.apply_wrappers_to_games(
            conflict_games,
            sync_bin=sync_bin,
            steam_roots=[],
            desktop_dirs=(conflict_dir,),
            check_steam_running=False,
        )
        self.assertEqual(changed_conflict, 0)
        self.assertNotIn("memcard-pc-sync", shared_desk.read_text(encoding="utf-8"))

    def test_pc_agent_publish_self_update_telemetry_and_watcher(self):
        import hashlib
        import json

        from django.core.management import call_command

        from saves.services.providers import (
            build_steam_cloud_game_map,
            read_all_client_statuses,
        )

        mod = self._load_pc_agent()
        # publish_agent publica em /pc/.memcard-agent/
        call_command("publish_agent")
        self.assertTrue((self.tmp_root / "pc" / ".memcard-agent" / "pc-save-sync.py").is_file())
        self.assertTrue((self.tmp_root / "pc" / ".memcard-agent" / "version.json").is_file())

        # Telemetria em /pc/.memcard-clients/ aparece em read_all_client_statuses e ativa badge Steam Cloud
        cdir = self.tmp_root / "pc" / ".memcard-clients"
        cdir.mkdir(parents=True, exist_ok=True)
        (cdir / "steam-deck.json").write_text(
            json.dumps(
                {
                    "device_id": "steam-deck",
                    "hostname": "steamdeck",
                    "os": "linux",
                    "agent_type": "pc-ludusavi",
                    "agent_version": mod.AGENT_VERSION,
                    "updated_at": timezone.now().isoformat(),
                    "games": {
                        "Hollow Knight": {
                            "jksv_folder": "Hollow Knight",
                            "wrapped": True,
                        }
                    },
                }
            ),
            encoding="utf-8",
        )
        clients = read_all_client_statuses()
        self.assertTrue(any(c["device_id"] == "steam-deck" and c["is_online"] for c in clients))
        sc_map = build_steam_cloud_game_map(clients)
        self.assertTrue(sc_map["hollow knight"]["has_wrapped"])

        # Self-update substitui cópia instalada quando versão sobe
        installed = self.tmp_data / "bin" / "memcard-pc-sync"
        installed.parent.mkdir(parents=True, exist_ok=True)
        installed.write_text("#!/usr/bin/env python3\nAGENT_VERSION = '1.0.0'\n", encoding="utf-8")
        new_src = b"#!/usr/bin/env python3\nAGENT_VERSION = '9.9.9'\n"

        class UpdBackend:
            def download_root_file(self, rel: str, dest: Path) -> bool:
                if rel.endswith("version.json"):
                    dest.write_text(
                        json.dumps(
                            {"version": "9.9.9", "sha256": hashlib.sha256(new_src).hexdigest()}
                        ),
                        encoding="utf-8",
                    )
                    return True
                if rel.endswith("pc-save-sync.py"):
                    dest.write_bytes(new_src)
                    return True
                return False

        ok, msg = mod.check_and_apply_self_update(backend=UpdBackend(), target_path=installed)
        self.assertTrue(ok, msg)
        self.assertEqual(installed.read_bytes(), new_src)

        # LocalDirWatcher detecta escrita real em pasta monitorada
        wdir = self.tmp_data / "watched-game"
        wdir.mkdir(parents=True, exist_ok=True)
        watcher = mod.LocalDirWatcher({"hollow-knight": [wdir]})
        try:
            (wdir / "save.dat").write_bytes(b"NEW-SAVE")
            dirty = watcher.wait_dirty_slugs(timeout_s=1.0)
            self.assertIn("hollow-knight", dirty)
        finally:
            watcher.close()

    def test_pc_sync_cross_platform_installers_and_agent_endpoint(self):
        import subprocess
        import tempfile

        # Endpoint público do agente PC + ?meta=1
        ag = self.client.get(reverse("saves:connect_pc_save_sync_agent"))
        self.assertEqual(ag.status_code, 200)
        self.assertIn("AGENT_VERSION", ag.content.decode("utf-8"))
        self.assertIn("X-MemCard-Agent-Version", ag)

        meta = self.client.get(f"{reverse('saves:connect_pc_save_sync_agent')}?meta=1")
        self.assertEqual(meta.status_code, 200)
        self.assertIn("sha256", meta.json())

        # Instaladores Linux/Steam Deck, Windows (.ps1), macOS e config JSON
        for artifact, expected_snippet, validate_bash in (
            ("pc-sync-all-in-one", "memcard-pc-sync-watch.service", True),
            ("pc-desktop-assistant", "zenity --file-selection", True),
            ("steam-rom-manager-script", "userConfigurations.json", True),
            ("pc-sync-windows", "Register-ScheduledTask", False),
            ("pc-sync-macos", "com.memcard.pc-sync.plist", True),
            ("pc-sync-config", '"remote": "memcard-pc:"', False),
        ):
            r = self.client.post(
                reverse("saves:connect_download", args=[artifact]),
                {
                    "origin": "http://192.168.0.81:8080",
                    "username": "memcard",
                    "password": "secret",
                },
            )
            self.assertEqual(r.status_code, 200, artifact)
            text = r.content.decode("utf-8")
            self.assertIn(expected_snippet, text, artifact)
            if artifact == "pc-sync-config":
                payload = json.loads(text)
                self.assertFalse(payload["auto_discover"])
                self.assertEqual(payload["config_version"], 2)
            if artifact == "pc-sync-windows":
                self.assertIn("Add-Member -NotePropertyName agent_url", text)
                self.assertIn("--mode sync", text)
                self.assertIn("Start-ScheduledTask -TaskName 'MemCardPcSync'", text)
            elif artifact in {"pc-sync-all-in-one", "pc-sync-macos"}:
                self.assertIn("config['agent_url'] = sys.argv[2]", text)
                self.assertIn("--mode sync", text)
            if artifact == "pc-sync-all-in-one":
                self.assertIn("Nice=19", text)
                self.assertIn("IOSchedulingClass=idle", text)
                self.assertIn(
                    "systemctl --user restart memcard-pc-sync-watch.service",
                    text,
                )
            if artifact == "pc-desktop-assistant":
                self.assertIn('--game "$GAME_NAME" --wrap --', text)
                self.assertIn("desktop-file-validate", text)
                self.assertNotIn("secret", text)
            if validate_bash:
                with tempfile.NamedTemporaryFile("w", suffix=".sh", delete=False) as tf:
                    tf.write(text)
                    tpath = Path(tf.name)
                try:
                    proc = subprocess.run(
                        ["bash", "-n", str(tpath)], capture_output=True, text=True, check=False
                    )
                    self.assertEqual(proc.returncode, 0, f"{artifact}: {proc.stderr}")
                finally:
                    tpath.unlink(missing_ok=True)

    def test_pc_watch_never_runs_periodic_autodiscover_and_throttles_steam_check(self):
        mod = self._load_pc_agent()
        cfg_path = self.tmp_data / "pc-watch-config.json"
        cfg_path.write_text(
            json.dumps(
                {
                    "config_version": mod.PC_CONFIG_VERSION,
                    "state_dir": str(self.tmp_data / "pc-watch-state"),
                    "auto_discover": True,
                    "auto_wrap": True,
                    "auto_update": False,
                    "games": [],
                }
            ),
            encoding="utf-8",
        )

        # Drive the worker deterministically, independently from the inotify loop.
        from types import SimpleNamespace
        from unittest.mock import Mock

        ticks = iter([0.0, 0.0, 0.0, 16.0, 18.0, 20.0, 32.0, 350.0, 650.0])
        stop = Mock()
        stop.is_set.side_effect = [False] * 6 + [True]

        def synchronous_thread(*, target, **kwargs):
            return SimpleNamespace(start=target, join=lambda timeout: None)

        class FakeWatcher:
            using_inotify = True

            def __init__(self, watch_map, *, enable_inotify=True):
                self.using_inotify = enable_inotify
                self.watch_map = watch_map

            def wait_dirty_slugs(self, timeout_s=2.0):
                raise KeyboardInterrupt

            def close(self):
                pass

        from unittest.mock import Mock

        class FakeBackend:
            def __init__(self, remote, rclone_bin="rclone"):
                pass

            stat_root_file = Mock(return_value="")

        with (
            patch.object(mod, "LocalDirWatcher", FakeWatcher),
            patch.object(mod, "RclonePcBackend", FakeBackend),
            patch.object(mod, "time", SimpleNamespace(monotonic=lambda: next(ticks))),
            patch.object(mod, "threading", SimpleNamespace(
                Event=lambda: stop, Lock=mod.threading.Lock, Thread=synchronous_thread,
            )),
            patch.object(mod, "scan_installed_pc_games") as mock_scan,
            patch.object(mod, "_is_steam_running", return_value=True) as mock_steam,
        ):
            rc = mod.main(["--config", str(cfg_path), "--watch"])

        FakeBackend.stat_root_file.assert_not_called()
        self.assertEqual(rc, 0)
        mock_scan.assert_not_called()
        # Startup and ticks 32, 350, 650 (30 second throttle).
        self.assertEqual(mock_steam.call_count, 4)

    def test_backup_hub_view_and_partial_settings_save(self):
        from saves.services.runtime_settings import get_setting

        self.client.force_login(self.user)
        url = reverse("saves:backup_hub")
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "BACKUP_DEST")
        self.assertContains(resp, "No meu PC")
        self.assertContains(resp, "gdrive:memcard-backup")

        # Salva opções parciais de backup e permite alternar as verificações explícitas.
        post = self.client.post(
            url,
            {
                "setting_BACKUP_DEST": "gdrive:memcard-backup",
                "setting_BACKUP_ARCHIVE_KEEP_DAYS": "45",
                "setting_BACKUP_MAX_AGE_HOURS": "24",
                "setting_BACKUP_REQUIRED": "1",
                "setting_BACKUP_VERIFY_AFTER": "1",
            },
            follow=True,
        )
        self.assertEqual(post.status_code, 200)
        self.assertEqual(get_setting("BACKUP_DEST", ""), "gdrive:memcard-backup")
        self.assertEqual(get_setting("BACKUP_ARCHIVE_KEEP_DAYS", 30), 45)
        self.assertEqual(get_setting("BACKUP_MAX_AGE_HOURS", 48), 24)
        self.assertTrue(get_setting("BACKUP_REQUIRED", False))
        self.assertTrue(get_setting("BACKUP_VERIFY_AFTER", False))
        self.assertContains(post, "gdrive:memcard-backup")

        self.client.post(
            url,
            {
                "setting_BACKUP_REQUIRED": "0",
                "setting_BACKUP_VERIFY_AFTER": "0",
            },
        )
        self.assertFalse(get_setting("BACKUP_REQUIRED", True))
        self.assertFalse(get_setting("BACKUP_VERIFY_AFTER", True))

        # Salva token OAuth diretamente no rclone.conf do painel (sem precisar de SSH)
        from saves.services.maintenance import get_panel_rclone_remotes

        bad = self.client.post(
            url,
            {
                "action": "save_rclone_token",
                "backup_dest": "gdrive:memcard-backup",
                "remote_name": "gdrive",
                "remote_type": "drive",
                "rclone_token": "not-json",
            },
            follow=True,
        )
        self.assertContains(bad, "não é um JSON de token válido")
        self.assertFalse(get_panel_rclone_remotes().get("gdrive", {}).get("has_token"))

        ok_tok = self.client.post(
            url,
            {
                "action": "save_rclone_token",
                "backup_dest": "gdrive:memcard-backup",
                "remote_name": "gdrive",
                "remote_type": "drive",
                "rclone_token": '---> {"access_token":"abc","refresh_token":"xyz"} <---',
            },
            follow=True,
        )
        self.assertEqual(ok_tok.status_code, 200)
        self.assertTrue(get_panel_rclone_remotes().get("gdrive", {}).get("has_token"))
        self.assertContains(ok_tok, "Conectado no painel")


class Stage7ModularizationTests(TestCase):
    def test_domain_view_routing_and_provider_packages_import(self):
        from django.urls import resolve

        from saves.services.providers import pc, switch, telemetry, webdav
        from saves.views import (
            catalog,
            conflicts,
            devices,
            operations,
            security,
            storage,
            versions,
        )

        self.assertTrue(callable(catalog.dashboard))
        self.assertTrue(callable(versions.version_download))
        self.assertTrue(callable(conflicts.conflict_resolve))
        self.assertTrue(callable(devices.device_list))
        self.assertTrue(callable(storage.storage_dashboard))
        self.assertTrue(callable(security.security_hub))
        self.assertTrue(callable(operations.healthz))

        self.assertTrue(callable(webdav.build_webdav_presets))
        self.assertTrue(callable(switch.render_switch_sync_json))
        self.assertTrue(callable(pc.render_pc_sync_config_json))
        self.assertTrue(callable(telemetry.read_all_client_statuses))

        self.assertIn(resolve("/").route, {"", "dashboard"})
        self.assertIn("operations", resolve("/operations/").route)
        self.assertIn("storage", resolve("/storage/").route)

    def test_central_provider_string_validation_helpers(self):
        from saves.services.providers.validation import (
            desktop_string,
            json_string,
            plist_string,
            powershell_quote,
            shell_quote,
        )

        self.assertIn("'", shell_quote("a'b"))
        self.assertEqual(powershell_quote("a'b"), "'a''b'")
        self.assertEqual(json_string("save"), '"save"')
        self.assertEqual(desktop_string("A\\B\nC"), "A\\\\B C")
        self.assertEqual(plist_string("A&B<C>"), "A&amp;B&lt;C&gt;")


class PcArchiveMigrationTests(TestCase):
    def setUp(self):
        import tempfile

        self.tmp_root = Path(tempfile.mkdtemp(prefix="memcard-pc-migration-saves-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp_root, ignore_errors=True))
        self.override = override_settings(SAVES_ROOT=self.tmp_root)
        self.override.enable()
        self.addCleanup(self.override.disable)

    def test_migration_dry_run_and_confirm(self):
        from django.core.management import call_command

        game_root = self.tmp_root / "pc" / "Megabonk"
        save_dir = game_root / "drive-0" / "save"
        save_dir.mkdir(parents=True)
        (save_dir / "progress.json").write_text('{"progress":1}', encoding="utf-8")
        (game_root / "mapping.yaml").write_text("name: Megabonk\n", encoding="utf-8")

        call_command("migrate_pc_archives", "--dry-run", stdout=__import__("io").StringIO())
        self.assertTrue((save_dir / "progress.json").is_file())

        (game_root / "spare.bak").write_bytes(b"unmanaged")
        call_command("migrate_pc_archives", "--confirm", stdout=__import__("io").StringIO())
        zips = list(game_root.glob("*.zip"))
        self.assertEqual(len(zips), 1)
        with __import__("zipfile").ZipFile(zips[0], "r") as archive:
            self.assertEqual(archive.read("mapping.yaml"), b"name: Megabonk\n")
            self.assertEqual((game_root / "spare.bak").read_bytes(), b"unmanaged")
            self.assertIn("drive-0/save/progress.json", archive.namelist())
            self.assertIsNone(archive.testzip())
        self.assertFalse((save_dir / "progress.json").exists())
        self.assertFalse((game_root / "mapping.yaml").exists())

    def test_migration_requires_confirmation(self):
        from django.core.management import call_command
        from django.core.management.base import CommandError

        (self.tmp_root / "pc" / "Test Game").mkdir(parents=True)
        game_dir = self.tmp_root / "pc" / "Test Game"
        (game_dir / "save.dat").write_bytes(b"save")
        with self.assertRaises(CommandError):
            call_command("migrate_pc_archives", stdout=__import__("io").StringIO())


class Stage2CoveragePolicyTests(TestCase):
    def test_coverage_config_and_critical_module_threshold_script_exist(self):
        repo_root = Path(__file__).resolve().parents[2]
        self.assertTrue((repo_root / "panel/.coveragerc").is_file())
        self.assertTrue((repo_root / "scripts/check-coverage.py").is_file())

        workflow = (repo_root / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        self.assertIn("coverage-report", workflow)
        self.assertIn("upload-artifact", workflow)

        script = (repo_root / "scripts/check-coverage.py").read_text(encoding="utf-8")
        for module in (
            "saves/services/scanner.py",
            "saves/services/archive.py",
            "saves/services/crypto.py",
            "saves/services/jobs.py",
            "saves/client_scripts/switch_pc_sync.py",
            "saves/client_scripts/pc_save_sync.py",
        ):
            self.assertIn(module, script)


class Stage12GovernanceTests(TestCase):
    def test_governance_files_and_monthly_workflow_exist(self):
        import subprocess

        repo_root = Path(__file__).resolve().parents[2]
        for relative in (
            "CHANGELOG.md",
            "docs/governance.md",
            ".github/dependabot.yml",
            ".github/workflows/governance.yml",
            "scripts/governance-check.py",
        ):
            self.assertTrue((repo_root / relative).is_file(), relative)

        workflow = (repo_root / ".github/workflows/governance.yml").read_text(encoding="utf-8")
        self.assertIn("schedule:", workflow)
        self.assertIn("test-docker-integration.py", workflow)
        self.assertIn("benchmark", workflow)

        result = subprocess.run(
            ["python3", "scripts/governance-check.py"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        payload = json.loads(result.stdout)
        self.assertIn("agents_manifest", payload["checks"])
        self.assertIn("governance_docs", payload["checks"])

    def test_changelog_documents_destructive_conflict_change(self):
        repo_root = Path(__file__).resolve().parents[2]
        changelog = (repo_root / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIn("restauração", changelog.lower())
        self.assertIn("conflitos", changelog.lower())


class Stage11DocumentationTests(TestCase):
    def test_documentation_guides_and_internal_links(self):
        import subprocess

        repo_root = Path(__file__).resolve().parents[2]
        required = (
            "docs/operations.md",
            "docs/security.md",
            "docs/backup-recovery.md",
            "docs/clients.md",
            "docs/troubleshooting.md",
            "docs/development.md",
        )
        for relative in required:
            self.assertTrue((repo_root / relative).is_file(), relative)

        result = subprocess.run(
            ["python3", "scripts/check-docs.py"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_readme_links_to_operational_guides(self):
        repo_root = Path(__file__).resolve().parents[2]
        readme = (repo_root / "README.md").read_text(encoding="utf-8")
        for relative in (
            "docs/operations.md",
            "docs/security.md",
            "docs/backup-recovery.md",
            "docs/clients.md",
            "docs/troubleshooting.md",
            "docs/development.md",
        ):
            self.assertIn(relative, readme)


class Stage10ConflictUxTests(TestCase):
    def setUp(self):
        import tempfile

        self.tmp_root = Path(tempfile.mkdtemp(prefix="memcard-stage10-saves-"))
        self.tmp_archive = Path(tempfile.mkdtemp(prefix="memcard-stage10-archive-"))
        self.override = override_settings(
            SAVES_ROOT=self.tmp_root,
            SNAPSHOT_ARCHIVE_DIR=self.tmp_archive,
            ALLOW_RESTORE=True,
        )
        self.override.enable()
        self.addCleanup(self.override.disable)
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp_root, ignore_errors=True))
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp_archive, ignore_errors=True))

        User = get_user_model()
        self.user = User.objects.create_superuser(
            username="stage10", email="stage10@example.com", password="stage10-pass"
        )
        self.client.force_login(self.user)

        self.game = Game.objects.create(
            name="Stage10 Game", canonical_key="stage10", platform="SNES"
        )
        self.conflict = Conflict.objects.create(
            game=self.game,
            relative_path="retroarch/saves/Snes9x/Stage10.srm",
            reason=Conflict.Reason.OLDER_OVERWRITE,
        )
        self.version = SaveVersion.objects.create(
            game=self.game,
            relative_path="retroarch/saves/Snes9x/Stage10.srm",
            sha256="a" * 64,
            size=16,
            modified_at=timezone.now(),
            kind=SaveVersion.Kind.SRM,
        )
        self.conflict.versions.add(self.version)

    def test_conflict_detail_timeline_preview_and_post_resolution_hint(self):
        response = self.client.get(reverse("saves:conflict_detail", args=[self.conflict.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Linha do tempo da decisão")
        self.assertContains(response, "retroarch/saves/Snes9x/Stage10.srm")
        self.assertContains(response, "O que fazer depois da resolução")
        self.assertContains(response, "Digite CONFIRMAR")

    def test_restore_requires_confirmation_and_records_structured_reason(self):
        response = self.client.post(
            reverse("saves:conflict_resolve", args=[self.conflict.pk]),
            {
                "chosen_version_id": self.version.pk,
                "action": "restore",
                "resolution_reason": "teste_local",
                "note": "save validado no emulador",
            },
        )
        self.assertRedirects(response, reverse("saves:conflict_detail", args=[self.conflict.pk]))
        self.conflict.refresh_from_db()
        self.assertIsNone(self.conflict.resolved_at)

        target = self.tmp_root / self.conflict.relative_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"old-save")
        with patch("saves.views_legacy.restore_version_to_active", return_value=target):
            response = self.client.post(
                reverse("saves:conflict_resolve", args=[self.conflict.pk]),
                {
                    "chosen_version_id": self.version.pk,
                    "action": "restore",
                    "resolution_reason": "teste_local",
                    "note": "save validado no emulador",
                    "confirm_text": "CONFIRMAR",
                },
            )
        self.assertRedirects(response, reverse("saves:conflict_list"))
        self.conflict.refresh_from_db()
        self.assertIsNotNone(self.conflict.resolved_at)
        self.assertEqual(self.conflict.resolution_reason, "teste_local")
        self.assertEqual(self.conflict.resolution_note, "save validado no emulador")

    def test_readonly_user_cannot_resolve_conflict(self):
        readonly = get_user_model().objects.create_user(
            username="stage10-readonly", password="stage10-pass"
        )
        profile = readonly.access_profile if hasattr(readonly, "access_profile") else None
        if profile is None:
            from saves.models import UserAccessProfile

            profile = UserAccessProfile.objects.create(
                user=readonly, role=UserAccessProfile.Role.READONLY
            )
        else:
            profile.role = "readonly"
            profile.save(update_fields=["role"])
        self.client.force_login(readonly)
        response = self.client.post(
            reverse("saves:conflict_resolve", args=[self.conflict.pk]),
            {
                "chosen_version_id": self.version.pk,
                "action": "mark",
                "resolution_reason": "manual",
                "confirm_text": "CONFIRMAR",
            },
        )
        self.assertEqual(response.status_code, 403)

    def test_bulk_restore_requires_confirmation(self):
        response = self.client.post(
            reverse("saves:conflicts_bulk_resolve"),
            {"conflict_ids": str(self.conflict.pk), "strategy": "keep_newest_restore"},
        )
        self.assertRedirects(response, reverse("saves:conflict_list"))
        self.conflict.refresh_from_db()
        self.assertIsNone(self.conflict.resolved_at)


class Stage9ScaleJobsTests(TestCase):
    def test_job_lease_attempt_retry_and_stale_recovery(self):
        from datetime import timedelta

        from django.utils import timezone

        from saves.models import BackgroundJob
        from saves.services.jobs import (
            JOB_LEASE_SECONDS,
            recover_stale_running_jobs,
        )

        job = BackgroundJob.objects.create(
            job_type=BackgroundJob.JobType.BACKUP,
            status=BackgroundJob.Status.RUNNING,
            attempts=1,
            max_attempts=2,
            heartbeat_at=timezone.now() - timedelta(seconds=JOB_LEASE_SECONDS + 1),
            lease_until=timezone.now() - timedelta(seconds=1),
        )
        self.assertGreaterEqual(recover_stale_running_jobs(), 1)
        job.refresh_from_db()
        self.assertEqual(job.status, BackgroundJob.Status.PENDING)
        self.assertIsNone(job.started_at)
        self.assertIsNone(job.lease_until)

        stuck = BackgroundJob.objects.create(
            job_type=BackgroundJob.JobType.SCAN,
            status=BackgroundJob.Status.RUNNING,
            attempts=1,
            max_attempts=2,
        )
        self.assertGreaterEqual(recover_stale_running_jobs(), 1)
        stuck.refresh_from_db()
        self.assertEqual(stuck.status, BackgroundJob.Status.PENDING)

    def test_job_retry_policy_and_deduplication(self):
        from saves.models import BackgroundJob
        from saves.services.jobs import JOB_RETRY_POLICIES, enqueue_job

        with override_settings(SCAN_ASYNC_ENABLED=True):
            started, _detail, job = enqueue_job(
                BackgroundJob.JobType.VERIFY_SNAPSHOTS,
                {"notify": False},
                dedupe_running=True,
            )
            self.assertTrue(started)
            self.assertIsNotNone(job)
            self.assertEqual(job.max_attempts, JOB_RETRY_POLICIES["verify_snapshots"])

            started2, _detail2, duplicate = enqueue_job(
                BackgroundJob.JobType.VERIFY_SNAPSHOTS,
                {"notify": False},
                dedupe_running=True,
            )
            self.assertFalse(started2)
            self.assertEqual(duplicate.pk, job.pk)

    def test_postgres_optional_readiness_uses_orm_and_vendor_isolation(self):
        from django.db import connection

        from saves.services.maintenance import optimize_sqlite

        if connection.vendor == "sqlite":
            self.assertFalse(optimize_sqlite() is None)
        else:
            self.assertIn(connection.vendor, {"postgresql", "postgres"})
            self.assertFalse(optimize_sqlite())

    def test_benchmarks_produce_small_medium_large_and_sqlite_check(self):
        import subprocess

        repo_root = Path(__file__).resolve().parents[2]
        scan = subprocess.run(
            ["python3", "scripts/benchmark-scan.py", "--json"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )
        self.assertEqual(scan.returncode, 0, scan.stderr)
        payload = json.loads(scan.stdout)
        self.assertEqual([item["profile"] for item in payload], ["small", "medium", "large"])

        sqlite = subprocess.run(
            ["python3", "scripts/benchmark-sqlite.py"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )
        self.assertEqual(sqlite.returncode, 0, sqlite.stderr)
        self.assertIn("quick_check=ok", sqlite.stdout)


class Stage8AgentReleaseTests(TestCase):
    def test_agent_release_manifest_sources_versions_and_checksums(self):
        import json
        import subprocess

        repo_root = Path(__file__).resolve().parents[2]
        manifest_path = repo_root / "panel/saves/client_scripts/agent_manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(manifest["schema"], 1)

        for agent in manifest["agents"]:
            source = repo_root / agent["source"]
            artifact = repo_root / agent["artifact"]
            raw = source.read_bytes()
            self.assertEqual(agent["sha256"], hashlib.sha256(raw).hexdigest())
            self.assertEqual(agent["size"], len(raw))
            self.assertTrue(artifact.is_symlink())
            self.assertEqual(source.read_bytes(), artifact.read_bytes())

        check = subprocess.run(
            ["python3", "scripts/agents-release.py", "--check"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(check.returncode, 0, check.stderr)

    def test_pc_zip_rejects_traversal_symlinks_and_oversized_payload(self):
        import importlib.util
        import sys
        import zipfile

        repo_root = Path(__file__).resolve().parents[2]
        spec = importlib.util.spec_from_file_location(
            "stage8_pc_zip_test", repo_root / "panel/saves/client_scripts/pc_save_sync.py"
        )
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)

        archive = (
            self.tmp_data / "unsafe.zip"
            if hasattr(self, "tmp_data")
            else Path("/tmp/unsafe-stage8.zip")
        )
        with zipfile.ZipFile(archive, "w") as zf:
            zf.writestr("../escape.dat", b"unsafe")
        with self.assertRaisesRegex(ValueError, "Caminho inválido"):
            mod.extract_game_zip(archive, Path("/tmp/memcard-stage8-extract"))

        archive.unlink(missing_ok=True)
        with zipfile.ZipFile(archive, "w") as zf:
            zf.writestr("linked-save.dat", b"target")
            info = zf.getinfo("linked-save.dat")
            info.external_attr = (0o120777 & 0xFFFF) << 16
        with self.assertRaisesRegex(ValueError, "Link simbólico"):
            mod.extract_game_zip(archive, Path("/tmp/memcard-stage8-extract"))
        archive.unlink(missing_ok=True)

    def test_switch_zip_limits_and_symlink_validation(self):
        import importlib.util
        import sys
        import zipfile

        repo_root = Path(__file__).resolve().parents[2]
        spec = importlib.util.spec_from_file_location(
            "stage8_switch_zip_test", repo_root / "panel/saves/client_scripts/switch_pc_sync.py"
        )
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)

        archive = Path("/tmp/memcard-stage8-switch.zip")
        with zipfile.ZipFile(archive, "w") as zf:
            zf.writestr("save.dat", b"ok")
            zf.writestr("../escape.dat", b"unsafe")
        saves, _meta = mod.read_jksv_zip(archive, ())
        self.assertIn("save.dat", saves)
        self.assertNotIn("../escape.dat", saves)

        archive.unlink(missing_ok=True)
        with zipfile.ZipFile(archive, "w") as zf:
            zf.writestr("linked-save.dat", b"target")
            info = zf.getinfo("linked-save.dat")
            info.external_attr = (0o120777 & 0xFFFF) << 16
        with self.assertRaisesRegex(ValueError, "Link simbólico"):
            mod.read_jksv_zip(archive, ())
        archive.unlink(missing_ok=True)

    def test_agent_publish_metadata_includes_commit_version_and_sha(self):
        from saves.services.providers import pc, telemetry

        pc_info = pc.get_pc_save_sync_agent_info()
        switch_info = telemetry.get_switch_pc_sync_agent_info()
        self.assertTrue(pc_info["version"])
        self.assertTrue(switch_info["version"])
        self.assertRegex(pc_info["sha256"], r"^[0-9a-f]{64}$")
        self.assertRegex(switch_info["sha256"], r"^[0-9a-f]{64}$")
        self.assertIn("commit", pc_info)
        self.assertIn("commit", switch_info)


class DeploymentSecurityDiagnosticsTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username="deployment-admin",
            password="deployment-admin-password",
            is_staff=True,
            is_superuser=True,
        )
        self.client.force_login(self.user)

    def test_safe_deployment_has_no_diagnostics(self):
        from saves.services.deployment_diagnostics import get_deployment_diagnostics

        with override_settings(
            DEBUG=False,
            SECRET_KEY="random-production-secret-key-with-at-least-fifty-characters-012345",
            PANEL_BIND_IP="127.0.0.1",
            PANEL_PUBLIC_URL="",
            SESSION_COOKIE_SECURE=True,
            CSRF_COOKIE_SECURE=True,
            ALLOWED_HOSTS=["localhost", "127.0.0.1"],
            CSRF_TRUSTED_ORIGINS=["https://saves.example.com"],
            WEBDAV_BIND_IP="127.0.0.1",
            WEBDAV_PUBLIC_URL="",
            WEBDAV_TAILSCALE_IP="",
            TRUSTED_PROXIES=[],
        ):
            self.assertEqual(get_deployment_diagnostics(), [])

    def test_deployment_diagnostics_cover_exposure_and_trust_boundaries(self):
        from saves.services.deployment_diagnostics import get_deployment_diagnostics

        with override_settings(
            DEBUG=False,
            SECRET_KEY="random-production-secret-key-with-at-least-fifty-characters-012345",
            PANEL_BIND_IP="0.0.0.0",
            PANEL_PUBLIC_URL="https://saves.example.com",
            SESSION_COOKIE_SECURE=False,
            CSRF_COOKIE_SECURE=False,
            ALLOWED_HOSTS=["*"],
            CSRF_TRUSTED_ORIGINS=[],
            WEBDAV_BIND_IP="0.0.0.0",
            WEBDAV_PUBLIC_URL="http://webdav.example.com",
            WEBDAV_TAILSCALE_IP="",
            TRUSTED_PROXIES=["0.0.0.0/0", "not-an-ip"],
        ):
            codes = {diagnostic["code"] for diagnostic in get_deployment_diagnostics()}
        self.assertTrue(
            {
                "insecure-panel-cookies",
                "invalid-allowed-hosts",
                "missing-csrf-origins",
                "webdav-basic-auth-transport",
                "broad-proxy",
                "invalid-proxy",
            }.issubset(codes)
        )

    def test_csrf_origin_diagnostic_matches_scheme_host_and_port(self):
        from saves.services.deployment_diagnostics import get_deployment_diagnostics

        base_settings = {
            "DEBUG": False,
            "SECRET_KEY": "random-production-secret-key-with-at-least-fifty-characters-012345",
            "PANEL_BIND_IP": "127.0.0.1",
            "PANEL_PUBLIC_URL": "https://saves.example.com:8443/app",
            "SESSION_COOKIE_SECURE": True,
            "CSRF_COOKIE_SECURE": True,
            "ALLOWED_HOSTS": ["saves.example.com"],
            "WEBDAV_BIND_IP": "127.0.0.1",
            "WEBDAV_PUBLIC_URL": "",
            "WEBDAV_TAILSCALE_IP": "",
            "TRUSTED_PROXIES": [],
        }
        with override_settings(
            **base_settings,
            CSRF_TRUSTED_ORIGINS=["https://*.example.com:8443"],
        ):
            codes = {item["code"] for item in get_deployment_diagnostics()}
        self.assertNotIn("csrf-public-url-mismatch", codes)

        with override_settings(
            **base_settings,
            CSRF_TRUSTED_ORIGINS=["https://saves.example.com"],
        ):
            codes = {item["code"] for item in get_deployment_diagnostics()}
        self.assertIn("csrf-public-url-mismatch", codes)

    def test_deployment_diagnostics_are_visible_to_admin_and_command(self):
        from io import StringIO

        from django.core.management import call_command

        with override_settings(
            DEBUG=False,
            SECRET_KEY="random-production-secret-key-with-at-least-fifty-characters-012345",
            PANEL_BIND_IP="0.0.0.0",
            PANEL_PUBLIC_URL="",
            SESSION_COOKIE_SECURE=False,
            CSRF_COOKIE_SECURE=False,
            ALLOWED_HOSTS=["testserver"],
            CSRF_TRUSTED_ORIGINS=[],
            WEBDAV_BIND_IP="127.0.0.1",
            WEBDAV_PUBLIC_URL="",
            WEBDAV_TAILSCALE_IP="",
            TRUSTED_PROXIES=[],
        ):
            self.client.force_login(self.user)
            page = self.client.get(reverse("saves:security_hub"), secure=True)
            self.assertContains(page, "Detalhes técnicos do servidor")
            self.assertContains(page, "cookies de sessão/CSRF")

            output = StringIO()
            call_command("check_memcard_deploy", stdout=output)
            self.assertIn("[CRITICAL]", output.getvalue())

    def test_production_security_headers_and_optional_hsts(self):
        with override_settings(
            SECURE_REFERRER_POLICY="strict-origin-when-cross-origin",
            SECURE_CROSS_ORIGIN_OPENER_POLICY="same-origin",
            SECURE_HSTS_SECONDS=31536000,
            SECURE_HSTS_INCLUDE_SUBDOMAINS=False,
            SECURE_HSTS_PRELOAD=False,
        ):
            response = self.client.get(reverse("saves:healthz"), secure=True)
        self.assertEqual(response["Referrer-Policy"], "strict-origin-when-cross-origin")
        self.assertEqual(response["Cross-Origin-Opener-Policy"], "same-origin")
        self.assertEqual(response["Strict-Transport-Security"], "max-age=31536000")

    def test_secrets_are_redacted_before_persistence_or_logging(self):
        from saves.services.redaction import redact_sensitive_text

        redacted = redact_sensitive_text(
            "https://alice:pw123@example.test/api?token=secret-token "
            "Authorization: Bearer bearer-secret SETTINGS_ENCRYPTION_KEY=master-secret "
            "https://api.telegram.org/bot123456:telegram-token/sendMessage "
            "https://discord.com/api/webhooks/123456/discord-token"
        )
        extra_redacted = redact_sensitive_text(
            "refresh_token=example-value secret_access_key=example-key"
        )
        self.assertNotIn("example-value", extra_redacted)
        self.assertNotIn("example-key", extra_redacted)
        for secret in (
            "alice:pw123",
            "secret-token",
            "bearer-secret",
            "master-secret",
            "telegram-token",
            "discord-token",
        ):
            self.assertNotIn(secret, redacted)

    def test_ntfy_topic_url_is_encrypted_in_runtime_settings(self):
        from saves.models import AppSetting
        from saves.services.crypto import is_encrypted_secret
        from saves.services.runtime_settings import get_setting, save_runtime_settings

        with override_settings(
            SECRET_KEY="random-production-secret-key-with-at-least-fifty-characters-012345",
            SETTINGS_ENCRYPTION_KEY="runtime-settings-encryption-key-for-tests-012345",
        ):
            changed, errors = save_runtime_settings(
                {"setting_NTFY_URL": "https://user:private-pass@ntfy.example/private-topic"}
            )
            self.assertGreaterEqual(changed, 1)
            self.assertEqual(errors, [])
            stored = AppSetting.objects.get(key="NTFY_URL").value
            self.assertTrue(is_encrypted_secret(stored))
            self.assertNotIn("private-pass", stored)
            self.assertEqual(
                get_setting("NTFY_URL"),
                "https://user:private-pass@ntfy.example/private-topic",
            )

    def test_encryption_key_rotation_requires_backup_and_reencrypts_atomically(self):
        from io import StringIO

        from django.core.management import call_command
        from django.core.management.base import CommandError

        from saves.models import AppSetting
        from saves.services.crypto import decrypt_secret, encrypt_secret, is_encrypted_secret

        old_key = "old-settings-encryption-key-material-0123456789"
        new_key = "new-settings-encryption-key-material-9876543210"
        with override_settings(
            SECRET_KEY="random-production-secret-key-with-at-least-fifty-characters-012345",
            SETTINGS_ENCRYPTION_KEY=old_key,
        ):
            row = AppSetting.objects.create(
                key="NTFY_TOKEN",
                value=encrypt_secret("private-ntfy-token"),
            )
            with patch.dict(os.environ, {"NEW_SETTINGS_ENCRYPTION_KEY": new_key}):
                with self.assertRaises(CommandError):
                    call_command("rotate_settings_encryption_key")

                output = StringIO()
                call_command(
                    "rotate_settings_encryption_key",
                    backup_confirmed=True,
                    stdout=output,
                )
            row.refresh_from_db()
            self.assertTrue(is_encrypted_secret(row.value))
            self.assertNotIn("private-ntfy-token", row.value)
            self.assertIn("1 segredo(s) recriptografado(s)", output.getvalue())

        with override_settings(
            SECRET_KEY="random-production-secret-key-with-at-least-fifty-characters-012345",
            SETTINGS_ENCRYPTION_KEY=new_key,
        ):
            self.assertEqual(decrypt_secret(row.value), "private-ntfy-token")
