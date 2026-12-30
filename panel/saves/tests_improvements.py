from __future__ import annotations

import importlib.util
import json
import os
import struct
import sys
import tempfile
from pathlib import Path
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from saves.models import DevicePairing
from saves.services import app_releases
from saves.version import PWA_CACHE_NAME


def _load_pc_sync_module():
    path = Path(__file__).resolve().parent / "client_scripts" / "pc_save_sync.py"
    spec = importlib.util.spec_from_file_location("pc_save_sync_test_mod", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _make_sample_shortcuts_vdf(app_id: int, app_name: str, launch_options: str = "") -> bytes:
    buf = bytearray()
    buf.append(0)
    buf.extend(b"shortcuts\x00")
    buf.append(0)
    buf.extend(b"0\x00")
    buf.append(2)
    buf.extend(b"appid\x00")
    buf.extend(struct.pack("<I", app_id))
    buf.append(1)
    buf.extend(b"appname\x00")
    buf.extend(app_name.encode("utf-8") + b"\x00")
    buf.append(1)
    buf.extend(b"Exe\x00")
    buf.extend(b'"/usr/bin/game"\x00')
    buf.append(1)
    buf.extend(b"LaunchOptions\x00")
    buf.extend(launch_options.encode("utf-8") + b"\x00")
    buf.append(8)
    buf.append(8)
    buf.append(8)
    return bytes(buf)


def _make_multi_shortcuts_vdf_with_tags(entries: list[tuple[int, str, str]]) -> bytes:
    buf = bytearray()
    buf.append(0)
    buf.extend(b"shortcuts\x00")
    for idx, (app_id, app_name, launch_options) in enumerate(entries):
        buf.append(0)
        buf.extend(f"{idx}\x00".encode("utf-8"))
        buf.append(2)
        buf.extend(b"appid\x00")
        buf.extend(struct.pack("<I", app_id))
        buf.append(1)
        buf.extend(b"AppName\x00")
        buf.extend(app_name.encode("utf-8") + b"\x00")
        buf.append(1)
        buf.extend(b"Exe\x00")
        buf.extend(b'"/usr/bin/game"\x00')
        buf.append(1)
        buf.extend(b"LaunchOptions\x00")
        buf.extend(launch_options.encode("utf-8") + b"\x00")
        buf.append(0)
        buf.extend(b"tags\x00")
        buf.append(8)
        buf.append(8)
    buf.append(8)
    buf.append(8)
    return bytes(buf)


class ImprovementsPanelTests(TestCase):
    def setUp(self):
        cache.clear()
        User = get_user_model()
        self.user = User.objects.create_superuser("admin", "admin@example.com", "pw123456!")
        self.client.force_login(self.user)

    def test_connect_page_renders_three_cards_without_self_update_banner(self):
        cache.clear()
        with (
            mock.patch.dict(os.environ, {"MEMCARD_DISABLE_RELEASE_FETCH": "1"}),
            mock.patch.object(app_releases, "_repo_android_releases_dir", return_value=Path("/nonexistent-android-releases")),
        ):
            resp = self.client.get(reverse("saves:connect_hub"))
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode("utf-8")
        self.assertIn('data-connect-tab="pc"', html)
        self.assertIn('data-connect-tab="mobile"', html)
        self.assertIn('data-connect-tab="webdav"', html)
        self.assertIn("Em breve", html)
        self.assertIn("Parear Android via QR Code", html)
        self.assertIn("btn-generate-android-qr", html)
        self.assertIn("Nintendo Switch (JKSV)", html)
        self.assertIn("RetroArch", html)
        self.assertNotIn("--self-update", html)
        self.assertNotIn("Agente desatualizado detectado", html)
        self.assertNotIn("memcard-srm.sh", html)

    def test_deep_link_pairing_has_no_secret_and_is_single_use(self):
        resp = self.client.post(reverse("saves:connect_desktop_deep_link"))
        self.assertEqual(resp.status_code, 201)
        data = resp.json()
        self.assertTrue(data["ok"])
        uri = data["deep_link"]
        self.assertTrue(uri.startswith("memcard://pair?"))
        self.assertNotIn("token", uri.lower())
        self.assertNotIn("secret", uri.lower())
        code = data["code"]
        self.assertEqual(len(code), 8)
        self.assertEqual(DevicePairing.objects.count(), 1)

        claim = self.client.post(
            reverse("saves:device_pairing_claim"),
            data=json.dumps({"code": code, "device_name": "Test-PC"}),
            content_type="application/json",
        )
        self.assertEqual(claim.status_code, 200)
        cdata = claim.json()
        self.assertTrue(cdata["ok"])
        self.assertEqual(cdata["status"], "paired")
        self.assertTrue(cdata["api_token"]["token"])

        # Reusing the same code must fail
        reuse = self.client.post(
            reverse("saves:device_pairing_claim"),
            data=json.dumps({"code": code, "device_name": "Test-PC"}),
            content_type="application/json",
        )
        self.assertEqual(reuse.status_code, 400)

    def test_updates_hub_and_dynamic_pwa_service_worker(self):
        with mock.patch.dict(os.environ, {"MEMCARD_DISABLE_RELEASE_FETCH": "1"}):
            resp = self.client.get(reverse("saves:updates_hub"))
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode("utf-8")
        self.assertIn("Painel Web", html)
        self.assertIn("Aplicativos oficiais", html)
        self.assertIn(PWA_CACHE_NAME, html)
        self.assertNotIn("--self-update", html)

        sw = self.client.get(reverse("saves:pwa_service_worker"))
        self.assertEqual(sw.status_code, 200)
        sw_js = sw.content.decode("utf-8")
        self.assertIn(PWA_CACHE_NAME, sw_js)
        self.assertNotIn('"memcard-pwa-v1"', sw_js)

    def test_app_releases_github_and_local_fallback_and_mobile_coming_soon(self):
        cache.clear()
        fake_gh = {
            "tag_name": "v2.8.0",
            "published_at": "2026-12-25T20:00:00Z",
            "assets": [
                {
                    "name": "MemCard_2.8.0_amd64.AppImage",
                    "size": 70_000_000,
                    "digest": "sha256:" + "a" * 64,
                    "browser_download_url": "https://github.com/example/memcard/releases/download/v2.8.0/MemCard_2.8.0_amd64.AppImage",
                }
            ],
        }
        with (
            mock.patch.object(app_releases, "_fetch_github_latest_release", return_value=fake_gh),
            mock.patch.object(app_releases, "_repo_android_releases_dir", return_value=Path("/nonexistent-android-releases")),
        ):
            res = app_releases.get_app_releases(force_refresh=True)
        self.assertEqual(res["pc_appimage"]["source"], "github")
        self.assertEqual(res["pc_appimage"]["version"], "2.8.0")
        self.assertEqual(res["pc_appimage"]["sha256"], "a" * 64)
        self.assertEqual(res["mobile_apk"]["status"], "coming_soon")

        with tempfile.TemporaryDirectory() as tmp:
            rel_dir = Path(tmp)
            app_file = rel_dir / "MemCard_2.7.5_amd64.AppImage"
            app_file.write_bytes(b"fake-appimage")
            with (
                mock.patch.dict(os.environ, {"PANEL_RELEASES_DIR": str(rel_dir)}),
                mock.patch.object(app_releases, "_fetch_github_latest_release", return_value=None),
            ):
                res_local = app_releases.get_app_releases(force_refresh=True)
            self.assertEqual(res_local["pc_appimage"]["source"], "local")
            self.assertEqual(res_local["pc_appimage"]["filename"], app_file.name)


class PcSaveSyncFixesTests(TestCase):
    def setUp(self):
        self.mod = _load_pc_sync_module()

    def test_ephemeral_mount_paths_rejected_and_not_persisted(self):
        self.assertTrue(self.mod._is_ephemeral_mount_path("/tmp/.mount_MemCarXYZ/usr/bin/rclone"))
        self.assertFalse(self.mod._is_ephemeral_mount_path("/home/user/.local/share/memcard-desktop/tools/rclone"))
        cfg = self.mod.PcSyncConfig(
            rclone_bin="/tmp/.mount_MemCarXYZ/usr/bin/rclone",
            ludusavi_bin="/tmp/.mount_MemCarXYZ/usr/bin/ludusavi",
        )
        d = cfg.to_dict()
        self.assertEqual(d["rclone_bin"], "rclone")
        self.assertEqual(d["ludusavi_bin"], "ludusavi")
        resolved = self.mod.resolve_memcard_tool("rclone", "/tmp/.mount_MemCarXYZ/usr/bin/rclone", "MEMCARD_RCLONE_BIN")
        self.assertNotIn("/.mount_", resolved)

    def test_shortcuts_vdf_roundtrip_backup_and_orphan_localconfig_cleanup(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sc_path = root / "shortcuts.vdf"
            raw = _make_sample_shortcuts_vdf(3123456789, "LEGO Batman", "")
            sc_path.write_bytes(raw)
            parsed = self.mod._parse_steam_binary_vdf_typed(raw)
            self.assertEqual(self.mod._serialize_steam_binary_vdf(parsed), raw)

            fake_bin = root / "memcard-pc-sync"
            fake_bin.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            fake_bin.chmod(0o755)

            changed = self.mod.wrap_steam_shortcut_launch_options(
                sc_path,
                app_id="3123456789",
                game_name="LEGO Batman",
                sync_bin=fake_bin,
            )
            self.assertTrue(changed)
            self.assertTrue(sc_path.with_name("shortcuts.vdf.memcard.bak").is_file())
            self.assertTrue(self.mod._steam_shortcut_has_memcard_wrapper(sc_path, "3123456789"))

            removed = self.mod.unwrap_steam_shortcut_launch_options(sc_path, app_id="3123456789")
            self.assertTrue(removed)
            self.assertFalse(self.mod._steam_shortcut_has_memcard_wrapper(sc_path, "3123456789"))

    def test_clean_desktop_env_strips_steam_preload_vars(self):
        with mock.patch.dict(
            os.environ,
            {
                "LD_PRELOAD": "/fake/gameoverlayrenderer.so",
                "LD_LIBRARY_PATH": "/fake/steam-runtime",
                "APPIMAGE": "/tmp/fake.AppImage",
                "WAYLAND_DISPLAY": "wayland-1",
            },
        ):
            clean = self.mod._clean_desktop_env()
        self.assertNotIn("LD_PRELOAD", clean)
        self.assertNotIn("LD_LIBRARY_PATH", clean)
        self.assertNotIn("APPIMAGE", clean)
        self.assertEqual(clean.get("WAYLAND_DISPLAY"), "wayland-1")

    def test_status_json_and_events_jsonl_written_atomically(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp)
            self.mod._write_status_and_event(
                state_dir,
                game="LEGO Batman",
                phase="post_exit",
                status="ok",
                message="Save enviado.",
                origin="wrapper",
                duration_ms=1400,
            )
            st = json.loads((state_dir / "status.json").read_text(encoding="utf-8"))
            self.assertEqual(st["status"], "ok")
            self.assertEqual(st["last_event"]["game"], "LEGO Batman")
            lines = (state_dir / "events.jsonl").read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual(len(lines), 1)
            self.assertEqual(json.loads(lines[0])["duration_ms"], 1400)

    def test_shortcuts_vdf_preserves_steam_root_terminator_and_upgrades_legacy_wrapper(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sc_path = root / "shortcuts.vdf"
            raw = _make_multi_shortcuts_vdf_with_tags(
                [
                    (4222491526, "REANIMAL", ""),
                    (
                        3631224242,
                        "LEGO Batman: Legacy of the Dark Knight",
                        '/home/u/.local/bin/memcard-pc-sync --game "LEGO Batman: Legacy of the Dark Knight" --wrap -- %command%',
                    ),
                ]
            )
            self.assertTrue(raw.endswith(b"tags\x00\x08\x08\x08\x08"))
            sc_path.write_bytes(raw)
            parsed = self.mod._parse_steam_binary_vdf_typed(raw)
            self.assertEqual(self.mod._serialize_steam_binary_vdf(parsed), raw)

            persistent_bin = root / "agents" / "memcard-pc-sync"
            persistent_bin.parent.mkdir(parents=True, exist_ok=True)
            persistent_bin.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            persistent_bin.chmod(0o755)

            # Should upgrade legacy ~/.local/bin wrapper to persistent_bin and keep 4x 0x08 tail
            changed = self.mod.wrap_steam_shortcut_launch_options(
                sc_path,
                app_id="3631224242",
                game_name="LEGO Batman: Legacy of the Dark Knight",
                sync_bin=persistent_bin,
            )
            self.assertTrue(changed)
            after = sc_path.read_bytes()
            self.assertTrue(after.endswith(b"tags\x00\x08\x08\x08\x08"))
            self.assertTrue(
                self.mod._steam_shortcut_has_memcard_wrapper(
                    sc_path, "3631224242", expected_sync_bin=persistent_bin
                )
            )
            self.assertFalse(self.mod._steam_shortcut_has_memcard_wrapper(sc_path, "4222491526"))

            # Idempotent once already pointing to persistent_bin
            self.assertFalse(
                self.mod.wrap_steam_shortcut_launch_options(
                    sc_path,
                    app_id="3631224242",
                    game_name="LEGO Batman: Legacy of the Dark Knight",
                    sync_bin=persistent_bin,
                )
            )

    def test_localconfig_upgrades_legacy_and_ephemeral_mount_wrapper(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lc_path = root / "localconfig.vdf"
            lc_path.write_text(
                '"UserLocalConfigStore"\n{\n\t"Software"\n\t{\n\t\t"Valve"\n\t\t{\n\t\t\t"Steam"\n\t\t\t{\n\t\t\t\t"apps"\n\t\t\t\t{\n'
                '\t\t\t\t\t"250760"\n\t\t\t\t\t{\n'
                '\t\t\t\t\t\t"LaunchOptions"\t\t"/tmp/.mount_old/memcard-pc-sync --game \\"Shovel Knight\\" --wrap -- %command% -novid"\n'
                '\t\t\t\t\t}\n\t\t\t\t}\n\t\t\t}\n\t\t}\n\t}\n}\n',
                encoding="utf-8",
            )
            persistent_bin = root / "agents" / "memcard-pc-sync"
            persistent_bin.parent.mkdir(parents=True, exist_ok=True)
            persistent_bin.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            persistent_bin.chmod(0o755)

            self.assertFalse(self.mod._steam_app_has_memcard_wrapper(lc_path, "250760"))
            self.assertTrue(
                self.mod.wrap_steam_launch_options(
                    lc_path,
                    app_id="250760",
                    game_name="Shovel Knight",
                    sync_bin=persistent_bin,
                )
            )
            text = lc_path.read_text(encoding="utf-8")
            self.assertIn(str(persistent_bin), text)
            self.assertIn("-novid", text)
            self.assertNotIn("/.mount_old", text)
            self.assertTrue(
                self.mod._steam_app_has_memcard_wrapper(
                    lc_path, "250760", expected_sync_bin=persistent_bin
                )
            )

    def test_cli_install_wrappers_exits_2_when_steam_is_running(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_path = root / "config.json"
            cfg_path.write_text(
                json.dumps(
                    {
                        "games": [
                            {
                                "name": "LEGO Batman: Legacy of the Dark Knight",
                                "launcher": "steam",
                                "app_id": "3631224242",
                                "app_ids": ["3631224242"],
                                "is_non_steam": True,
                                "wrapped": True,
                                "enabled": True,
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            fake_bin = root / "memcard-pc-sync"
            fake_bin.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            fake_bin.chmod(0o755)
            with (
                mock.patch.object(sys, "argv", [str(fake_bin), "--config", str(cfg_path), "--game", "LEGO Batman: Legacy of the Dark Knight", "--install-wrappers"]),
                mock.patch.object(self.mod, "_is_steam_running", return_value=True),
                mock.patch.object(self.mod, "discover_steam_shortcuts_files", return_value=[]),
                mock.patch.object(self.mod, "discover_steam_localconfigs", return_value=[]),
            ):
                rc = self.mod.main()
            self.assertEqual(rc, 2)

    def test_auto_sync_disabled_opt_out_respected_everywhere(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            steam_root = root / "Steam"
            lc_path = steam_root / "userdata" / "12345" / "config" / "localconfig.vdf"
            lc_path.parent.mkdir(parents=True, exist_ok=True)
            lc_path.write_text(
                '"UserLocalConfigStore"\n{\n'
                '\t"Software"\n\t{\n\t\t"Valve"\n\t\t{\n\t\t\t"Steam"\n\t\t\t{\n'
                '\t\t\t\t"apps"\n\t\t\t\t{\n'
                '\t\t\t\t\t"111"\n\t\t\t\t\t{\n\t\t\t\t\t\t"LastPlayed"\t\t"1700000000"\n\t\t\t\t\t}\n'
                '\t\t\t\t\t"222"\n\t\t\t\t\t{\n\t\t\t\t\t\t"LastPlayed"\t\t"1700000001"\n\t\t\t\t\t}\n'
                '\t\t\t\t}\n\t\t\t}\n\t\t}\n\t}\n}\n',
                encoding="utf-8",
            )
            save_a = root / "save_a"
            save_b = root / "save_b"
            save_a.mkdir()
            save_b.mkdir()
            persistent_bin = root / "agents" / "memcard-pc-sync"
            persistent_bin.parent.mkdir(parents=True, exist_ok=True)
            persistent_bin.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            persistent_bin.chmod(0o755)

            game_on = self.mod.PcGameEntry(
                name="Game On",
                launcher="steam",
                app_id="111",
                save_dirs=[str(save_a)],
                auto_sync_disabled=False,
            )
            game_off = self.mod.PcGameEntry(
                name="Game Off",
                launcher="steam",
                app_id="222",
                save_dirs=[str(save_b)],
                auto_sync_disabled=True,
            )
            changed, pending = self.mod.apply_wrappers_to_games(
                [game_on, game_off],
                sync_bin=persistent_bin,
                steam_roots=[steam_root],
                check_steam_running=False,
            )
            self.assertEqual(changed, 1)
            self.assertFalse(pending)
            self.assertTrue(game_on.wrapped)
            self.assertFalse(game_off.wrapped)

            watch_map = self.mod._build_watch_map([game_on, game_off])
            self.assertEqual(watch_map, {})

            # run_wrapped_game must bypass sync when auto_sync_disabled=True
            called_cmds: list[list[str]] = []

            class FakeProc:
                returncode = 0

            def fake_runner(cmd):
                called_cmds.append(list(cmd))
                return FakeProc()

            rc = self.mod.run_wrapped_game(
                game_off,
                ["/bin/true"],
                config=self.mod.PcSyncConfig(state_dir=root / "state"),
                backend=mock.Mock(),
                ludusavi=mock.Mock(),
                state={},
                runner=fake_runner,
            )
            self.assertEqual(rc, 0)
            self.assertEqual(called_cmds, [["/bin/true"]])

            # CLI --game unwrap sets auto_sync_disabled=True; bulk --install-wrappers skips it;
            # explicit --game --install-wrappers re-enables it.
            cfg_path = root / "config.json"
            self.mod.PcSyncConfig(
                state_dir=root / "state",
                games=[game_on, self.mod.PcGameEntry(name="Game Off", launcher="steam", app_id="222", save_dirs=[str(save_b)])],
            ).save(cfg_path)

            with (
                mock.patch.object(sys, "argv", [str(persistent_bin), "--config", str(cfg_path), "--game", "Game Off", "--unwrap"]),
                mock.patch.object(self.mod, "_is_steam_running", return_value=False),
                mock.patch.object(self.mod, "discover_steam_localconfigs", return_value=[lc_path]),
                mock.patch.object(self.mod, "discover_steam_shortcuts_files", return_value=[]),
                mock.patch.object(self.mod, "unwrap_pc_desktop_entries", return_value=0),
            ):
                self.assertEqual(self.mod.main(), 0)
            cfg_after_unwrap = self.mod.PcSyncConfig.from_file(cfg_path)
            by_name = {g.name: g for g in cfg_after_unwrap.games}
            self.assertTrue(by_name["Game Off"].auto_sync_disabled)
            self.assertFalse(by_name["Game On"].auto_sync_disabled)

            with (
                mock.patch.object(sys, "argv", [str(persistent_bin), "--config", str(cfg_path), "--install-wrappers"]),
                mock.patch.object(self.mod, "_is_steam_running", return_value=False),
                mock.patch.object(self.mod, "resolve_persistent_sync_bin", return_value=persistent_bin),
                mock.patch.object(self.mod, "discover_steam_localconfigs", return_value=[lc_path]),
                mock.patch.object(self.mod, "discover_steam_shortcuts_files", return_value=[]),
            ):
                self.assertEqual(self.mod.main(), 0)
            self.assertTrue(self.mod._steam_app_has_memcard_wrapper(lc_path, "111", expected_sync_bin=persistent_bin))
            self.assertFalse(self.mod._steam_app_has_memcard_wrapper(lc_path, "222"))

            with (
                mock.patch.object(sys, "argv", [str(persistent_bin), "--config", str(cfg_path), "--game", "Game Off", "--install-wrappers"]),
                mock.patch.object(self.mod, "_is_steam_running", return_value=False),
                mock.patch.object(self.mod, "resolve_persistent_sync_bin", return_value=persistent_bin),
                mock.patch.object(self.mod, "discover_steam_localconfigs", return_value=[lc_path]),
                mock.patch.object(self.mod, "discover_steam_shortcuts_files", return_value=[]),
            ):
                self.assertEqual(self.mod.main(), 0)
            cfg_after_reenable = self.mod.PcSyncConfig.from_file(cfg_path)
            self.assertFalse({g.name: g for g in cfg_after_reenable.games}["Game Off"].auto_sync_disabled)
            self.assertTrue(self.mod._steam_app_has_memcard_wrapper(lc_path, "222", expected_sync_bin=persistent_bin))

    def test_localconfig_shadow_block_nested_autocloud_and_command_preservation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lc_path = root / "localconfig.vdf"
            lc_path.write_text(
                '"UserLocalConfigStore"\n{\n'
                '\t"AppOverlay"\n\t{\n'
                '\t\t"250760"\n\t\t{\n'
                '\t\t\t"overlay_enabled"\t\t"1"\n'
                '\t\t}\n'
                '\t}\n'
                '\t"Software"\n\t{\n\t\t"Valve"\n\t\t{\n\t\t\t"Steam"\n\t\t\t{\n'
                '\t\t\t\t"apps"\n\t\t\t\t{\n'
                '\t\t\t\t\t"250760"\n\t\t\t\t\t{\n'
                '\t\t\t\t\t\t"autocloud"\n\t\t\t\t\t\t{\n'
                '\t\t\t\t\t\t\t"lastlaunch"\t\t"1700000000"\n'
                '\t\t\t\t\t\t}\n'
                '\t\t\t\t\t\t"LaunchOptions"\t\t"MANGOHUD=1 %command% -novid"\n'
                '\t\t\t\t\t}\n'
                '\t\t\t\t}\n\t\t\t}\n\t\t}\n\t}\n}\n',
                encoding="utf-8",
            )
            persistent_bin = root / "agents" / "memcard-pc-sync"
            persistent_bin.parent.mkdir(parents=True, exist_ok=True)
            persistent_bin.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            persistent_bin.chmod(0o755)

            self.assertTrue(
                self.mod.wrap_steam_launch_options(
                    lc_path,
                    app_id="250760",
                    game_name="Shovel Knight",
                    sync_bin=persistent_bin,
                )
            )
            self.assertTrue(
                self.mod._steam_app_has_memcard_wrapper(
                    lc_path, "250760", expected_sync_bin=persistent_bin
                )
            )
            text = lc_path.read_text(encoding="utf-8")
            self.assertIn("MANGOHUD=1", text)
            self.assertIn("-novid", text)
            self.assertIn(str(persistent_bin), text)
            # Shadow AppOverlay block must remain untouched
            self.assertNotIn("memcard-pc-sync", text.split('"Software"')[0])
            # Unwrap must preserve user args
            self.assertTrue(self.mod.unwrap_steam_launch_options(lc_path, app_id="250760"))
            after_unwrap = lc_path.read_text(encoding="utf-8")
            self.assertNotIn("memcard-pc-sync", after_unwrap)
            self.assertIn('"LaunchOptions"\t\t"MANGOHUD=1 %command% -novid"', after_unwrap)

    def test_webdav_400_on_legacy_colon_alias_is_ignored_but_safe_folder_raises(self):
        import shutil
        import subprocess

        game_name = "Lego Batman: Legacy of the Dark Knight"
        safe_name = "Lego Batman_ Legacy of the Dark Knight"

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            remote_root = root / "remote"
            (remote_root / safe_name).mkdir(parents=True)
            state_dir = root / "state"
            state_dir.mkdir(parents=True)
            cfg = self.mod.PcSyncConfig(state_dir=state_dir)
            game = self.mod.PcGameEntry(name=game_name, launcher="steam", app_id="3631224242")

            class FakeLudusavi:
                def backup(self, _name: str, dest_root: Path) -> None:
                    d = dest_root / safe_name / "drive-0" / "saves"
                    d.mkdir(parents=True, exist_ok=True)
                    (dest_root / safe_name / "mapping.yaml").write_text(
                        f"name: {game_name}\n", encoding="utf-8"
                    )
                    (d / "slot1.sav").write_bytes(b"BATMAN-SAVE-DATA-123456")

            def fake_rclone(args, **_kwargs):
                op = args[1]
                if op == "lsf":
                    target = args[-1].removeprefix("memcard-pc:")
                    if ":" in target:
                        return subprocess.CompletedProcess(
                            args,
                            1,
                            stdout="",
                            stderr="ERROR : error listing: couldn't list files: Bad Request: 400 Bad Request",
                        )
                    directory = remote_root / target.strip("/")
                    if not directory.is_dir():
                        return subprocess.CompletedProcess(args, 1, stdout="", stderr="directory not found")
                    files = sorted(
                        p.relative_to(directory).as_posix()
                        for p in directory.iterdir()
                        if p.is_file()
                    )
                    return subprocess.CompletedProcess(args, 0, stdout="\n".join(files), stderr="")
                if op == "copyto":
                    src, dst = args[-2:]
                    if src.startswith("memcard-pc:"):
                        src_p = remote_root / src.removeprefix("memcard-pc:").lstrip("/")
                        if not src_p.is_file():
                            return subprocess.CompletedProcess(args, 1, stdout="", stderr="404 not found")
                        Path(dst).parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(src_p, dst)
                    else:
                        dst_p = remote_root / dst.removeprefix("memcard-pc:").lstrip("/")
                        dst_p.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(src, dst_p)
                    return subprocess.CompletedProcess(args, 0, stdout="", stderr="")
                if op == "sync":
                    return subprocess.CompletedProcess(args, 1, stdout="", stderr="directory not found")
                return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

            backend = self.mod.RclonePcBackend("memcard-pc:")
            with mock.patch.object(self.mod.subprocess, "run", side_effect=fake_rclone):
                # Must ignore 400 Bad Request on legacy alias containing ':'
                self.assertEqual(backend._list_game_archives(game_name), [])

                # Full sync_pc_game must succeed using canonical safe folder
                res = self.mod.sync_pc_game(
                    game,
                    config=cfg,
                    backend=backend,
                    ludusavi=FakeLudusavi(),
                    state={},
                    mode="sync",
                )
                self.assertEqual(res.action, "pushed", res.detail)
                self.assertEqual(len(list((remote_root / safe_name).glob("*.zip"))), 1)

            # 400 Bad Request on a safe/canonical folder (without ':') must still raise
            def always_400(args, **_kwargs):
                return subprocess.CompletedProcess(
                    args, 1, stdout="", stderr="Bad Request: 400 Bad Request"
                )

            with mock.patch.object(self.mod.subprocess, "run", side_effect=always_400):
                with self.assertRaises(ConnectionError):
                    backend._list_game_archives(safe_name)

    def test_find_config_game_normalizes_colon_and_underscore_and_force_pull_exits_1(self):
        entry = self.mod.PcGameEntry(
            name="Hollow Knight: Silksong",
            launcher="steam",
            app_id="2208483220",
        )
        self.assertIs(
            self.mod._find_config_game([entry], "Hollow Knight Silksong"),
            entry,
        )
        self.assertIs(
            self.mod._find_config_game([entry], "Hollow Knight_ Silksong"),
            entry,
        )
        self.assertIs(
            self.mod._find_config_game([entry], "hollow knight: silksong"),
            entry,
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_path = root / "config.json"
            state_dir = root / "state"
            state_dir.mkdir(parents=True)
            cfg = self.mod.PcSyncConfig(state_dir=state_dir, games=[entry])
            cfg.save(cfg_path)

            fake_res = self.mod.PcSyncResult(
                game="Hollow Knight: Silksong",
                action="offline_local",
                detail="Servidor indisponível (directory not found)",
            )
            fake_argv = [
                "memcard-pc-sync",
                "--config",
                str(cfg_path),
                "--game",
                "Hollow Knight Silksong",
                "--force-pull",
                "--archive",
                "Hollow Knight_ Silksong_26-12-2026_01-04-02.zip",
            ]
            with (
                mock.patch.object(sys, "argv", fake_argv),
                mock.patch.object(self.mod, "sync_pc_game", return_value=fake_res) as mock_sync,
                mock.patch.object(self.mod, "publish_pc_client_status"),
            ):
                rc = self.mod.main()
            self.assertEqual(rc, 1)
            self.assertEqual(mock_sync.call_args.args[0].name, "Hollow Knight: Silksong")

    def test_ignores_wine_registry_files_and_prunes_from_old_restore_stage(self):
        import zipfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stage = root / "stage"
            pfx_root = stage / "drive-0" / "home" / "u" / "compatdata" / "2208483220" / "pfx"
            save_dir = pfx_root / "drive_c" / "users" / "steamuser" / "AppData" / "LocalLow" / "Team Cherry" / "Silksong"
            save_dir.mkdir(parents=True)
            (pfx_root / "system.reg").write_text("REG-SYS-1", encoding="utf-8")
            (pfx_root / "user.reg").write_text("REG-USER-1", encoding="utf-8")
            (pfx_root / "userdef.reg").write_text("REG-DEF-1", encoding="utf-8")
            (save_dir / "Player.log").write_text("unity log", encoding="utf-8")
            (save_dir / "AppConfig.ini").write_text("lang=pt\n", encoding="utf-8")
            (save_dir / "user1.dat").write_bytes(b"SILKSONG-SAVE-V1")
            (stage / "mapping.yaml").write_text(
                "---\n"
                'name: "Hollow Knight: Silksong"\n'
                "drives:\n"
                '  drive-0: ""\n'
                "backups:\n"
                '  - name: "."\n'
                "    files:\n"
                f"      {pfx_root}/system.reg:\n"
                "        hash: aaa\n"
                "        size: 9\n"
                f"      {save_dir}/AppConfig.ini:\n"
                "        hash: bbb\n"
                "        size: 8\n"
                f"      {save_dir}/user1.dat:\n"
                "        hash: ccc\n"
                "        size: 16\n"
                "    registry:\n"
                "      hash: ~\n",
                encoding="utf-8",
            )

            h1 = self.mod.hash_ludusavi_game_dir(stage)
            (pfx_root / "system.reg").write_text("REG-SYS-CHANGED-BY-PROTON", encoding="utf-8")
            (pfx_root / "user.reg").write_text("REG-USER-CHANGED-BY-PROTON", encoding="utf-8")
            (save_dir / "Player.log").write_text("different log", encoding="utf-8")
            h2 = self.mod.hash_ludusavi_game_dir(stage)
            self.assertEqual(h1, h2)

            zp = root / "out.zip"
            self.mod.pack_dir_to_zip(stage, zp)
            with zipfile.ZipFile(zp) as zf:
                names = zf.namelist()
            self.assertFalse(any(n.endswith((".reg", ".log")) for n in names))
            self.assertTrue(any(n.endswith("user1.dat") for n in names))

            removed = self.mod._prune_ignored_from_ludusavi_stage(stage)
            self.assertEqual(removed, 4)
            self.assertFalse((pfx_root / "system.reg").exists())
            self.assertTrue((save_dir / "user1.dat").exists())
            mapping = (stage / "mapping.yaml").read_text(encoding="utf-8")
            self.assertNotIn("system.reg", mapping)
            self.assertIn("user1.dat", mapping)

    def test_restore_remote_game_dir_mirrors_and_prunes_extra_local_saves(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            live_dir = root / "saves"
            live_dir.mkdir(parents=True)
            slot1 = live_dir / "user1.dat"
            slot2 = live_dir / "user2.dat"
            slot1.write_bytes(b"V2-SLOT1")
            slot2.write_bytes(b"V2-EXTRA-SLOT2")

            local_stage = root / "local_stage" / "My Game"
            ls_dir = local_stage / "drive-0" / str(live_dir).lstrip("/")
            ls_dir.mkdir(parents=True)
            (ls_dir / "user1.dat").write_bytes(b"V2-SLOT1")
            (ls_dir / "user2.dat").write_bytes(b"V2-EXTRA-SLOT2")

            remote_root = root / "remote_stage"
            remote_stage = remote_root / "My Game"
            rs_dir = remote_stage / "drive-0" / str(live_dir).lstrip("/")
            rs_dir.mkdir(parents=True)
            (rs_dir / "user1.dat").write_bytes(b"V1-SLOT1")

            class FakeLudusaviRestore:
                def restore(self, _name: str, _src: Path) -> None:
                    slot1.write_bytes(b"V1-SLOT1")

            game = self.mod.PcGameEntry(name="My Game", save_dirs=[str(live_dir)])
            with mock.patch.object(Path, "home", return_value=root):
                self.mod.restore_remote_game_dir(
                    FakeLudusaviRestore(),
                    game,
                    remote_root,
                    remote_stage,
                    local_stage,
                )

            self.assertEqual(slot1.read_bytes(), b"V1-SLOT1")
            self.assertFalse(slot2.exists())
