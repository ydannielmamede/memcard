import json
import os
import shlex
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from django.test import SimpleTestCase

from .client_scripts import pc_save_sync as pc
from .tests_pc_sync_restore import _FakeBackend, _FakeLudusavi


class HeroicTests(SimpleTestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.base = self.home / ".config/heroic"
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "HOME": str(self.home),
                    "XDG_CONFIG_HOME": str(self.home / ".config"),
                    "XDG_DATA_HOME": str(self.home / ".local/share"),
                    "STEAM_COMPAT_DATA_PATH": str(self.home / "unrelated"),
                },
            )
        )
        self.exe = self.home / "Games/Star Wars/game.exe"
        self.exe.parent.mkdir(parents=True)
        self.exe.touch()
        self.prefix = self.home / "Heroic/Prefix"
        self.cfg = self.base / "GamesConfig/epic-id.json"
        self.save_json(
            self.cfg,
            {
                "version": "v0",
                "explicit": True,
                "epic-id": {
                    "winePrefix": str(self.prefix),
                    "wrapperOptions": [{"exe": "mangohud"}],
                },
            },
        )
        self.epic_path = self.base / "legendaryConfig/legendary/installed.json"
        self.item = {
            "title": "LEGO® Star Wars™: The Skywalker Saga",
            "install_path": str(self.exe.parent),
            "executable": self.exe.name,
        }
        self.save_json(
            self.epic_path, {"obiwan": dict(self.item, is_dlc=True), "epic-id": self.item}
        )
        self.game = pc.PcGameEntry(
            "Lego Star Wars: The Skywalker Saga",
            launcher="steam",
            app_id="123",
            is_non_steam=True,
            exe_path=str(self.exe),
        )
        self.config = pc.PcSyncConfig(state_dir=self.home / "state", games=[self.game])
        self.bin = self.home / "bin/memcard-pc-sync"

    def save_json(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data))

    def test_installed_only_gog_nile_legendary_and_flatpak(self):
        self.save_json(self.base / "gog_store/installed.json", {"installed": [{"appName": "123"}]})
        self.save_json(
            self.base / "store_cache/gog_library.json",
            {
                "library": [
                    {"app_name": "123", "title": "GOG Game"},
                    {"app_name": "no", "title": "Other"},
                ],
            },
        )
        flat = self.home / ".var/app/com.heroicgameslauncher.hgl/config/heroic"
        self.save_json(
            flat / "nile_config/nile/installed.json",
            [{"id": "amzn1.game.1", "path": str(self.exe.parent)}],
        )
        self.save_json(
            flat / "store_cache/nile_library.json",
            {
                "library": [{"app_name": "amzn1.game.1", "title": "Amazon Game"}],
            },
        )
        entries = {o["runner"]: o for o in pc.discover_heroic_installed()}
        self.assertEqual(len(pc.discover_heroic_installed()), 3)
        self.assertEqual(entries["gog"]["name"], "GOG Game")
        self.assertEqual(entries["nile"]["name"], "Amazon Game")
        self.assertEqual(entries["legendary"]["app_id"], "epic-id")
        for runner, entry in entries.items():
            launch = pc._heroic_launch_command(entry)
            self.assertIn(f"appName={entry['app_id']}&runner={runner}", launch[-1])
        self.assertEqual(pc._heroic_launch_command(entries["nile"])[0], "flatpak")
        gog = pc.PcGameEntry("GOG Game", launcher="heroic", app_id="123")
        self.assertEqual(len(pc.deduplicate_pc_game_entries([self.game, gog])[0]), 2)

    def test_steam_forward_drops_proton_and_game_arguments(self):
        runner = Mock(return_value=Mock(returncode=0))
        cmd = ["proton", "waitforexitandrun", str(self.exe), "--private-argument"]
        with patch.dict(os.environ, {"WINEPREFIX": "bad", "LD_PRELOAD": "bad"}):
            result = pc._forward_steam_to_heroic(self.game, cmd, self.config, runner=runner)
        self.assertEqual(result, 0)
        self.assertEqual(
            runner.call_args.args[0][-1], "heroic://launch?appName=epic-id&runner=legendary"
        )
        self.assertNotIn("--private-argument", runner.call_args.args[0])
        for key in ("WINEPREFIX", "STEAM_COMPAT_DATA_PATH", "LD_PRELOAD"):
            self.assertNotIn(key, runner.call_args.kwargs["env"])
        self.assertFalse((self.config.state_dir / "state.json").exists())

    def test_never_redirects_native_steam_wrong_exe_or_ambiguous_install(self):
        runner = Mock()
        cmd = [str(self.exe)]
        self.game.is_non_steam = False
        self.assertIsNone(pc._forward_steam_to_heroic(self.game, cmd, self.config, runner=runner))
        self.game.is_non_steam = True
        self.assertIsNone(
            pc._forward_steam_to_heroic(self.game, ["other.exe"], self.config, runner=runner)
        )
        self.save_json(self.epic_path, {"a": self.item, "b": self.item})
        self.assertIsNone(pc._forward_steam_to_heroic(self.game, cmd, self.config, runner=runner))
        runner.assert_not_called()

    def test_game_config_key_order_and_existing_wrappers(self):
        original = self.cfg.read_bytes()
        kwargs = dict(game_name=self.game.name, sync_bin=self.bin, app_id="epic-id")
        self.assertTrue(pc.wrap_heroic_game_config(self.cfg, **kwargs))
        self.assertFalse(pc.wrap_heroic_game_config(self.cfg, **kwargs))
        settings = json.loads(self.cfg.read_text())["epic-id"]
        self.assertEqual(settings["wrapperOptions"][1], {"exe": "mangohud"})
        args = shlex.split(settings["wrapperOptions"][0]["args"]) + ["umu-run", str(self.exe)]
        parsed = pc.build_arg_parser().parse_args(args)
        self.assertTrue(parsed.wrap)
        self.assertEqual(parsed.heroic_session, "epic-id")
        self.assertIs(pc._find_config_game([self.game], parsed.game), self.game)
        self.assertTrue(pc.unwrap_heroic_game_config(self.cfg))
        self.assertEqual(json.loads(self.cfg.read_text()), json.loads(original))

    def test_real_progress_beats_shortcut_configuration(self):
        relative = "drive_c/users/steamuser/AppData/Roaming/Example"
        slot = self.prefix / relative / "SAVEDGAMES/SLOT1/GAMEPROGRESS.BLOB"
        config_only = self.home / "unrelated/pfx" / relative / "PCCONFIG.TXT"
        for path in (slot, config_only):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"progress")
        self.assertIsNone(pc._resolve_compat_dir_for_wrap(self.game))
        self.assertEqual(pc._resolve_active_prefix_for_game(self.game), self.prefix)
        backend = _FakeBackend()
        result = pc.sync_pc_game(
            self.game,
            config=self.config,
            backend=backend,
            ludusavi=_FakeLudusavi([config_only, slot]),
            state={},
        )
        self.assertEqual(result.action, "pushed")
        self.assertTrue(any("GAMEPROGRESS.BLOB" in p for p in backend.pushed_dirs[0]))
        self.assertFalse(any("PCCONFIG.TXT" in p for p in backend.pushed_dirs[0]))

    def test_nested_heroic_launch_uses_original_command_exactly_once(self):
        self.prefix.mkdir(parents=True)
        self.config.save(pc.default_config_path())
        pc.wrap_heroic_game_config(self.cfg, game_name=self.game.name, sync_bin=self.bin)
        args = shlex.split(json.loads(self.cfg.read_text())["epic-id"]["wrapperOptions"][0]["args"])
        original = ["umu-run", str(self.exe), "argument with spaces"]
        with (
            patch.object(pc, "run_wrapped_game", return_value=0) as inner,
            patch.object(pc, "_forward_steam_to_heroic") as forward,
            patch.dict(
                os.environ, {"HEROIC_APP_NAME": "epic-id", "HEROIC_APP_RUNNER": "legendary"}
            ),
        ):
            self.assertEqual(pc.main(args + original), 0)
            self.assertEqual(inner.call_args.args[1], original)
            os.environ["HEROIC_APP_NAME"] = "different"
            self.assertEqual(pc.main(args + original), 1)
            inner.assert_called_once()
            forward.assert_not_called()
        self.assertIn(str(self.base), pc.default_ludusavi_config_path().read_text())

    def test_unavailable_prefix_does_not_replace_or_publish_files(self):
        backend = _FakeBackend()
        result = pc.sync_pc_game(
            self.game, config=self.config, backend=backend, ludusavi=_FakeLudusavi(), state={}
        )
        self.assertEqual(result.action, "error")
        self.assertFalse(backend.pushed_dirs)

    def test_changed_heroic_prefix_invalidates_pending_work(self):
        self.config.save(pc.default_config_path())
        pending = pc._pc_pending_key(self.config, self.game)
        self.save_json(self.cfg, {"epic-id": {"winePrefix": str(self.home / "different")}})
        self.assertIsNone(pc._pc_pending_game(pending, self.config, pc.default_config_path()))

    def test_same_title_alias_gets_both_wrappers_but_not_in_manual_mode(self):
        self.bin.parent.mkdir()
        self.bin.touch(mode=0o755)
        self.game.auto_sync_disabled = True
        with patch.object(pc, "resolve_persistent_sync_bin", return_value=self.bin):
            pc.apply_wrappers_to_games([self.game], sync_bin=self.bin, steam_roots=[])
            self.assertNotIn("memcard-pc-sync", self.cfg.read_text())
            self.game.auto_sync_disabled = False
            pc.apply_wrappers_to_games([self.game], sync_bin=self.bin, steam_roots=[])
            self.assertIn("--heroic-session", self.cfg.read_text())
            pc.remove_wrappers_from_games([self.game], steam_roots=[])
            self.assertNotIn("memcard-pc-sync", self.cfg.read_text())

    def test_older_server_cannot_remove_heroic_support(self):
        self.bin.parent.mkdir()
        self.bin.write_bytes(b"current")
        for version in ("1.3.9", "1.3.27", "1.3.28", pc.AGENT_VERSION, "invalid", None):

            def old_manifest(rel, dest):
                self.assertTrue(rel.endswith("version.json"))
                dest.write_text(json.dumps({"version": version}))
                return True

            backend = Mock()
            backend.download_root_file.side_effect = old_manifest
            updated, _ = pc.check_and_apply_self_update(backend=backend, target_path=self.bin)
            self.assertFalse(updated)
            self.assertEqual(self.bin.read_bytes(), b"current")
        self.assertTrue(pc._newer_agent_release({"version": "1.10.0"}))

    def test_new_manifest_cannot_install_a_stale_agent_script(self):
        import hashlib

        script = b'AGENT_VERSION = "1.3.27"\n'
        self.bin.parent.mkdir()
        self.bin.write_bytes(b"current")

        def download(rel, dest):
            if rel.endswith("version.json"):
                dest.write_text(
                    json.dumps({"version": "9.9.9", "sha256": hashlib.sha256(script).hexdigest()})
                )
            else:
                dest.write_bytes(script)
            return True

        backend = Mock()
        backend.download_root_file.side_effect = download
        updated, _ = pc.check_and_apply_self_update(backend=backend, target_path=self.bin)
        self.assertFalse(updated)
        self.assertEqual(self.bin.read_bytes(), b"current")

    def refresh(self, **kwargs):
        cfg = pc.default_config_path()
        self.bin.parent.mkdir(exist_ok=True)
        self.bin.touch(mode=0o755)
        return pc.refresh_heroic(cfg, self.bin, **kwargs)

    def registered(self):
        return pc.PcSyncConfig.from_file(pc.default_config_path()).games

    def test_register_before_first_save_without_backup_and_repair_wrapper(self):
        self.save_json(self.base / "gog_store/installed.json", {"installed": [{"appName": "42", "title": "GOG Game"}]})
        self.save_json(self.base / "nile_config/nile/installed.json", [{"id": "amazon.1", "title": "Nile Game"}])
        manifest = self.home / "manifest.yaml"
        manifest.write_text(f'"{self.game.name}":\n  files:\n')
        with patch.object(pc, "default_ludusavi_manifest_path", return_value=manifest):
            self.assertFalse(self.refresh(import_new=False))
            self.assertTrue(self.refresh())
        games = {g.heroic["runner"]: g for g in self.registered()}
        self.assertEqual(set(games), {"legendary", "gog", "nile"})
        self.assertEqual(games["legendary"].name, self.game.name)
        for game in games.values():
            self.assertTrue(game.pre_registered and game.wrapped)
            self.assertIn("--heroic-session=" + game.app_id, Path(game.config_path).read_text())
        with patch.object(pc, "_atomic_write_json") as write:
            self.assertFalse(self.refresh())
            write.assert_not_called()
        self.cfg.unlink()
        self.assertTrue(self.refresh())
        self.assertIn("--heroic-session", self.cfg.read_text())

    def test_cloud_manual_and_steam_alias(self):
        self.config.save(pc.default_config_path())
        self.refresh()
        game, = self.registered()
        self.assertEqual((game.launcher, game.app_id), ("steam", "123"))
        settings = self.base / "config.json"
        self.save_json(settings, {"defaultSettings": {"autoSyncSaves": True}})
        self.refresh()
        game, = self.registered()
        self.assertEqual(game.heroic["status"], "cloud")
        self.assertFalse(game.wrapped)
        self.assertIn("mangohud", self.cfg.read_text())
        self.assertNotIn("--heroic-session", self.cfg.read_text())
        runner = Mock(return_value=Mock(returncode=3))
        with patch.object(pc, "sync_pc_game") as sync:
            rc = pc.run_wrapped_game(game, ["play"], config=self.config, runner=runner,
                                     backend=None, ludusavi=None, state={})
            self.assertEqual(rc, 3)
            sync.assert_not_called()
        data = json.loads(self.cfg.read_text())
        data["epic-id"]["autoSyncSaves"] = False
        self.save_json(self.cfg, data)
        self.refresh()
        self.assertIn("--heroic-session", self.cfg.read_text())
        self.game.auto_sync_disabled = True
        self.config.save(pc.default_config_path())
        self.refresh()
        self.assertNotIn("--heroic-session", self.cfg.read_text())
        self.assertTrue(self.registered()[0].auto_sync_disabled)

    def test_uninstall_reinstall_and_interrupted_heroic_writes(self):
        self.refresh()
        first, = self.registered()
        self.epic_path.write_text("{")
        self.refresh()
        game, = self.registered()
        self.assertEqual(game.heroic["status"], "unavailable")
        self.save_json(self.epic_path, {})
        self.refresh()
        game, = self.registered()
        self.assertEqual(game.heroic["status"], "uninstalled")
        self.assertNotIn("--heroic-session", self.cfg.read_text())
        self.assertTrue(pc._heroic_sync_blocked(game, pc._heroic_install(game)))
        moved = self.home / "Moved"
        self.exe.parent.rename(moved)
        self.save_json(self.epic_path, {"epic-id": dict(self.item, install_path=str(moved))})
        self.cfg.write_text("{")
        self.refresh()
        self.assertEqual(self.cfg.read_text(), "{")
        self.assertEqual(self.registered()[0].heroic["status"], "invalid")
        self.save_json(self.cfg, {"epic-id": {"winePrefix": str(moved)}})
        self.refresh()
        game, = self.registered()
        self.assertEqual(game.slug, first.slug)
        self.assertEqual(game.exe_path, str(moved / self.exe.name))
        self.assertEqual(game.heroic["prefix"], str(moved))
        self.assertTrue(game.wrapped)

    def test_no_import_for_ambiguous_game_or_native_steam(self):
        self.game.is_non_steam = False
        self.config.save(pc.default_config_path())
        self.assertFalse(self.refresh())
        self.save_json(self.epic_path, {"one": self.item, "two": self.item})
        pc.default_config_path().unlink()
        self.assertFalse(self.refresh())

    def test_first_launch_creates_prefix_and_uploads_only_after_exit(self):
        self.config.games = []
        self.config.save(pc.default_config_path())
        self.refresh()
        game, = self.registered()
        backend = _FakeBackend()
        slot = self.prefix / "drive_c/users/steamuser/Documents/Saves/Slot1.sav"

        def play(command, check):
            self.assertFalse(backend.pushed_dirs)
            slot.parent.mkdir(parents=True)
            slot.write_bytes(b"progress")
            return Mock(returncode=0)

        rc = pc.run_wrapped_game(game, ["play"], runner=play, config=self.config,
                                 backend=backend, ludusavi=_FakeLudusavi([slot]), state={})
        self.assertEqual(rc, 0)
        self.assertEqual(len(backend.pushed_dirs), 1)
        self.assertFalse(game.pre_registered)
        self.assertIn(str(slot.parent), pc._load_state(self.config.state_dir)["games"][game.slug]["ludusavi_resolved_dirs"])

    def test_concurrent_heroic_settings_change_wins(self):
        stale = json.loads(self.cfg.read_text())
        self.save_json(self.cfg, {"epic-id": {"autoSyncSaves": True}})
        with self.assertRaises(RuntimeError):
            pc._save_heroic_wrappers(self.cfg, stale, [])
        self.assertTrue(json.loads(self.cfg.read_text())["epic-id"]["autoSyncSaves"])

    def test_prefix_change_retires_only_previous_prefix_and_rearms_first_save(self):
        self.game.save_dirs = [str(self.prefix / "drive_c/users/test/Saves")]
        self.config.save(pc.default_config_path())
        self.refresh()
        self.save_json(self.cfg, {"epic-id": {"winePrefix": str(self.home / "Moved")}})
        self.refresh()
        game, = self.registered()
        self.assertTrue(game.pre_registered)
        self.assertEqual(game.save_dirs, [])
        self.assertEqual(game.app_id, "123")

    def test_session_persists_first_save_without_overwriting_unrelated_settings(self):
        self.config.notify_on_problem = False
        self.config.games = []
        self.config.save(pc.default_config_path())
        self.refresh()
        config = json.loads(pc.default_config_path().read_text())
        config["other"] = 7
        self.save_json(pc.default_config_path(), config)
        slot = self.prefix / "drive_c/users/steamuser/Documents/Game/slot1.sav"
        slot.parent.mkdir(parents=True)
        slot.write_bytes(b"first")
        arguments = json.loads(self.cfg.read_text())["epic-id"]["wrapperOptions"][0]["args"]
        with (
            patch.object(pc, "RclonePcBackend", return_value=_FakeBackend()),
            patch.object(pc, "LudusaviRunner", return_value=_FakeLudusavi([slot])),
        ):
            self.assertEqual(pc.main([*shlex.split(arguments), "/usr/bin/true"]), 0)
        result = json.loads(pc.default_config_path().read_text())
        self.assertEqual(result["other"], 7)
        self.assertFalse(result["games"][0]["pre_registered"])
        self.assertEqual(result["games"][0]["save_dirs"], [str(slot.parent)])

    def test_real_runner_uses_local_catalog_and_proton_prefix(self):
        (self.prefix / "pfx/drive_c").mkdir(parents=True)
        with patch.object(pc, "default_ludusavi_manifest_path", return_value=self.home / "manifest.yaml"), \
             patch.object(pc.subprocess, "run", return_value=Mock(returncode=0)) as run:
            pc.LudusaviRunner().backup(self.game.name, self.home / "stage", heroic=pc._heroic_install(self.game))
        args = run.call_args.args[0]
        self.assertEqual(args[1:3], ["--no-manifest-update", "backup"])
        self.assertEqual(args[args.index("--wine-prefix") + 1], str(self.prefix / "pfx"))
