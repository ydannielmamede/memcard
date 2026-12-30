from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
import shutil
import zipfile

from django.test import SimpleTestCase

from .tests_pc_sync_restore import _FakeBackend, _FakeLudusavi, _load_pc_save_sync
from .tests_switch_pc_sync import _load_switch_pc_sync


class UniversalSyncTests(SimpleTestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.pc = _load_pc_save_sync()
        self.game = self.pc.PcGameEntry("Demo")
        self.cfg = self.pc.PcSyncConfig(state_dir=self.root / "state", notify_on_sync=False)
        self.slot = self.root / "slot.sav"
        self.slot.write_bytes(b"LOCAL" * 256)
        self.rel = "drive-0/" + self.slot.as_posix().lstrip("/")
        self.ludu = _FakeLudusavi([self.slot])

    def test_mobile_archive_is_visible_but_ambiguous_layout_is_blocked(self):
        archive = "Android - phone - 20261229T220000Z.zip"
        backend = self.pc.RclonePcBackend("test:")
        listing = SimpleNamespace(returncode=0, stdout="Demo_01-01-2026_01-01-01.zip\n" + archive)
        with patch.object(self.pc.subprocess, "run", return_value=listing):
            self.assertEqual(backend._latest_game_archive("Demo"), archive)
        remote = _FakeBackend({"drive-0/memcard/slot.sav": b"mobile"}, archive)
        result = self.pc.sync_pc_game(self.game, config=self.cfg, backend=remote, ludusavi=self.ludu, state={})
        self.assertEqual(result.action, "error")
        self.assertFalse(remote.pushed_dirs)
        self.assertEqual(self.ludu.restore_calls, 0)

    def test_real_rclone_preserves_foreign_and_legacy_files(self):
        if not shutil.which("rclone"):
            self.skipTest("rclone não instalado")
        remote = self.root / "remote" / "Demo"
        remote.mkdir(parents=True)
        phone = remote / "Android - mobile - 20261229T223000Z.zip"
        with zipfile.ZipFile(phone, "w") as zf:
            zf.writestr("drive-0/memcard/save", b"phone")
        (remote / "old.dat").write_bytes(b"legacy")
        (remote / "other.zip").write_bytes(b"foreign")
        before = {f: f.read_bytes() for f in remote.iterdir()}
        self.ludu.backup("Demo", self.root / "stage")
        backend = self.pc.RclonePcBackend(str(remote.parent))
        backend.push_game_dir(self.root / "stage" / "Demo", "Demo")
        self.assertEqual(len(list(remote.iterdir())), 4)
        for path, data in before.items():
            self.assertEqual(path.read_bytes(), data)
