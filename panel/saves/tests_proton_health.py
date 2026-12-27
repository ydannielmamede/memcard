from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.test import SimpleTestCase


def _load_pc_save_sync():
    script = Path(__file__).resolve().parent / "client_scripts" / "pc_save_sync.py"
    spec = importlib.util.spec_from_file_location("pc_save_sync_proton_health_test", script)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


class _NoopBackend:
    last_pulled_archive = None

    def pull_game_dir(self, game_name: str, dest_dir: Path, *, archive_name: str | None = None) -> bool:
        return False

    def push_game_dir(self, src_dir: Path, game_name: str) -> None:
        return None


class _NoopLudusavi:
    def backup(self, game_name: str, dest_root: Path) -> None:
        return None

    def restore(self, game_name: str, src_root: Path) -> None:
        return None


class ProtonHealthTests(SimpleTestCase):
    def test_inspect_proton_prefix_health_variants(self):
        mod = _load_pc_save_sync()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            # 1. Prefixo não inicializado -> saudável
            uninit = root / "uninit"
            uninit.mkdir()
            ok, reason = mod.inspect_proton_prefix_health(uninit)
            self.assertTrue(ok)
            self.assertEqual(reason, "uninitialized")

            # 2. Prefixo saudável com symlinks válidos
            lib_dir = root / "proton_lib"
            lib_dir.mkdir()
            real_k32 = lib_dir / "kernel32.dll"
            real_nt = lib_dir / "ntdll.dll"
            real_k32.write_bytes(b"MZ" + b"0" * 100)
            real_nt.write_bytes(b"MZ" + b"0" * 100)

            healthy_sym = root / "healthy_sym"
            s32 = healthy_sym / "pfx/drive_c/windows/system32"
            s32.mkdir(parents=True)
            (s32 / "kernel32.dll").symlink_to(real_k32)
            (s32 / "ntdll.dll").symlink_to(real_nt)
            ok, reason = mod.inspect_proton_prefix_health(healthy_sym)
            self.assertTrue(ok)
            self.assertEqual(reason, "ok")

            # 3. Prefixo saudável com arquivo real > 0 bytes
            healthy_file = root / "healthy_file"
            s32f = healthy_file / "pfx/drive_c/windows/system32"
            s32f.mkdir(parents=True)
            (s32f / "kernel32.dll").write_bytes(b"MZ" + b"1" * 128)
            (s32f / "ntdll.dll").write_bytes(b"MZ" + b"2" * 128)
            ok, reason = mod.inspect_proton_prefix_health(healthy_file)
            self.assertTrue(ok)
            self.assertEqual(reason, "ok")

            # 4. Prefixo corrompido: kernel32.dll 0 bytes
            zero_pfx = root / "zero_pfx"
            s32z = zero_pfx / "pfx/drive_c/windows/system32"
            s32z.mkdir(parents=True)
            (s32z / "kernel32.dll").write_bytes(b"")
            (s32z / "ntdll.dll").write_bytes(b"")
            ok, reason = mod.inspect_proton_prefix_health(zero_pfx)
            self.assertFalse(ok)
            self.assertIn("0 bytes", reason)
            self.assertIn("kernel32.dll", reason)

            # 5. Prefixo corrompido: symlink quebrado
            broken_sym = root / "broken_sym"
            s32b = broken_sym / "pfx/drive_c/windows/system32"
            s32b.mkdir(parents=True)
            (s32b / "kernel32.dll").symlink_to(root / "does_not_exist.dll")
            (s32b / "ntdll.dll").write_bytes(b"MZ" + b"3" * 32)
            ok, reason = mod.inspect_proton_prefix_health(broken_sym)
            self.assertFalse(ok)
            self.assertIn("symlink quebrado", reason)

    def test_inspect_proton_tool_health(self):
        mod = _load_pc_save_sync()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            empty_tool = root / "empty_tool"
            empty_tool.mkdir()
            ok, reason = mod.inspect_proton_tool_health(empty_tool)
            self.assertTrue(ok)
            self.assertEqual(reason, "no_default_pfx")

            broken_tool = root / "GE-Proton-broken"
            bs32 = broken_tool / "files/share/default_pfx/drive_c/windows/system32"
            bs32.mkdir(parents=True)
            (bs32 / "kernel32.dll").write_bytes(b"")
            (bs32 / "ntdll.dll").write_bytes(b"")
            ok, reason = mod.inspect_proton_tool_health(broken_tool)
            self.assertFalse(ok)
            self.assertIn("default_pfx corrompido", reason)

            good_tool = root / "Proton-good"
            real_k32 = good_tool / "files/lib/wine/x86_64-windows/kernel32.dll"
            real_nt = good_tool / "files/lib/wine/x86_64-windows/ntdll.dll"
            real_k32.parent.mkdir(parents=True)
            real_k32.write_bytes(b"MZ" + b"a" * 64)
            real_nt.write_bytes(b"MZ" + b"b" * 64)
            gs32 = good_tool / "files/share/default_pfx/drive_c/windows/system32"
            gs32.mkdir(parents=True)
            (gs32 / "kernel32.dll").symlink_to(real_k32)
            (gs32 / "ntdll.dll").symlink_to(real_nt)
            ok, reason = mod.inspect_proton_tool_health(good_tool)
            self.assertTrue(ok)
            self.assertEqual(reason, "ok")

    def test_wrap_game_auto_repairs_prefix_and_preserves_saves_and_warns_broken_tool(self):
        mod = _load_pc_save_sync()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            compat_dir = root / "steamapps/compatdata/4054393915"
            s32 = compat_dir / "pfx/drive_c/windows/system32"
            s32.mkdir(parents=True)
            (compat_dir / "version").write_text("11.0-100\n", encoding="utf-8")
            (s32 / "kernel32.dll").write_bytes(b"")
            (s32 / "ntdll.dll").write_bytes(b"")

            save_file = (
                compat_dir
                / "pfx/drive_c/users/steamuser/AppData/LocalLow/Ved/Megabonk/Saves/progress.json"
            )
            save_file.parent.mkdir(parents=True)
            save_file.write_bytes(b'{"gold": 999}')

            temp_file = compat_dir / "pfx/drive_c/users/steamuser/AppData/Local/Temp/ignore.tmp"
            temp_file.parent.mkdir(parents=True)
            temp_file.write_bytes(b"tmpdata")

            # Ferramenta Proton com default_pfx quebrado
            broken_tool = root / "compatibilitytools.d/GE-Proton11-19-x86_64"
            bs32 = broken_tool / "files/share/default_pfx/drive_c/windows/system32"
            bs32.mkdir(parents=True)
            (bs32 / "kernel32.dll").write_bytes(b"")
            (bs32 / "ntdll.dll").write_bytes(b"")
            proton_bin = broken_tool / "proton"
            proton_bin.write_text("#!/bin/sh\n", encoding="utf-8")

            state_dir = root / "state"
            cfg = mod.PcSyncConfig(state_dir=state_dir, notify_on_sync=True)
            game = mod.PcGameEntry(
                name="Megabonk",
                launcher="steam",
                app_id="4054393915",
                wrapped=True,
            )

            class _FakeProc:
                returncode = 0

            notifs: list[tuple[str, str]] = []

            def _fake_notify(title, body, **_kwargs):
                notifs.append((title, body))

            with patch.dict(os.environ, {"STEAM_COMPAT_DATA_PATH": str(compat_dir)}):
                with patch.object(mod, "send_desktop_notification", side_effect=_fake_notify):
                    with patch.object(
                        mod,
                        "sync_pc_game",
                        return_value=mod.PcSyncResult(game="Megabonk", action="up_to_date", detail="ok"),
                    ):
                        rc = mod.run_wrapped_game(
                            game,
                            [str(proton_bin), "waitforexitandrun", "/games/Megabonk.exe"],
                            config=cfg,
                            backend=_NoopBackend(),
                            ludusavi=_NoopLudusavi(),
                            state={"games": {}},
                            runner=lambda cmd, check=False: _FakeProc(),
                        )

            self.assertEqual(rc, 0)
            # version e system32 corrompidos foram removidos para o Proton recriar do zero
            self.assertFalse((compat_dir / "version").exists())
            self.assertFalse((compat_dir / "pfx/drive_c/windows/system32").exists())
            # Save do usuário preservado tanto no prefixo quanto no backup de segurança
            self.assertTrue(save_file.is_file())
            self.assertEqual(save_file.read_bytes(), b'{"gold": 999}')
            self.assertFalse(temp_file.exists())
            safety_matches = list((state_dir / "safety").rglob("progress.json"))
            self.assertEqual(len(safety_matches), 1)
            self.assertEqual(safety_matches[0].read_bytes(), b'{"gold": 999}')

            # Eventos registrados e notificações emitidas para reparo + ferramenta quebrada
            events_path = state_dir / "events.jsonl"
            events = [json.loads(line) for line in events_path.read_text(encoding="utf-8").splitlines()]
            messages = " ".join(e["message"] for e in events)
            self.assertIn("reparado automaticamente", messages)
            self.assertIn("GE-Proton11-19-x86_64", messages)
            notif_titles = " ".join(t for t, _ in notifs)
            self.assertIn("Prefixo Proton reparado", notif_titles)
            self.assertIn("GE-Proton11-19-x86_64", notif_titles)

    def test_wrapper_preserves_steam_compat_data_path_and_preferred_prefix(self) -> None:
        mod = _load_pc_save_sync()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # 1. Preservação de STEAM_COMPAT_DATA_PATH (com espaços) + MANGOHUD=1
            existing_lo = 'STEAM_COMPAT_DATA_PATH="/mnt/ssd/My Prefixes/demo" MANGOHUD=1 "/old/memcard-pc-sync" --game "Demo Game" --wrap -- %command%'
            new_lo = '"/home/u/.local/bin/memcard-pc-sync" --game "Demo Game" --wrap -- %command%'
            replaced = mod._replace_memcard_wrapper_value(existing_lo, new_lo, escaped_quotes=False)
            self.assertEqual(
                replaced,
                'STEAM_COMPAT_DATA_PATH="/mnt/ssd/My Prefixes/demo" MANGOHUD=1 "/home/u/.local/bin/memcard-pc-sync" --game "Demo Game" --wrap -- %command%',
            )
            stripped = mod._strip_memcard_wrapper_value(replaced, escaped_quotes=False)
            self.assertEqual(
                stripped,
                'STEAM_COMPAT_DATA_PATH="/mnt/ssd/My Prefixes/demo" MANGOHUD=1 %command%',
            )

            # 2. Escaped quotes (localconfig.vdf)
            lc = root / "localconfig.vdf"
            lc.write_text(
                '"UserLocalConfigStore"\n{\n\t"Software"\n\t{\n\t\t"Valve"\n\t\t{\n\t\t\t"Steam"\n\t\t\t{\n\t\t\t\t"apps"\n\t\t\t\t{\n\t\t\t\t\t"12345"\n\t\t\t\t\t{\n\t\t\t\t\t\t"LaunchOptions"\t\t"STEAM_COMPAT_DATA_PATH=\\"/mnt/ssd/My Prefixes/demo\\" %command%"\n\t\t\t\t\t}\n\t\t\t\t}\n\t\t\t}\n\t\t}\n\t}\n}\n',
                encoding="utf-8",
            )
            sync_bin = root / "memcard-pc-sync"
            self.assertTrue(mod.wrap_steam_launch_options(lc, app_id="12345", game_name="Demo Game", sync_bin=sync_bin))
            wrapped_txt = lc.read_text(encoding="utf-8")
            self.assertIn('STEAM_COMPAT_DATA_PATH=\\"/mnt/ssd/My Prefixes/demo\\"', wrapped_txt)
            self.assertIn("memcard-pc-sync", wrapped_txt)
            self.assertTrue(mod.unwrap_steam_launch_options(lc, app_id="12345"))
            unwrapped_txt = lc.read_text(encoding="utf-8")
            self.assertIn('STEAM_COMPAT_DATA_PATH=\\"/mnt/ssd/My Prefixes/demo\\"', unwrapped_txt)
            self.assertNotIn("memcard-pc-sync", unwrapped_txt)

            # 3. Priorização de preferred_prefix_path e STEAM_COMPAT_DATA_PATH
            pref = root / "isolated"
            pref_user = pref / "pfx" / "drive_c" / "users" / "steamuser"
            pref_user.mkdir(parents=True)
            game = mod.PcGameEntry(
                name="Demo Game",
                launcher="steam",
                app_id="12345",
                preferred_prefix_path=str(pref),
            )
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop("STEAM_COMPAT_DATA_PATH", None)
                self.assertEqual(mod._resolve_compat_dir_for_wrap(game), pref)
                roots = mod._discover_steam_compatdata_user_roots(game)
                self.assertTrue(roots)
                self.assertEqual(roots[0], pref_user)
            env_pfx = root / "env_pfx"
            env_user = env_pfx / "pfx" / "drive_c" / "users" / "steamuser"
            env_user.mkdir(parents=True)
            with patch.dict(os.environ, {"STEAM_COMPAT_DATA_PATH": str(env_pfx)}):
                self.assertEqual(mod._resolve_compat_dir_for_wrap(game), env_pfx)
                roots_env = mod._discover_steam_compatdata_user_roots(game)
                self.assertEqual(roots_env[0], env_user)

