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

    def backup(self, game_name: str, dest_root: Path) -> None:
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

    def test_game_tombstone_purges_local_and_prevents_reupload(self):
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
            self.assertEqual(res.action, "deleted")
            self.assertFalse(save_file.exists())
            self.assertFalse(safety_zip.exists())
            self.assertEqual(backend.pushed_dirs, [])
            self.assertNotIn("last_synced_hash", state["games"]["hades"])
            self.assertEqual(state["games"]["hades"]["last_deleted_at"], tombstone["deleted_at"])
