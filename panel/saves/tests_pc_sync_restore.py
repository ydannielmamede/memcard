from __future__ import annotations

import importlib.util
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path
from unittest.mock import patch

from django.test import SimpleTestCase


def _load_pc_save_sync():
    script = Path(__file__).resolve().parent / "client_scripts" / "pc_save_sync.py"
    spec = importlib.util.spec_from_file_location("pc_save_sync_restore_test", script)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _write_stage_file(game_dir: Path, rel_path: str, content: bytes) -> Path:
    dest = game_dir / rel_path
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(content)
    return dest


class _FakeLudusavi:
    """Fake Ludusavi that backs up/restores literal drive-0 paths."""

    def __init__(self, backup_files: list[Path] | None = None, restore_error: RuntimeError | None = None):
        self.backup_files = list(backup_files or [])
        self.restore_error = restore_error
        self.restore_calls = 0

    def backup(self, game_name: str, dest_root: Path, *, heroic=None) -> None:
        gdir = dest_root / game_name
        gdir.mkdir(parents=True, exist_ok=True)
        for src in self.backup_files:
            if src.is_file():
                rel = src.as_posix().lstrip("/")
                _write_stage_file(gdir, f"drive-0/{rel}", src.read_bytes())

    def restore(self, game_name: str, src_root: Path) -> None:
        self.restore_calls += 1
        if self.restore_error is not None:
            raise self.restore_error
        gdir = src_root / game_name
        if not gdir.is_dir():
            return
        drive0 = gdir / "drive-0"
        if not drive0.is_dir():
            return
        for p in drive0.rglob("*"):
            if p.is_file():
                target = Path("/") / p.relative_to(drive0)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(p, target)


class _FakeBackend:
    def __init__(self, remote_files: dict[str, bytes] | None = None, archive_label: str | None = None):
        self.remote_files = dict(remote_files or {})
        self.last_pulled_archive = archive_label
        self.pushed_dirs: list[dict[str, bytes]] = []

    def pull_game_dir(self, game_name: str, dest_dir: Path, *, archive_name: str | None = None) -> bool:
        if not self.remote_files:
            return False
        if archive_name:
            self.last_pulled_archive = archive_name
        for rel, data in self.remote_files.items():
            _write_stage_file(dest_dir, rel, data)
        return True

    def push_game_dir(self, src_dir: Path, game_name: str) -> None:
        snap: dict[str, bytes] = {}
        for p in sorted(src_dir.rglob("*")):
            if p.is_file():
                snap[p.relative_to(src_dir).as_posix()] = p.read_bytes()
        self.pushed_dirs.append(snap)
        self.remote_files = snap


class PcSyncRestoreFixTests(SimpleTestCase):
    def setUp(self):
        super().setUp()
        home = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict("os.environ", {
            "HOME": home, "XDG_DATA_HOME": home + "/data",
            "XDG_CONFIG_HOME": home + "/config", "XDG_STATE_HOME": home + "/state",
            "STEAM_COMPAT_DATA_PATH": "", "WINEPREFIX": "",
        }))

    def test_auto_pull_refuses_to_overwrite_a_save_only_found_in_another_prefix(self):
        mod = _load_pc_save_sync()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            active = root / "steamapps/compatdata/9001"
            active.mkdir(parents=True)
            slot = root / ".wine/drive_c/users/u/AppData/Local/Pilot/slot.sav"
            slot.parent.mkdir(parents=True)
            slot.write_bytes(b"new local progress")
            game = mod.PcGameEntry(name="Pilot", launcher="steam", app_id="9001", save_dirs=[str(slot.parent)])
            backend = _FakeBackend({f"drive-0/{slot.as_posix().lstrip('/')}": b"old remote"})
            ludusavi = _FakeLudusavi([slot])
            with patch.object(mod, "_resolve_active_prefix_for_game", return_value=active):
                result = mod.sync_pc_game(game, config=mod.PcSyncConfig(state_dir=root / "state"),
                                          backend=backend, ludusavi=ludusavi, state={})
            self.assertEqual(result.action, "conflict")
            self.assertEqual(ludusavi.restore_calls, 0)
            self.assertEqual(slot.read_bytes(), b"new local progress")
            self.assertEqual(backend.pushed_dirs, [])

    def test_cross_prefix_wine_archive_propagates_to_steam_proton_save_dir(self):
        mod = _load_pc_save_sync()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            wine_dir = root / "home/u/.wine/drive_c/users/u/AppData/LocalLow/Ved/Megabonk/Saves/CloudDir/76561197960287930"
            proton_dir = root / "home/u/.local/share/Steam/steamapps/compatdata/2499983337/pfx/drive_c/users/steamuser/AppData/LocalLow/Ved/Megabonk/Saves/CloudDir/76561197960287930"
            wine_dir.mkdir(parents=True)
            proton_dir.mkdir(parents=True)

            (wine_dir / "progression.json").write_bytes(b"old-wine")
            (proton_dir / "progression.json").write_bytes(b"old-proton")

            wine_rel = wine_dir.as_posix().lstrip("/")
            backend = _FakeBackend(
                remote_files={
                    f"drive-0/{wine_rel}/progression.json": b"restored-prog",
                    f"drive-0/{wine_rel}/stats.json": b"restored-stats",
                },
                archive_label="Megabonk_19-12-2026_01-49-32.zip",
            )
            ludusavi = _FakeLudusavi([wine_dir / "progression.json", proton_dir / "progression.json"])
            game = mod.PcGameEntry(
                name="Megabonk",
                launcher="steam",
                app_id="2499983337",
                save_dirs=[str(proton_dir), str(wine_dir)],
            )
            cfg = mod.PcSyncConfig(state_dir=root / "state")
            state: dict = {"games": {}}

            res = mod.sync_pc_game(
                game,
                config=cfg,
                backend=backend,
                ludusavi=ludusavi,
                state=state,
                mode="sync",
                force_pull=True,
                archive_name="Megabonk_19-12-2026_01-49-32.zip",
            )
            self.assertEqual(res.action, "pulled")
            self.assertEqual((wine_dir / "progression.json").read_bytes(), b"restored-prog")
            self.assertEqual((proton_dir / "progression.json").read_bytes(), b"restored-prog")
            self.assertEqual((proton_dir / "stats.json").read_bytes(), b"restored-stats")
            self.assertIn("Megabonk_19-12-2026_01-49-32.zip", res.detail)
            self.assertIn("prefixo local", res.detail)

    def test_dual_prefix_archive_does_not_overwrite_existing_proton_files_with_wine_files(self):
        mod = _load_pc_save_sync()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            wine_dir = root / "home/u/.wine/drive_c/users/u/AppData/LocalLow/Ved/Megabonk/Saves/CloudDir/123"
            proton_dir = root / "home/u/.local/share/Steam/steamapps/compatdata/2499983337/pfx/drive_c/users/steamuser/AppData/LocalLow/Ved/Megabonk/Saves/CloudDir/123"
            wine_dir.mkdir(parents=True)
            proton_dir.mkdir(parents=True)

            wine_rel = wine_dir.as_posix().lstrip("/")
            proton_rel = proton_dir.as_posix().lstrip("/")
            backend = _FakeBackend(
                remote_files={
                    f"drive-0/{wine_rel}/progression.json": b"wine-version",
                    f"drive-0/{proton_rel}/progression.json": b"proton-version",
                },
                archive_label="Megabonk_20-12-2026_01-47-37.zip",
            )
            ludusavi = _FakeLudusavi([])
            game = mod.PcGameEntry(
                name="Megabonk",
                launcher="steam",
                app_id="2499983337",
                save_dirs=[str(proton_dir), str(wine_dir)],
            )
            cfg = mod.PcSyncConfig(state_dir=root / "state")
            state: dict = {"games": {}}

            res = mod.sync_pc_game(
                game,
                config=cfg,
                backend=backend,
                ludusavi=ludusavi,
                state=state,
                force_pull=True,
            )
            self.assertEqual(res.action, "pulled")
            self.assertEqual((wine_dir / "progression.json").read_bytes(), b"wine-version")
            self.assertEqual((proton_dir / "progression.json").read_bytes(), b"proton-version")
            self.assertNotIn("prefixo local", res.detail)

    def test_cross_prefix_windows_archive_restores_into_linux_proton_prefix(self):
        mod = _load_pc_save_sync()
        with tempfile.TemporaryDirectory() as tmp:
            fake_home = Path(tmp) / "home"
            proton_user = fake_home / ".local/share/Steam/steamapps/compatdata/2499983337/pfx/drive_c/users/steamuser"
            existing_dir = proton_user / "appdata/locallow/Ved/Megabonk"
            existing_dir.mkdir(parents=True)

            backend = _FakeBackend(
                remote_files={
                    "drive-C/Users/Alice/AppData/LocalLow/Ved/Megabonk/Saves/CloudDir/123/progression.json": b"win-save",
                },
                archive_label="Megabonk_win.zip",
            )
            ludusavi = _FakeLudusavi(restore_error=RuntimeError("drive-C unsupported on linux"))
            game = mod.PcGameEntry(
                name="Megabonk",
                launcher="steam",
                app_id="2499983337",
                save_dirs=[],
            )
            cfg = mod.PcSyncConfig(state_dir=Path(tmp) / "state")
            state: dict = {"games": {}}

            with patch.object(Path, "home", return_value=fake_home):
                res = mod.sync_pc_game(
                    game,
                    config=cfg,
                    backend=backend,
                    ludusavi=ludusavi,
                    state=state,
                    force_pull=True,
                )

            self.assertEqual(res.action, "pulled")
            target = existing_dir / "Saves/CloudDir/123/progression.json"
            self.assertTrue(target.is_file(), f"Expected file at {target}")
            self.assertEqual(target.read_bytes(), b"win-save")
            self.assertFalse((proton_user / "AppData").exists())

    def test_direct_archive_flag_bypasses_lsf_and_rejects_traversal(self):
        mod = _load_pc_save_sync()
        for bad in ("../a.zip", "sub/a.zip", "a\\b.zip", "-bad.zip", "a.txt", ""):
            with self.assertRaises(ValueError):
                mod._validate_archive_filename(bad)

        calls: list[list[str]] = []

        def fake_run(cmd, capture_output=True, text=True, check=False, timeout=30):
            calls.append(list(cmd))
            if cmd[1] == "copyto":
                dest = Path(cmd[3])
                with zipfile.ZipFile(dest, "w") as zf:
                    zf.writestr("drive-0/tmp/save.dat", b"payload")
            return type("_Proc", (), {"returncode": 0, "stdout": "", "stderr": ""})()

        backend = mod.RclonePcBackend("memcard-pc:")
        with tempfile.TemporaryDirectory() as tmp:
            dest_dir = Path(tmp) / "Megabonk"
            with patch.object(mod.subprocess, "run", side_effect=fake_run):
                ok = backend.pull_game_dir(
                    "Megabonk",
                    dest_dir,
                    archive_name="Megabonk_20-12-2026_01-48-40.zip",
                )
            self.assertTrue(ok)
            self.assertEqual(backend.last_pulled_archive, "Megabonk_20-12-2026_01-48-40.zip")
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0][1], "copyto")
            self.assertTrue((dest_dir / "drive-0/tmp/save.dat").is_file())

    def test_prelaunch_sync_after_cross_prefix_restore_does_not_revert_local_save(self):
        mod = _load_pc_save_sync()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            wine_dir = root / "home/u/.wine/drive_c/users/u/AppData/LocalLow/Ved/Megabonk/Saves/CloudDir/123"
            proton_dir = root / "home/u/.local/share/Steam/steamapps/compatdata/2499983337/pfx/drive_c/users/steamuser/AppData/LocalLow/Ved/Megabonk/Saves/CloudDir/123"
            wine_dir.mkdir(parents=True)
            proton_dir.mkdir(parents=True)

            (wine_dir / "progression.json").write_bytes(b"old-wine")
            (proton_dir / "progression.json").write_bytes(b"old-proton")

            wine_rel = wine_dir.as_posix().lstrip("/")
            backend = _FakeBackend(
                remote_files={
                    f"drive-0/{wine_rel}/progression.json": b"restored-good-save",
                }
            )
            ludusavi = _FakeLudusavi([wine_dir / "progression.json", proton_dir / "progression.json"])
            game = mod.PcGameEntry(
                name="Megabonk",
                launcher="steam",
                app_id="2499983337",
                save_dirs=[str(proton_dir), str(wine_dir)],
            )
            cfg = mod.PcSyncConfig(state_dir=root / "state")
            state: dict = {"games": {}}

            pull_res = mod.sync_pc_game(
                game,
                config=cfg,
                backend=backend,
                ludusavi=ludusavi,
                state=state,
                force_pull=True,
            )
            self.assertEqual(pull_res.action, "pulled")
            self.assertEqual((proton_dir / "progression.json").read_bytes(), b"restored-good-save")

            # Subsequent pre-launch sync should see unified local save (Wine+Proton) and push it, NOT revert!
            sync_res = mod.sync_pc_game(
                game,
                config=cfg,
                backend=backend,
                ludusavi=ludusavi,
                state=state,
                mode="sync",
            )
            self.assertEqual(sync_res.action, "pushed")
            self.assertEqual((proton_dir / "progression.json").read_bytes(), b"restored-good-save")
            self.assertEqual((wine_dir / "progression.json").read_bytes(), b"restored-good-save")
            self.assertEqual(len(backend.pushed_dirs), 1)

    def test_future_tombstone_preserves_local_and_prevents_reupload(self):
        import json

        mod = _load_pc_save_sync()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            save_dir = root / "saves"
            save_dir.mkdir(parents=True)
            save_file = save_dir / "slot1.sav"
            save_file.write_bytes(b"local-old-save")
            state_dir = root / "state"
            safety_dir = state_dir / "safety"
            safety_dir.mkdir(parents=True)
            safety_zip = safety_dir / "hades-20261220.zip"
            safety_zip.write_bytes(b"zip")

            tombstone = {
                "scope": "game",
                "game": "Hades",
                "slug": "hades",
                "deleted_at": "2099-01-01T00:00:00+00:00",
                "deleted_hashes": [],
                "deleted_files": ["Hades_20-12-2026.zip"],
            }

            class _TombstoneBackend(_FakeBackend):
                def download_root_file(self, rel_name: str, dest: Path) -> bool:
                    if rel_name == ".memcard-deleted/hades.json":
                        dest.write_text(json.dumps(tombstone), encoding="utf-8")
                        return True
                    return False

            backend = _TombstoneBackend(remote_files={})
            ludusavi = _FakeLudusavi([save_file])
            game = mod.PcGameEntry(name="Hades", launcher="steam", save_dirs=[str(save_dir)])
            cfg = mod.PcSyncConfig(state_dir=state_dir)
            state: dict = {"games": {"hades": {"last_synced_hash": "oldhash"}}}

            res = mod.sync_pc_game(
                game,
                config=cfg,
                backend=backend,
                ludusavi=ludusavi,
                state=state,
                mode="sync",
            )
            self.assertEqual(res.action, "conflict")
            self.assertEqual(save_file.read_bytes(), b"local-old-save")
            self.assertEqual(safety_zip.read_bytes(), b"zip")
            self.assertEqual(backend.pushed_dirs, [])
            self.assertEqual(state["games"]["hades"]["last_synced_hash"], "oldhash")
            self.assertNotIn("last_deleted_at", state["games"]["hades"])
            retry = mod.sync_pc_game(game, config=cfg, backend=backend, ludusavi=ludusavi, state=state)
            self.assertEqual(retry.action, "conflict")
            self.assertEqual(backend.pushed_dirs, [])

    def test_preregistered_game_without_saves_skips_cleanly(self):
        mod = _load_pc_save_sync()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            backend = _FakeBackend(remote_files={})
            ludusavi = _FakeLudusavi([])
            game = mod.PcGameEntry(
                name="PendingTitle",
                launcher="steam",
                is_non_steam=True,
                pre_registered=True,
                wrapped=True,
            )
            cfg = mod.PcSyncConfig(state_dir=root / "state")
            state: dict = {"games": {}}
            res = mod.sync_pc_game(
                game,
                config=cfg,
                backend=backend,
                ludusavi=ludusavi,
                state=state,
                mode="sync",
            )
            self.assertEqual(res.action, "skipped_empty")
            self.assertIn("Pré-registrado", res.detail)

            roundtrip = mod.PcGameEntry.from_dict(game.to_dict())
            self.assertTrue(roundtrip.pre_registered)

    def test_custom_save_paths_stage_and_restore(self):
        mod = _load_pc_save_sync()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            save_dir = root / "custom-saves"
            save_dir.mkdir(parents=True)
            save_file = save_dir / "slot1.sav"
            save_file.write_bytes(b"custom-save-payload")
            game = mod.PcGameEntry(
                name="CustomPathGame",
                launcher="steam",
                pre_registered=True,
                custom_save_paths=[str(save_dir)],
            )
            staged = root / "staged"
            copied = mod._stage_custom_save_paths(game, staged)
            self.assertEqual(copied, 1)
            self.assertTrue((staged / "custom_mapping.json").is_file())

            save_file.unlink()
            restored_files, restored_dirs = mod._restore_custom_save_paths(game, staged)
            self.assertEqual(restored_files, 1)
            self.assertEqual(len(restored_dirs), 1)
            self.assertEqual(save_file.read_bytes(), b"custom-save-payload")

    def test_uninitialized_isolated_prefix_receives_cloud_save_before_first_launch(self):
        mod = _load_pc_save_sync()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old_dir = root / "home/u/.local/share/Steam/steamapps/compatdata/3631224242/pfx/drive_c/users/steamuser/AppData/Local/WB/LEGO/SaveGames/steam/123"
            old_cfg = root / "home/u/.local/share/Steam/steamapps/compatdata/3631224242/pfx/drive_c/users/steamuser/AppData/Local/Dinner/Saved/Config/Windows"
            isolated_pfx = root / "hd500/MemCardLibrary/prefixes/lego-batman"
            (isolated_pfx / "pfx").mkdir(parents=True)  # NO drive_c/users/steamuser yet!

            old_dir.mkdir(parents=True)
            old_cfg.mkdir(parents=True)
            real_sav = b"S" * 50_000
            ini_data = b"[Settings]\nRes=1920x1080\n"
            (old_dir / "SaveSlot_0_TT.sav").write_bytes(real_sav)
            (old_cfg / "GameUserSettings.ini").write_bytes(ini_data)

            sav_rel = old_dir.as_posix().lstrip("/")
            cfg_rel = old_cfg.as_posix().lstrip("/")
            backend = _FakeBackend(
                remote_files={
                    f"drive-0/{sav_rel}/SaveSlot_0_TT.sav": real_sav,
                    f"drive-0/{cfg_rel}/GameUserSettings.ini": ini_data,
                },
                archive_label="Lego Batman_27-12-2026_12-36-46.zip",
            )
            ludusavi = _FakeLudusavi([old_dir / "SaveSlot_0_TT.sav", old_cfg / "GameUserSettings.ini"])
            game = mod.PcGameEntry(
                name="Lego Batman: Legacy of the Dark Knight",
                launcher="steam",
                app_id="2219794449",
                app_ids=["3631224242", "2219794449"],
                preferred_prefix_path=str(isolated_pfx),
                save_dirs=[str(old_dir), str(old_cfg)],
            )
            cfg = mod.PcSyncConfig(state_dir=root / "state")
            state: dict = {"games": {}}

            with patch.dict("os.environ", {"STEAM_COMPAT_DATA_PATH": str(isolated_pfx)}, clear=False):
                res = mod.sync_pc_game(
                    game,
                    config=cfg,
                    backend=backend,
                    ludusavi=ludusavi,
                    state=state,
                    mode="sync",
                )

            self.assertEqual(res.action, "pulled")
            target_sav = isolated_pfx / "pfx/drive_c/users/steamuser/AppData/Local/WB/LEGO/SaveGames/steam/123/SaveSlot_0_TT.sav"
            target_ini = isolated_pfx / "pfx/drive_c/users/steamuser/AppData/Local/Dinner/Saved/Config/Windows/GameUserSettings.ini"
            self.assertTrue(target_sav.is_file())
            self.assertEqual(target_sav.read_bytes(), real_sav)
            self.assertTrue(target_ini.is_file())
            self.assertEqual(target_ini.read_bytes(), ini_data)

    def test_empty_isolated_prefix_seeds_even_when_old_compatdata_matches_remote(self):
        mod = _load_pc_save_sync()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old_dir = root / "home/u/.local/share/Steam/steamapps/compatdata/4054393915/pfx/drive_c/users/steamuser/AppData/LocalLow/Ved/Megabonk/Saves/CloudDir/123"
            isolated_pfx = root / "hd500/MemCardLibrary/prefixes/megabonk"
            (isolated_pfx / "pfx").mkdir(parents=True)
            old_dir.mkdir(parents=True)

            prog_data = b"P" * 11_776
            stats_data = b"T" * 18_540
            (old_dir / "progression.json").write_bytes(prog_data)
            (old_dir / "stats.json").write_bytes(stats_data)

            old_rel = old_dir.as_posix().lstrip("/")
            backend = _FakeBackend(
                remote_files={
                    f"drive-0/{old_rel}/progression.json": prog_data,
                    f"drive-0/{old_rel}/stats.json": stats_data,
                },
                archive_label="Megabonk_26-12-2026_17-20-30.zip",
            )
            ludusavi = _FakeLudusavi([old_dir / "progression.json", old_dir / "stats.json"])
            game = mod.PcGameEntry(
                name="Megabonk",
                launcher="steam",
                app_id="4054393915",
                preferred_prefix_path=str(isolated_pfx),
                save_dirs=[str(old_dir)],
            )
            cfg = mod.PcSyncConfig(state_dir=root / "state")
            state: dict = {"games": {}}

            with patch.dict("os.environ", {"STEAM_COMPAT_DATA_PATH": str(isolated_pfx)}, clear=False):
                res = mod.sync_pc_game(
                    game,
                    config=cfg,
                    backend=backend,
                    ludusavi=ludusavi,
                    state=state,
                    mode="sync",
                )

            self.assertEqual(res.action, "pulled")
            target_prog = isolated_pfx / "pfx/drive_c/users/steamuser/AppData/LocalLow/Ved/Megabonk/Saves/CloudDir/123/progression.json"
            target_stats = isolated_pfx / "pfx/drive_c/users/steamuser/AppData/LocalLow/Ved/Megabonk/Saves/CloudDir/123/stats.json"
            self.assertEqual(target_prog.read_bytes(), prog_data)
            self.assertEqual(target_stats.read_bytes(), stats_data)

    def test_active_prefix_prunes_inactive_prefix_from_pushed_backup(self):
        mod = _load_pc_save_sync()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old_dir = root / "home/u/.local/share/Steam/steamapps/compatdata/4054393915/pfx/drive_c/users/steamuser/AppData/LocalLow/Ved/Megabonk/Saves/CloudDir/123"
            iso_dir = root / "hd500/MemCardLibrary/prefixes/megabonk/pfx/drive_c/users/steamuser/AppData/LocalLow/Ved/Megabonk/Saves/CloudDir/123"
            old_dir.mkdir(parents=True)
            iso_dir.mkdir(parents=True)

            (old_dir / "progression.json").write_bytes(b"OLD" * 4000)
            (iso_dir / "progression.json").write_bytes(b"NEW" * 4000)

            backend = _FakeBackend(remote_files={})
            ludusavi = _FakeLudusavi([old_dir / "progression.json", iso_dir / "progression.json"])
            isolated_pfx = root / "hd500/MemCardLibrary/prefixes/megabonk"
            game = mod.PcGameEntry(
                name="Megabonk",
                launcher="steam",
                app_id="4054393915",
                preferred_prefix_path=str(isolated_pfx),
                save_dirs=[str(old_dir)],
            )
            cfg = mod.PcSyncConfig(state_dir=root / "state")
            state: dict = {"games": {}}

            with patch.dict("os.environ", {"STEAM_COMPAT_DATA_PATH": str(isolated_pfx)}, clear=False):
                res = mod.sync_pc_game(
                    game,
                    config=cfg,
                    backend=backend,
                    ludusavi=ludusavi,
                    state=state,
                    mode="push",
                )

            self.assertEqual(res.action, "pushed")
            self.assertEqual(len(backend.pushed_dirs), 1)
            pushed_keys = list(backend.pushed_dirs[0].keys())
            self.assertEqual(len(pushed_keys), 1)
            self.assertIn("hd500/MemCardLibrary/prefixes/megabonk", pushed_keys[0])
            self.assertNotIn("compatdata/4054393915", pushed_keys[0])

    def test_auto_push_blocks_settings_only_and_drastic_size_regression_unless_forced(self):
        mod = _load_pc_save_sync()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            save_dir = root / "iso/pfx/drive_c/users/steamuser/AppData/Local/Game/SaveGames"
            cfg_dir = root / "iso/pfx/drive_c/users/steamuser/AppData/Local/Game/Config"
            save_dir.mkdir(parents=True)
            cfg_dir.mkdir(parents=True)

            big_sav = b"A" * 100_000
            ini_bytes = b"[Graphics]\nMode=Fullscreen\n"
            (cfg_dir / "GameUserSettings.ini").write_bytes(ini_bytes)

            sav_rel = save_dir.as_posix().lstrip("/")
            cfg_rel = cfg_dir.as_posix().lstrip("/")
            remote = {
                f"drive-0/{sav_rel}/SaveSlot_0_TT.sav": big_sav,
                f"drive-0/{cfg_rel}/GameUserSettings.ini": ini_bytes,
            }
            backend = _FakeBackend(remote_files=remote)
            ludusavi = _FakeLudusavi([cfg_dir / "GameUserSettings.ini"])
            game = mod.PcGameEntry(
                name="Lego Batman: Legacy of the Dark Knight",
                launcher="steam",
                app_id="2219794449",
                preferred_prefix_path=str(root / "iso"),
            )
            cfg = mod.PcSyncConfig(state_dir=root / "state")
            state: dict = {"games": {}}

            # Rule 1: settings-only (.ini) cannot overwrite real saves automatically
            res_blocked = mod.sync_pc_game(
                game,
                config=cfg,
                backend=backend,
                ludusavi=ludusavi,
                state=state,
                mode="push",
            )
            self.assertEqual(res_blocked.action, "skipped_corrupt")
            self.assertIn("configurações", res_blocked.detail)
            self.assertEqual(backend.pushed_dirs, [])

            # Rule 2: >80% drop on >=32 KiB primary saves is blocked automatically
            tiny_sav = save_dir / "SaveSlot_0_TT.sav"
            tiny_sav.write_bytes(b"B" * 5_000)
            ludusavi2 = _FakeLudusavi([tiny_sav, cfg_dir / "GameUserSettings.ini"])
            res_drop = mod.sync_pc_game(
                game,
                config=cfg,
                backend=backend,
                ludusavi=ludusavi2,
                state=state,
                mode="push",
            )
            self.assertEqual(res_drop.action, "skipped_corrupt")
            self.assertIn(">80%", res_drop.detail)
            self.assertEqual(backend.pushed_dirs, [])

            # Manual force_push bypasses regression guard
            res_forced = mod.sync_pc_game(
                game,
                config=cfg,
                backend=backend,
                ludusavi=ludusavi2,
                state=state,
                mode="push",
                force_push=True,
            )
            self.assertEqual(res_forced.action, "pushed")
            self.assertEqual(len(backend.pushed_dirs), 1)

    def test_legacy_dual_prefix_archive_prefers_largest_file_when_seeding_empty_prefix(self):
        mod = _load_pc_save_sync()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            p_old = (root / "home/u/.local/share/Steam/steamapps/compatdata/4054393915/pfx/drive_c/users/steamuser/AppData/LocalLow/Ved/Megabonk/Saves/CloudDir/123").as_posix().lstrip("/")
            p_small = (root / "hd500/MemCardLibrary/prefixes/megabonk/pfx/drive_c/users/steamuser/AppData/LocalLow/Ved/Megabonk/Saves/CloudDir/123").as_posix().lstrip("/")
            new_pfx = root / "new_iso"
            (new_pfx / "pfx").mkdir(parents=True)

            big_prog = b"R" * 11_776
            small_prog = b"x" * 1_388
            backend = _FakeBackend(
                remote_files={
                    f"drive-0/{p_old}/progression.json": big_prog,
                    f"drive-0/{p_small}/progression.json": small_prog,
                }
            )
            ludusavi = _FakeLudusavi([])
            game = mod.PcGameEntry(
                name="Megabonk",
                launcher="steam",
                app_id="4054393915",
                preferred_prefix_path=str(new_pfx),
            )
            cfg = mod.PcSyncConfig(state_dir=root / "state")
            state: dict = {"games": {}}
            res = mod.sync_pc_game(
                game,
                config=cfg,
                backend=backend,
                ludusavi=ludusavi,
                state=state,
                mode="sync",
            )
            self.assertEqual(res.action, "pulled")
            target = new_pfx / "pfx/drive_c/users/steamuser/AppData/LocalLow/Ved/Megabonk/Saves/CloudDir/123/progression.json"
            self.assertEqual(target.read_bytes(), big_prog)

    def test_partial_isolated_prefix_with_existing_ini_still_receives_missing_sav_files(self):
        mod = _load_pc_save_sync()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old_sav_dir = root / "old/pfx/drive_c/users/steamuser/AppData/Local/WB/LEGO/SaveGames/steam/123"
            old_cfg_dir = root / "old/pfx/drive_c/users/steamuser/AppData/Local/Dinner/Saved/Config/Windows"
            iso_pfx = root / "iso"
            iso_cfg_dir = iso_pfx / "pfx/drive_c/users/steamuser/AppData/Local/Dinner/Saved/Config/Windows"
            old_sav_dir.mkdir(parents=True)
            old_cfg_dir.mkdir(parents=True)
            iso_cfg_dir.mkdir(parents=True)

            sav_bytes = b"Z" * 100_000
            ini_bytes = b"[Settings]\nFullscreen=1\n"
            (old_sav_dir / "SaveSlot_0_TT.sav").write_bytes(sav_bytes)
            (old_cfg_dir / "GameUserSettings.ini").write_bytes(ini_bytes)
            (iso_cfg_dir / "GameUserSettings.ini").write_bytes(b"[Settings]\nFullscreen=0\n")

            sav_rel = old_sav_dir.as_posix().lstrip("/")
            cfg_rel = old_cfg_dir.as_posix().lstrip("/")
            backend = _FakeBackend(
                remote_files={
                    f"drive-0/{sav_rel}/SaveSlot_0_TT.sav": sav_bytes,
                    f"drive-0/{cfg_rel}/GameUserSettings.ini": ini_bytes,
                }
            )
            ludusavi = _FakeLudusavi([iso_cfg_dir / "GameUserSettings.ini"])
            game = mod.PcGameEntry(
                name="Lego Batman: Legacy of the Dark Knight",
                launcher="steam",
                app_id="2219794449",
                preferred_prefix_path=str(iso_pfx),
            )
            cfg = mod.PcSyncConfig(state_dir=root / "state")
            state: dict = {"games": {}}
            res = mod.sync_pc_game(
                game,
                config=cfg,
                backend=backend,
                ludusavi=ludusavi,
                state=state,
                mode="pull",
                force_pull=True,
            )
            self.assertEqual(res.action, "pulled")
            target_sav = iso_pfx / "pfx/drive_c/users/steamuser/AppData/Local/WB/LEGO/SaveGames/steam/123/SaveSlot_0_TT.sav"
            self.assertTrue(target_sav.is_file())
            self.assertEqual(target_sav.read_bytes(), sav_bytes)
            self.assertEqual((iso_cfg_dir / "GameUserSettings.ini").read_bytes(), ini_bytes)

    def test_deduplicate_pc_game_entries_and_find_config_game_handle_release_noise(self):
        mod = _load_pc_save_sync()
        with tempfile.TemporaryDirectory() as tmp:
            save_dir = Path(tmp) / "ultrakill-saves"
            save_dir.mkdir(parents=True)
            noisy = mod.PcGameEntry(
                name="ULTRAKILL SteamRIP com",
                launcher="steam",
                app_id="424242",
                app_ids=["424242"],
                is_non_steam=True,
                pre_registered=True,
                wrapped=True,
                auto_sync_disabled=False,
                exe_path="/games/ULTRAKILL/ULTRAKILL.exe",
                preferred_prefix_path="/mnt/ssd/prefixes/ultrakill",
                shortcuts_vdf_path="/steam/shortcuts.vdf",
                custom_save_paths=["/custom/ultrakill"],
                process_names=["ULTRAKILL.exe"],
            )
            clean = mod.PcGameEntry(
                name="Ultrakill",
                launcher="ludusavi",
                pre_registered=False,
                wrapped=False,
                save_dirs=[str(save_dir)],
                process_names=["ultrakill.exe"],
            )
            other = mod.PcGameEntry(name="Portal 2", launcher="steam", app_id="620")
            p1 = mod.PcGameEntry(name="Portal", launcher="steam", app_id="400")

            deduped, merged = mod.deduplicate_pc_game_entries([noisy, clean, other, p1])
            self.assertEqual(merged, 1)
            self.assertEqual(len(deduped), 3)

            uk = deduped[0]
            self.assertEqual(uk.name, "Ultrakill")
            self.assertEqual(uk.launcher, "steam")
            self.assertEqual(uk.app_id, "424242")
            self.assertTrue(uk.wrapped)
            self.assertFalse(uk.pre_registered)
            self.assertEqual(uk.save_dirs, [str(save_dir)])
            self.assertEqual(uk.custom_save_paths, ["/custom/ultrakill"])
            self.assertEqual(uk.exe_path, "/games/ULTRAKILL/ULTRAKILL.exe")
            self.assertEqual(uk.preferred_prefix_path, "/mnt/ssd/prefixes/ultrakill")

            # Legacy LaunchOptions with noisy name must still resolve to merged clean entry
            found = mod._find_config_game(deduped, "ULTRAKILL SteamRIP com")
            self.assertIsNotNone(found)
            self.assertEqual(found.name, "Ultrakill")

            self.assertEqual(mod.canonical_game_key("Rune Factory 4 Special"), "rune factory 4 special")
            self.assertEqual(mod.canonical_game_key("X-COM"), "x com")
            self.assertNotEqual(mod.canonical_game_key("Portal"), mod.canonical_game_key("Portal 2"))
            self.assertNotEqual(mod.canonical_game_key("Hades"), mod.canonical_game_key("Hades II"))

    def test_non_steam_install_dir_saves_sync_and_cross_pc_restore(self):
        mod = _load_pc_save_sync()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = root / "manifest.yaml"
            manifest.write_text(
                "\n".join(
                    [
                        "---",
                        "Ultrakill:",
                        "  files:",
                        '    "<root>/steamapps/common/ULTRAKILL/Saves":',
                        "      tags:",
                        "        - save",
                        "      when:",
                        "        - os: windows",
                        "          store: steam",
                        '    "<base>/options.ron":',
                        "      tags:",
                        "        - config",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            # PC 1: jogo Non-Steam com Saves/Slot1/generalprogress.bepis
            pc1_root = root / "pc1/MemCardLibrary/pc-games/ULTRAKILL"
            pc1_slot = pc1_root / "Saves/Slot1"
            pc1_slot.mkdir(parents=True)
            pc1_exe = pc1_root / "ULTRAKILL.exe"
            pc1_exe.write_bytes(b"MZ")
            (pc1_root / "options.ron").write_bytes(b"config-only")
            save_payload = b"bepis-save-slot-1" * 10
            (pc1_slot / "generalprogress.bepis").write_bytes(save_payload)

            backend = _FakeBackend()
            ludusavi = _FakeLudusavi([])  # Ludusavi retorna vazio para Non-Steam
            game_pc1 = mod.PcGameEntry(
                name="Ultrakill",
                launcher="steam",
                app_id="2288937755",
                is_non_steam=True,
                pre_registered=True,
                exe_path=str(pc1_exe),
            )
            cfg = mod.PcSyncConfig(state_dir=root / "state1")
            state1: dict = {"games": {}}

            with patch.object(mod, "default_ludusavi_manifest_path", return_value=manifest):
                res_push = mod.sync_pc_game(
                    game_pc1,
                    config=cfg,
                    backend=backend,
                    ludusavi=ludusavi,
                    state=state1,
                    mode="push",
                )
            self.assertEqual(res_push.action, "pushed")
            self.assertFalse(game_pc1.pre_registered)
            self.assertEqual(game_pc1.custom_save_paths, [str(pc1_root / "Saves")])
            self.assertEqual(game_pc1.save_dirs, [str(pc1_root / "Saves")])
            self.assertFalse(any("options.ron" in k for k in backend.remote_files))
            self.assertIn("custom_mapping.json", backend.remote_files)

            # Verifica que custom_mapping.json não altera hash_ludusavi_game_dir
            stage_a = root / "stage_a"
            stage_b = root / "stage_b"
            (stage_a / "custom_saves/0").mkdir(parents=True)
            (stage_b / "custom_saves/0").mkdir(parents=True)
            (stage_a / "custom_saves/0/a.sav").write_bytes(b"123")
            (stage_b / "custom_saves/0/a.sav").write_bytes(b"123")
            (stage_a / "custom_mapping.json").write_text('{"a": 1}', encoding="utf-8")
            (stage_b / "custom_mapping.json").write_text('{"b": 2}', encoding="utf-8")
            self.assertEqual(
                mod.hash_ludusavi_game_dir(stage_a),
                mod.hash_ludusavi_game_dir(stage_b),
            )

            # PC 2: outro caminho de instalação sem pasta Saves ainda criada
            pc2_root = root / "pc2/MemCardLibrary/pc-games/ULTRAKILL"
            pc2_root.mkdir(parents=True)
            pc2_exe = pc2_root / "ULTRAKILL.exe"
            pc2_exe.write_bytes(b"MZ")
            game_pc2 = mod.PcGameEntry(
                name="Ultrakill",
                launcher="steam",
                app_id="2288937755",
                is_non_steam=True,
                pre_registered=True,
                exe_path=str(pc2_exe),
            )
            cfg2 = mod.PcSyncConfig(state_dir=root / "state2")
            state2: dict = {"games": {}}

            with patch.object(mod, "default_ludusavi_manifest_path", return_value=manifest):
                res_pull = mod.sync_pc_game(
                    game_pc2,
                    config=cfg2,
                    backend=backend,
                    ludusavi=ludusavi,
                    state=state2,
                    mode="pull",
                    force_pull=True,
                )
            self.assertEqual(res_pull.action, "pulled")
            self.assertIn("1 pasta(s)", res_pull.detail)
            restored = pc2_root / "Saves/Slot1/generalprogress.bepis"
            self.assertTrue(restored.is_file())
            self.assertEqual(restored.read_bytes(), save_payload)

    def test_up_to_date_persists_ludusavi_resolved_paths_without_mutating_save_dirs(self):
        mod = _load_pc_save_sync()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            save_file = root / "home/u/VampireSurvivors/SaveData.sav"
            save_file.parent.mkdir(parents=True)
            save_file.write_bytes(b"vs-save-bytes")
            rel = f"drive-0/{save_file.as_posix().lstrip('/')}"

            ludusavi = _FakeLudusavi(backup_files=[save_file])
            # Remote stage matches local byte-for-byte -> action == "up_to_date"
            backend = _FakeBackend(remote_files={rel: b"vs-save-bytes"})
            game = mod.PcGameEntry(name="Vampire Survivors", save_dirs=[])
            cfg = mod.PcSyncConfig(state_dir=root / "state")
            state: dict = {"games": {}}

            res = mod.sync_pc_game(
                game,
                config=cfg,
                backend=backend,
                ludusavi=ludusavi,
                state=state,
                mode="sync",
            )
            self.assertEqual(res.action, "up_to_date")
            self.assertEqual(game.save_dirs, [])
            gstate = state["games"][game.slug]
            self.assertEqual(gstate["ludusavi_resolved_dirs"], [str(save_file.parent)])
            self.assertEqual(
                gstate["ludusavi_stage_files"],
                [{"rel": rel, "path": str(save_file)}],
            )

    def test_display_platform_returns_switch_without_forcing_recompilados(self):
        from saves.templatetags.saves_extras import display_platform

        self.assertEqual(display_platform("Nintendo Switch"), "Switch")
        self.assertEqual(display_platform(" switch "), "Switch")
        self.assertEqual(display_platform("Recompilados"), "Recompilados")
        self.assertEqual(display_platform("SNES"), "SNES")
        self.assertEqual(display_platform("GBA"), "GBA")
