from __future__ import annotations

import importlib.util
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.test import SimpleTestCase


def _load_pc_save_sync():
    script = Path(__file__).resolve().parent / "client_scripts" / "pc_save_sync.py"
    spec = importlib.util.spec_from_file_location("pc_save_sync_notif_test", script)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


class PcSyncNotificationsAndPathSafetyTests(SimpleTestCase):
    def test_run_wrapped_game_notifies_on_launch_and_exit_for_pushed_and_noop(self):
        mod = _load_pc_save_sync()
        with tempfile.TemporaryDirectory() as tmp:
            cfg = mod.PcSyncConfig(state_dir=Path(tmp), notify_on_sync=True)
            game = mod.PcGameEntry(name="Hollow Knight", launcher="steam", app_id="367520", wrapped=True)
            state: dict = {"games": {}}
            notifs: list[tuple[str, str, str]] = []

            def fake_notify(title, body, *, enabled=True, icon="emblem-synchronizing", urgency="normal"):
                if enabled:
                    notifs.append((title, body, urgency))

            fake_proc = type("_P", (), {"returncode": 0})()

            # Caso 1: launch noop + exit pushed
            seq = [
                mod.PcSyncResult(game="Hollow Knight", action="noop", detail="já atualizado"),
                mod.PcSyncResult(game="Hollow Knight", action="pushed", detail="enviado"),
            ]
            with (
                patch.object(mod, "sync_pc_game", side_effect=seq),
                patch.object(mod, "send_desktop_notification", side_effect=fake_notify),
                patch.object(mod, "publish_pc_client_status"),
            ):
                rc = mod.run_wrapped_game(
                    game,
                    ["true"],
                    config=cfg,
                    backend=None,
                    ludusavi=None,
                    state=state,
                    runner=lambda cmd, check=False: fake_proc,
                )
            self.assertEqual(rc, 0)
            self.assertEqual(len(notifs), 2)
            self.assertIn("MemCard ativo", notifs[0][0])
            self.assertIn("Save enviado para o servidor", notifs[1][1])

            # Caso 2: launch pulled + exit noop
            notifs.clear()
            seq2 = [
                mod.PcSyncResult(game="Hollow Knight", action="pulled", detail="baixado"),
                mod.PcSyncResult(game="Hollow Knight", action="noop", detail="inalterado"),
            ]
            with (
                patch.object(mod, "sync_pc_game", side_effect=seq2),
                patch.object(mod, "send_desktop_notification", side_effect=fake_notify),
                patch.object(mod, "publish_pc_client_status"),
            ):
                mod.run_wrapped_game(
                    game,
                    ["true"],
                    config=cfg,
                    backend=None,
                    ludusavi=None,
                    state=state,
                    runner=lambda cmd, check=False: fake_proc,
                )
            self.assertEqual(len(notifs), 2)
            self.assertIn("baixado da nuvem", notifs[0][1])
            self.assertIn("já está atualizado no servidor", notifs[1][1])

            # Caso 3: exit up_to_date (save inalterado após push)
            notifs.clear()
            seq3 = [
                mod.PcSyncResult(game="Hollow Knight", action="up_to_date", detail="igual"),
                mod.PcSyncResult(game="Hollow Knight", action="up_to_date", detail="igual"),
            ]
            with (
                patch.object(mod, "sync_pc_game", side_effect=seq3),
                patch.object(mod, "send_desktop_notification", side_effect=fake_notify),
                patch.object(mod, "publish_pc_client_status"),
            ):
                mod.run_wrapped_game(
                    game,
                    ["true"],
                    config=cfg,
                    backend=None,
                    ludusavi=None,
                    state=state,
                    runner=lambda cmd, check=False: fake_proc,
                )
            self.assertEqual(len(notifs), 2)
            self.assertIn("já está atualizado no servidor", notifs[1][1])
            self.assertEqual(notifs[1][2], "normal")

            # Caso 4: exit skipped_empty (nenhum save local encontrado)
            notifs.clear()
            seq4 = [
                mod.PcSyncResult(game="Hollow Knight", action="skipped_empty", detail="sem save"),
                mod.PcSyncResult(game="Hollow Knight", action="skipped_empty", detail="Nenhum save local encontrado pelo Ludusavi."),
            ]
            with (
                patch.object(mod, "sync_pc_game", side_effect=seq4),
                patch.object(mod, "send_desktop_notification", side_effect=fake_notify),
                patch.object(mod, "publish_pc_client_status"),
            ):
                mod.run_wrapped_game(
                    game,
                    ["true"],
                    config=cfg,
                    backend=None,
                    ludusavi=None,
                    state=state,
                    runner=lambda cmd, check=False: fake_proc,
                )
            self.assertEqual(len(notifs), 2)
            self.assertNotIn("Falha ao enviar", notifs[1][0])
            self.assertIn("Nenhum save local encontrado", notifs[1][1])
            self.assertEqual(notifs[1][2], "normal")

    def test_ephemeral_appimage_mount_path_is_rejected_without_persistent_binary(self):
        mod = _load_pc_save_sync()
        ephemeral = Path("/tmp/.mount_MemCarXYZ123/usr/lib/MemCard Desktop/resources/pc-save-sync.py")
        self.assertTrue(mod._is_ephemeral_mount_path(ephemeral))
        self.assertFalse(mod._is_ephemeral_mount_path(Path("/home/user/.local/bin/memcard-pc-sync")))

        with tempfile.TemporaryDirectory() as fake_home:
            with patch.object(Path, "home", return_value=Path(fake_home)):
                self.assertIsNone(mod.resolve_persistent_sync_bin(ephemeral))

            persistent = Path(fake_home) / ".local" / "bin" / "memcard-pc-sync"
            persistent.parent.mkdir(parents=True, exist_ok=True)
            persistent.write_text("#!/usr/bin/env python3\n", encoding="utf-8")
            persistent.chmod(0o755)
            with patch.object(Path, "home", return_value=Path(fake_home)):
                self.assertEqual(mod.resolve_persistent_sync_bin(ephemeral), persistent)
