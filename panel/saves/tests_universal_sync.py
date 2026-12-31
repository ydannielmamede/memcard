from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch
import shutil
import subprocess
import sys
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

    def test_startup_listing_does_not_guess_about_ambiguous_or_failed_listings(self):
        sw = _load_switch_pc_sync()
        backend = sw.RcloneBackend("fake:")
        folders = b'[{"Path":"Game","IsDir":true},{"Path":"Second","IsDir":true}'
        def listing(data, code=0):
            def run(cmd, **kwargs):
                kwargs["stdout"].write(data)
                return SimpleNamespace(returncode=code)
            with patch.object(sw.subprocess, "run", side_effect=run):
                return backend.empty_remote_folders()
        self.assertEqual(listing(folders + b',{"Path":"Second/Slot.zip"}]'), {"Game"})
        self.assertEqual(listing(folders + b',{"Path":"Game/Alice"}]'), {"Second"})
        self.assertFalse(listing(folders + b',{"Path":".memcard-deleted/foo.json"}]'))
        self.assertFalse(listing(folders + b"]", 1))
        self.assertFalse(listing(folders))
        self.assertFalse(listing(folders + b"]" + b" " * (1024 * 1024)))

    def test_empty_startup_shortcut_never_authorizes_a_write_or_bypasses_prior_state(self):
        sw = _load_switch_pc_sync()
        local = self.root / "empty"
        local.mkdir()
        game = sw.GameMapping("Demo", "Demo", local)
        cfg = sw.SyncConfig("fake:", self.root / "state", "PC - ", (game,))
        backend = Mock()
        backend.list_zips.side_effect = ConnectionError("must check")
        def sync(state, **kw):
            return sw.sync_game(game, config=cfg, backend=backend, state=state,
                                ignore_running=True, empty_at_start={"Demo"}, **kw)
        self.assertEqual(sync({}).action, "up_to_date")
        self.assertEqual(backend.mock_calls, [])
        with self.assertRaises(ConnectionError):
            sync({"games": {game.slug: {"last_remote_zip": "slot.zip"}}})
        with self.assertRaises(ConnectionError):
            sync({}, profile_override="Alice")
        (local / "progress.sav").write_bytes(b"local")
        with self.assertRaises(ConnectionError):
            sync({})
        self.assertEqual(backend.list_zips.call_count, 3)

    def test_local_empty_library_does_not_spawn_per_game_processes(self):
        sw = _load_switch_pc_sync()
        backend = sw.RcloneBackend(str(self.root))
        folder = self.root / "Pilot"
        folder.mkdir()
        with patch.object(sw.subprocess, "run", side_effect=AssertionError("rclone")):
            self.assertEqual(backend.list_zips("Pilot"), [])
            self.assertFalse(backend.download_root_file(".markers/absent", self.root / "test"))
        (folder / "slot.ZIP").write_bytes(b"example")
        with patch.object(sw.subprocess, "run", return_value=SimpleNamespace(
            returncode=0, stdout='[{"Name":"slot.ZIP","Size":7,"ModTime":"test"}]'
        )) as run:
            self.assertEqual(backend.list_zips("Pilot")[0].mod_time, "test")
            run.assert_called_once()
        with self.assertRaises(FileNotFoundError):
            sw.RcloneBackend(str(self.root / "missing")).list_zips("Pilot")

    def test_stale_process_reads_latest_base_and_preserves_other_games(self):
        backend = _FakeBackend({self.rel: self.slot.read_bytes()})
        stale = self.pc._load_state(self.cfg.state_dir)
        def sync(game, state, dry=False):
            return self.pc.sync_pc_game(game, config=self.cfg, state=state, backend=backend,
                                        ludusavi=self.ludu, dry_run=dry)
        sync(self.game, {}, dry=True)
        path = self.cfg.state_dir / "state.json"
        self.assertFalse(path.exists())
        self.assertEqual(sync(self.game, {}).action, "up_to_date")
        other = self.pc.PcGameEntry("Other")
        self.assertEqual(sync(other, stale).action, "up_to_date")
        self.slot.write_bytes(b"NEW" * 512)
        self.assertEqual(sync(self.game, stale).action, "pushed")
        games = self.pc._load_state(self.cfg.state_dir)["games"]
        self.assertEqual(set(games), {other.slug, self.game.slug})
        self.assertNotEqual(games[other.slug]["last_synced_hash"], games[self.game.slug]["last_synced_hash"])

    def test_unreadable_state_does_not_turn_into_a_first_sync(self):
        path = self.cfg.state_dir / "state.json"
        path.parent.mkdir()
        path.write_text('{"games":')
        backend = _FakeBackend({})
        with self.assertRaises(ValueError):
            self.pc.sync_pc_game(self.game, config=self.cfg, state={}, backend=backend, ludusavi=self.ludu)
        self.assertEqual(path.read_text(), '{"games":')
        self.assertFalse(backend.pushed_dirs)

    def test_release_check_rejects_two_identically_stale_manifests(self):
        repo = Path(__file__).resolve().parents[2]
        tool = self.root / "scripts/agents-release.py"
        tool.parent.mkdir()
        shutil.copy2(repo / "scripts/agents-release.py", tool)
        source = self.root / "panel/saves/client_scripts"
        source.mkdir(parents=True)
        for name in ("pc_save_sync", "switch_pc_sync"):
            agent = source / f"{name}.py"
            agent.write_text('AGENT_VERSION = "1.0"\n')
            (tool.parent / agent.name.replace("_", "-")).symlink_to(agent)
        cmd = [sys.executable, str(tool)]
        subprocess.run(cmd, check=True, capture_output=True)
        subprocess.run([*cmd, "--check"], check=True, capture_output=True)
        agent.write_text('AGENT_VERSION = "1.1"\n')
        shutil.copy2(agent, self.root / "desktop/src-tauri/resources/switch-pc-sync.py")
        check = subprocess.run([*cmd, "--check"], capture_output=True, text=True)
        self.assertEqual(check.returncode, 1)
        self.assertIn("manifesto não corresponde", check.stderr)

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

    def test_real_rclone_round_trip_reconciles_lost_pc_receipt_without_duplicate(self):
        if not shutil.which("rclone"):
            self.skipTest("rclone não instalado")
        remote = self.root / "remote" / "Demo"
        remote.mkdir(parents=True)
        backend = self.pc.RclonePcBackend(str(remote.parent))
        other = self.pc.PcSyncConfig(state_dir=self.root / "state-B", notify_on_problem=False)
        original = self.slot.read_bytes()
        progress = b"NEXT-LEVEL" * 256

        def sync(cfg):
            return self.pc.sync_pc_game(self.game, config=cfg, backend=backend,
                                        ludusavi=self.ludu, state={})

        def play(*a, **kw):
            self.slot.write_bytes(progress)
            return SimpleNamespace(returncode=0)

        download = backend._download_game_archive

        def interrupt_receipt(folder, name, dest):
            if dest.name.startswith("verify-"):
                raise ConnectionError("lost receipt")
            return download(folder, name, dest)

        with patch.object(backend, "download_root_file", return_value=False):
            self.assertEqual(sync(self.cfg).action, "pushed")
            # Alternate two independent device states at the same literal Ludusavi path.
            self.slot.unlink()
            self.assertEqual(sync(other).action, "pulled")
            self.assertEqual(self.slot.read_bytes(), original)
            with patch.object(backend, "_download_game_archive", side_effect=interrupt_receipt), \
                 patch.object(self.pc, "publish_pc_client_status"):
                self.pc.run_wrapped_game(self.game, ["demo"], config=other, backend=backend,
                                         ludusavi=self.ludu, state={}, runner=play)
            self.assertEqual(len(list(remote.glob("*.zip"))), 2)
            self.assertEqual(sync(other).action, "up_to_date")
            self.assertEqual(len(list(remote.glob("*.zip"))), 2)
            self.slot.write_bytes(original)
            self.assertEqual(sync(self.cfg).action, "pulled")
            self.assertEqual(self.slot.read_bytes(), progress)

    def test_real_rclone_recomp_rejects_bad_receipt_and_reuses_delivered_zip(self):
        if not shutil.which("rclone"):
            self.skipTest("rclone não instalado")
        sw = _load_switch_pc_sync()
        local = self.root / "recomp"
        local.mkdir()
        (local / "slot.sav").write_bytes(b"RECOMP" * 256)
        remote = self.root / "remote" / "Demo"
        remote.mkdir(parents=True)
        game = sw.GameMapping("Demo", "Demo", local)
        cfg = sw.SyncConfig(str(remote.parent), self.root / "state", "PC - ", (game,))
        backend = sw.RcloneBackend(cfg.remote)
        state = {}

        def sync():
            return sw.sync_game(game, config=cfg, backend=backend, state=state, ignore_running=True)

        def corrupt(folder, name, dest):
            data = (remote / name).read_bytes()
            dest.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))

        with patch.object(backend, "download_root_file", return_value=False):
            with patch.object(backend, "download_file", side_effect=corrupt):
                with self.assertRaisesRegex(OSError, "confirmação"):
                    sync()
            self.assertNotIn(game.slug, state["games"])
            self.assertEqual(sync().action, "up_to_date")
            self.assertEqual(len(list(remote.glob("*.zip"))), 1)

    def test_pc_offline_wrapper_resumes_only_with_matching_enabled_game(self):
        self.game.wrapped = True
        self.cfg.games = [self.game]
        path = self.root / "pc.json"
        self.cfg.save(path)
        backend = _FakeBackend({self.rel: self.slot.read_bytes()})
        journal = self.cfg.state_dir / "pc-pending.sqlite3"
        queue = self.pc.BoundedWatcherQueue(journal=journal)

        def play(*args, **kwargs):
            with self.assertRaises(TimeoutError):
                with self.pc.acquire_game_lock(self.cfg.state_dir, ".session-" + self.game.slug, timeout_s=0):
                    self.fail("session lock missing")
            self.slot.write_bytes(b"PROGRESS" * 256)
            return SimpleNamespace(returncode=7)

        with patch.object(backend, "push_game_dir", side_effect=ConnectionError("offline")), \
             patch.object(self.pc, "send_desktop_notification"):
            rc = self.pc.run_wrapped_game(self.game, ["demo"], config=self.cfg, backend=backend,
                                          state={}, ludusavi=self.ludu, runner=play)
        self.assertEqual(rc, 7)
        key, = queue.pop_ready(0)
        queue.close()  # Restart the monitor while this event is in flight.
        self.game.auto_sync_disabled = True
        self.cfg.save(path)
        self.assertIsNone(self.pc._pc_pending_game(key, self.cfg, path))
        self.game.auto_sync_disabled = False
        self.game.save_dirs = ["/different"]
        self.cfg.save(path)
        self.assertIsNone(self.pc._pc_pending_game(key, self.cfg, path))
        self.game.save_dirs = []
        self.cfg.save(path)
        target = self.pc._pc_pending_game(key, self.cfg, path)
        self.assertTrue(target.wrapped)
        stop = Mock()
        stop.is_set.side_effect = [False, False, True]
        watcher = Mock(using_inotify=True)
        watcher.wait_dirty_slugs.side_effect = KeyboardInterrupt

        def synchronous_thread(*, target, **kwargs):
            return SimpleNamespace(start=target, join=lambda timeout: None)

        class BackendFactory:
            def __new__(cls, *args, **kwargs):
                return backend

        with (
            patch.object(self.pc, "LocalDirWatcher", return_value=watcher),
            patch.object(self.pc, "LudusaviRunner", return_value=self.ludu),
            patch.object(self.pc, "RclonePcBackend", BackendFactory),
            patch.object(self.pc, "_is_steam_running", return_value=False),
            patch.object(self.pc, "is_pc_game_running", return_value="stopped"),
            patch.object(self.pc, "wait_for_stable_save_dir", return_value=(1, 10, 100)),
            patch.object(self.pc, "threading", SimpleNamespace(
                Event=lambda: stop, Lock=self.pc.threading.Lock, Thread=synchronous_thread)),
        ):
            self.assertEqual(self.pc.main(["--config", str(path), "--watch"]), 0)
        self.assertEqual(backend.remote_files[self.rel], self.slot.read_bytes())
        queue = self.pc.BoundedWatcherQueue(journal=journal)
        self.addCleanup(queue.close)
        self.assertEqual(queue.snapshot_len(), 0)

    def test_wrapper_keeps_unresolved_conflict_on_exit(self):
        backend = _FakeBackend({self.rel: b"CLOUD" * 256})
        with patch.object(self.pc, "send_desktop_notification"):
            rc = self.pc.run_wrapped_game(
                self.game, ["demo"], config=self.cfg, backend=backend, ludusavi=self.ludu,
                state={}, runner=lambda *a, **kw: SimpleNamespace(returncode=0),
            )
        self.assertEqual(rc, 0)
        self.assertFalse(backend.pushed_dirs)
        self.assertEqual(self.ludu.restore_calls, 0)
        self.assertIn('"status": "conflict"', (self.cfg.state_dir / "status.json").read_text())

    def test_concurrent_play_is_not_overwritten_by_wrapper(self):
        backend = _FakeBackend({self.rel: self.slot.read_bytes()})

        def run_game(*args, **kwargs):
            self.slot.write_bytes(b"LOCAL-NEW" * 256)
            backend.remote_files[self.rel] = b"REMOTE-NEW" * 256
            return SimpleNamespace(returncode=0)

        self.pc.run_wrapped_game(
            self.game, ["demo"], config=self.cfg, backend=backend, ludusavi=self.ludu,
            state={}, runner=run_game,
        )
        self.assertFalse(backend.pushed_dirs)
        self.assertEqual(self.slot.read_bytes(), b"LOCAL-NEW" * 256)
        self.assertEqual(backend.remote_files[self.rel], b"REMOTE-NEW" * 256)

    def test_recomp_wrapper_offline_retry_is_bound_to_profile_and_session(self):
        sw = _load_switch_pc_sync()
        local = self.root / "recomp"
        local.mkdir()
        game = sw.GameMapping("Demo", "Demo", local)
        cfg = sw.SyncConfig("fake:", self.root / "state", "PC - ", (game,),
                            jksv_profile="Alice", auto_update=False)
        args = SimpleNamespace(profile=None, no_notify=True, force_push=False, force_pull=False,
                               dry_run=False, ignore_running=True)
        backend = Mock()
        backend.list_zips.side_effect = ConnectionError("offline")
        backend.stat_root_file.side_effect = ConnectionError("no remote config")
        path = cfg.state_dir / "state.json"
        slot = local / "slot.sav"

        def play(*a, **kw):
            slot.write_bytes(b"NEW-PROGRESS" * 256)
            with patch.object(sw, "collect_local_payload", side_effect=AssertionError("active game")):
                result = sw.sync_game(game, config=cfg, backend=backend, state={}, ignore_running=True)
            self.assertEqual(result.action, "skipped_running")
            return SimpleNamespace(returncode=0)

        with patch.object(sw.subprocess, "run", side_effect=play), patch.object(sw, "notify_desktop"):
            self.assertEqual(sw._run_wrap_mode(target_games=[game], wrap_cmd=["demo"], config=cfg,
                             backend=backend, state_file=path, args=args, label="Demo"), 0)
        journal = cfg.state_dir / "switch-pending.sqlite3"
        queue = sw.BoundedSwitchQueue(journal=journal)
        key, = queue.pop_ready(0)
        queue.close()
        other = sw.SyncConfig("fake:", cfg.state_dir, "PC - ", (game,), jksv_profile="Bob")
        self.assertIsNone(sw._switch_pending_game(key, other, [game]))
        with (
            patch.object(sw.SyncConfig, "from_file", return_value=other),
            patch.object(sw, "RcloneBackend", return_value=backend),
            patch.object(sw, "sync_game") as attempted,
            patch.object(sw, "discover_recomp_games", return_value=[]),
            patch.object(sw, "install_desktop_wrappers"),
            patch.object(sw, "publish_pc_sync_status"),
            patch.object(backend, "stat_root_file", return_value="changed"),
        ):
            sw.run_watch_loop(self.root / "config", max_iterations=1, enable_inotify=False, no_remote_config=True)
            attempted.assert_not_called()
        queue = sw.BoundedSwitchQueue(journal=journal)
        self.assertTrue(queue.has_session(game.slug))
        self.assertEqual(queue.backoff_games(), [key])
        with queue._db as db:
            db.execute("UPDATE pending SET retry_at=0")
        queue.close()
        self.assertEqual(sw._switch_pending_game(key, cfg, [game]), game)
        backend.list_zips.side_effect = None
        backend.list_zips.return_value = []
        backend.list_subfolders.return_value = []
        backend.download_root_file.return_value = False
        with (
            patch.object(sw.SyncConfig, "from_file", return_value=cfg),
            patch.object(sw, "RcloneBackend", return_value=backend),
            patch.object(sw, "publish_pc_sync_status"),
            patch.object(sw, "notify_desktop"),
        ):
            sw.run_watch_loop(self.root / "config", max_iterations=1, enable_inotify=False)
        backend.upload_file.assert_called_once()
        self.assertIn("Alice", backend.upload_file.call_args.args[2])
        queue = sw.BoundedSwitchQueue(journal=journal)
        self.addCleanup(queue.close)
        self.assertEqual(queue.snapshot_len(), 0)
        self.assertEqual(sw._load_state(path)["games"][game.slug]["last_profile"], "Alice")

    def test_recomp_restore_rolls_back_io_failure_and_blocks_partial_restart(self):
        sw = _load_switch_pc_sync()
        local = self.root / "game"
        local.mkdir()
        game = sw.GameMapping("Demo", "Demo", local)
        cfg = sw.SyncConfig("fake:", self.root / "state", "PC - ", (game,))
        backend = Mock()
        backend.list_zips.return_value = [sw.RemoteZipEntry("Demo.zip", "today", 200)]
        backend.download_root_file.return_value = False
        before = {"a": b"first", "b": b"second", "older": b"progress"}
        after = {"a": b"new first", "b": b"new second"}
        for key, data in before.items():
            (local / key).write_bytes(data)
        state = {"games": {game.slug: {"last_synced_hash": sw._hash_payload_map(before)}}}
        backend.download_file.side_effect = lambda folder, name, dest: sw.write_jksv_zip(dest, after, {})

        def sync():
            return sw.sync_game(game, config=cfg, backend=backend, state=state, ignore_running=True)

        replace = sw.os.replace
        for fault in (OSError("disk"), SystemExit("power")):
            with self.subTest(fault=type(fault)):
                def interrupt(src, dest):
                    if dest == local / "b" and Path(src).read_bytes() == after["b"]:
                        raise fault
                    return replace(src, dest)
                with patch.object(sw.os, "replace", side_effect=interrupt):
                    with self.assertRaises(type(fault)):
                        sync()
                self.assertEqual(state["games"][game.slug]["last_synced_hash"], sw._hash_payload_map(before))
                marker = sw._session_dir(cfg, game) / "restore.json"
                if isinstance(fault, OSError):
                    self.assertEqual(sw.collect_local_payload(game), before)
                    self.assertFalse(marker.exists())
                else:
                    self.assertTrue(marker.is_file())
                    self.assertEqual(sync().action, "conflict")
                    backend.upload_file.assert_not_called()
                    backups = list((cfg.state_dir / "backups" / game.slug).iterdir())
                    for backup in backups:
                        self.assertEqual((backup / "a").read_bytes(), before["a"])
                    self.assertTrue(backups)

    def test_recomp_restore_rejects_ambiguous_targets_before_changing_any_file(self):
        sw = _load_switch_pc_sync()
        game = sw.GameMapping("Demo", "Demo", self.root)
        for key in ("Slot", "slot/child", "../other"):
            with self.assertRaises(ValueError):
                sw._apply_payload_to_local(game, {"slot": b"one", key: b"two"})
            self.assertEqual(list(self.root.iterdir()), [self.slot])
        archive = self.root / "invalid.zip"
        with zipfile.ZipFile(archive, "w") as zf:
            zf.writestr("slot", b"one")
            zf.writestr("../other", b"two")
        with self.assertRaises(ValueError):
            sw.read_jksv_zip(archive, (), strict=True)

    def test_profile_switch_cannot_publish_unsynced_progress_to_another_player(self):
        sw = _load_switch_pc_sync()
        game = sw.GameMapping("Demo", "Demo", self.root)
        cfg = sw.SyncConfig("fake:", self.root / "state", "PC - ", (game,), jksv_profile="Bob")
        backend = Mock()
        backend.list_zips.return_value = []
        backend.list_subfolders.return_value = []
        state = {"games": {game.slug: {"last_profile": "Alice", "last_synced_hash": "old"}}}
        for mode in ("pull", "sync", "push"):
            result = sw.sync_game(game, config=cfg, backend=backend, state=state, mode=mode, ignore_running=True)
            self.assertEqual(result.action, "conflict")
        self.assertEqual(state["games"][game.slug]["last_profile"], "Alice")
        backend.upload_file.assert_not_called()

    def test_recomp_direction_cannot_overwrite_only_changed_side(self):
        sw = _load_switch_pc_sync()
        game = sw.GameMapping("Demo", "Demo", self.root)
        cfg = sw.SyncConfig("fake:", self.root / "state", "PC - ", (game,), notify_on_sync=False)
        original = b"ORIGINAL" * 128

        class Backend:
            def list_zips(self, folder):
                return [sw.RemoteZipEntry("Demo.zip", "2026-12-01T00:00:00Z", len(self.data))]

            def download_file(self, folder, name, dest):
                with zipfile.ZipFile(dest, "w") as zf:
                    zf.writestr("slot.sav", self.data)

        backend = Backend()
        for mode, local, cloud, expected in [
            ("pull", b"offline-progress", original, "local_ahead"),
            ("push", original, b"mobile-progress", "server_ahead"),
        ]:
            self.slot.write_bytes(local)
            backend.data = cloud
            state = {"games": {game.slug: {"last_synced_hash": sw._hash_payload_map({"slot.sav": original})}}}
            result = sw.sync_game(game, config=cfg, backend=backend, state=state, mode=mode, process_checker=lambda _: [])
            self.assertEqual(result.action, expected)
            self.assertEqual(self.slot.read_bytes(), local)

    def test_agent_result_requires_confirmed_success(self):
        for action in ["error", "offline_local", "skipped_corrupt", "unknown"]:
            self.assertEqual(self.pc.PcSyncResult("Demo", action).status(), "error")
        for action in ["pulled", "pushed", "up_to_date"]:
            self.assertEqual(self.pc.PcSyncResult("Demo", action).status(), "ok")
        self.assertEqual(self.pc.PcSyncResult("Demo", "conflict").status(), "conflict")
        self.assertEqual(self.pc.PcSyncResult("Demo", "skipped_empty").status(), "empty")

    def queues(self):
        switch = _load_switch_pc_sync()
        return [(self.pc, self.pc.BoundedWatcherQueue), (switch, switch.BoundedSwitchQueue)]

    def test_idle_status_heartbeat_retries_io_errors_and_never_hides_transitions(self):
        for mod, _ in self.queues():
            clock = mod.datetime
            with self.subTest(agent=mod.__name__), patch.object(mod, "datetime") as now, \
                 patch.object(mod, "_atomic_write_json", side_effect=[OSError(), None, None, None]) as write:
                writer = mod.WatcherStatusWriter()
                for second in range(33):
                    now.now.return_value = clock.fromtimestamp(second, mod.timezone.utc)
                    writer.write(self.root, {"state": "running" if second < 32 else "paused"})
                self.assertEqual(write.call_count, 4)
                self.assertEqual([call.args[1]["updated_at"][17:19] for call in write.call_args_list],
                                 ["00", "01", "31", "32"])
                self.assertEqual(write.call_args.args[1]["state"], "paused")

    def test_disabled_remote_checks_still_initialize_local_watcher(self):
        sw = _load_switch_pc_sync()
        cfg = sw.SyncConfig("fake:", self.root / "state", "PC - ", (),
                            auto_update=False, auto_wrap_desktop=False)
        backend = Mock()
        with (
            patch.object(sw.SyncConfig, "from_file", return_value=cfg),
            patch.object(sw, "RcloneBackend", return_value=backend),
            patch.object(sw, "discover_recomp_games", return_value=[]) as discover,
            patch.object(sw, "publish_pc_sync_status"),
        ):
            sw.run_watch_loop(self.root / "config", max_iterations=1, enable_inotify=False, no_remote_config=True)
        discover.assert_called_once()
        backend.stat_root_file.assert_not_called()

    def test_local_recomp_marker_does_not_spawn_rclone(self):
        sw = _load_switch_pc_sync()
        backend = sw.RcloneBackend(str(self.root))
        with patch.object(sw.subprocess, "run", side_effect=AssertionError("rclone")):
            self.assertIsNone(backend.stat_root_file("missing"))
            initial = backend.stat_root_file(self.slot.name)
            self.slot.write_bytes(b"changed")
            self.assertNotEqual(initial, backend.stat_root_file(self.slot.name))

    def test_external_writer_does_not_recover_running_jobs_or_lose_new_events(self):
        for mod, queue_cls in self.queues():
            with self.subTest(queue=queue_cls):
                journal = self.root / queue_cls.__name__
                queue_cls.submit(journal, "first")
                consumer = queue_cls(journal=journal)
                try:
                    self.assertEqual(consumer.pop_ready(0), ["first"])
                    with self.assertRaises(mod.sqlite3.OperationalError):
                        queue_cls(journal=journal)
                    queue_cls.submit(journal, "second")
                    self.assertEqual(consumer.pop_ready(0), ["second"])
                    queue_cls.submit(journal, "first")
                    consumer.complete("first")
                    consumer.complete("second")
                    self.assertEqual(consumer.pop_ready(0), ["first"])
                finally:
                    consumer.close()

    def test_watcher_recovery_overflow_and_edit_during_sync(self):
        for mod, queue_cls in self.queues():
            with self.subTest(queue=queue_cls):
                journal = self.root / queue_cls.__name__
                queue = queue_cls(journal=journal, max_size=64)
                for i in range(65):
                    queue.enqueue(str(i), 100)
                queue.enqueue("0", 101)
                self.assertEqual(queue.snapshot_len(), 65)
                batch = queue.pop_ready(1, 101)
                self.assertEqual(len(batch), 64)
                self.assertIn("64", batch)
                self.assertNotIn("0", batch)
                # A fresh event arriving while the old copy is in flight survives its ack.
                queue.enqueue("1", 102)
                for slug in batch:
                    if slug != "2":
                        queue.complete(slug)
                self.assertEqual(queue.snapshot_len(), 3)
                queue.close()
                # Simulated crash with game 2 in flight.
                queue = queue_cls(journal=journal)
                self.assertEqual(set(queue.pop_ready(3, 104)), {"0", "1", "2"})
                for slug in ("0", "1", "2"):
                    queue.complete(slug)
                queue.close()
                queue = queue_cls(journal=journal)
                self.assertEqual(queue.snapshot_len(), 0)
                queue.close()

    def test_retry_survives_restarts_and_events_without_resetting_delay(self):
        for mod, queue_cls in self.queues():
            with self.subTest(queue=queue_cls), patch.object(mod, "datetime") as clock:
                journal = self.root / queue_cls.__name__
                queue = queue_cls(journal=journal)
                queue.enqueue("demo", 0)
                now = 100
                for delay in (15, 30, 60, 120, 240, 300, 300):
                    clock.now.return_value.timestamp.return_value = now
                    self.assertEqual(queue.pop_ready(0, now), ["demo"])
                    self.assertEqual(queue.retry("demo"), delay)
                    queue.close()
                    queue = queue_cls(journal=journal)
                    queue.enqueue("demo", now)
                    now += delay
                    clock.now.return_value.timestamp.return_value = now - 1
                    self.assertEqual(queue.pop_ready(0, now), [])
                self.assertEqual(queue.backoff_games(), ["demo"])
                queue.close()

    def test_verified_zip_skips_content_only_until_revision_changes(self):
        if not shutil.which("rclone"):
            self.skipTest("rclone não instalado")
        folder = self.root / "remote" / "Demo"
        folder.mkdir(parents=True)
        archive = folder / "Demo_01-01-2026_01-01-01.zip"
        def write_zip(data):
            with zipfile.ZipFile(archive, "w") as zf:
                zf.writestr(self.rel, data)
        write_zip(self.slot.read_bytes())
        backend = self.pc.RclonePcBackend(str(folder.parent))
        state = {}
        def compare():
            return self.pc.sync_pc_game(self.game, config=self.cfg, backend=backend,
                                        ludusavi=self.ludu, state=state)
        with patch.object(backend, "download_root_file", return_value=False), patch.object(
            backend, "_download_game_archive", wraps=backend._download_game_archive,
        ) as download:
            self.assertEqual(compare().action, "up_to_date")
            self.assertEqual(compare().action, "up_to_date")
            self.assertEqual(download.call_count, 1)
            write_zip(b"CLOUD" * 256)
            self.assertEqual(compare().action, "pulled")
            self.assertEqual(download.call_count, 2)
            self.assertEqual(self.slot.read_bytes(), b"CLOUD" * 256)

    def test_http_revision_requires_strong_validator_and_encodes_names(self):
        backend = self.pc.RclonePcBackend("test:")
        backend._http_probe_loaded = True
        backend._http_base_url = "https://example.invalid/pc"
        with patch.object(self.pc.urllib.request, "urlopen") as request:
            headers = request.return_value.__enter__.return_value.headers = {"Content-Length": "32"}
            self.assertIsNone(backend._archive_revision("A B", "X #.zip"))
            self.assertEqual(request.call_args.args[0].full_url, "https://example.invalid/pc/A%20B/X%20%23.zip")
            headers["ETag"] = 'W/"weak"'
            self.assertIsNone(backend._archive_revision("A B", "X #.zip"))
            headers["ETag"] = '"strong"'
            self.assertIsNotNone(backend._archive_revision("A B", "X #.zip"))

    def test_quiet_defaults_keep_warning_channel_and_history(self):
        from .services.providers import default_switch_sync_payload
        sw = _load_switch_pc_sync()
        config = self.pc.PcSyncConfig.from_dict({})
        self.assertFalse(config.notify_on_sync)
        self.assertTrue(self.pc.PcSyncConfig.from_dict(config.to_dict()).notify_on_problem)
        self.assertFalse(self.pc.PcSyncConfig.from_dict({"notify_on_sync": False}).notify_on_problem)
        self.assertTrue(self.pc.PcSyncConfig.from_dict({"notify_on_sync": True}).notify_on_sync)
        for raw in ({}, default_switch_sync_payload()):
            cfg = sw.SyncConfig.from_dict(raw)
            self.assertFalse(cfg.notify_on_sync)
            self.assertFalse(cfg.cleanup_old_pc_zips)
            self.assertEqual(cfg.pc_zip_mode, "timestamped")
            self.assertEqual(cfg.initial_conflict_policy, "ask")


class WebDavMaintenanceTests(SimpleTestCase):
    @patch("saves.client_scripts.memcard_sets.probe.subprocess.run")
    def test_probe_reads_final_response_without_exposing_credentials(self, run):
        from .client_scripts.memcard_sets.probe import marker

        run.return_value = SimpleNamespace(returncode=0, stdout=(
            b'HTTP/1.1 200 Connection established\r\nETag: old\r\n\r\n'
            b'HTTP/2 200\r\neTAG: "new"\r\nLast-Modified: Mon, 12:00:01\r\ncontent-length: 321\r\n\r\n'
        ))
        value = marker("https://example.invalid/private/", "version.json", "Basic dGVzdA==")
        self.assertEqual(value, '"new"|Mon, 12:00:01|321')
        args = run.call_args.args[0]
        self.assertEqual(args[:2], ["/usr/bin/curl", "-q"])
        self.assertNotIn("dGVzdA==", " ".join(args))
        self.assertNotIn("private", " ".join(args))
        self.assertIn(b'header = "Authorization: Basic dGVzdA=="', run.call_args.kwargs["input"])
        self.assertNotIn("--location", args)
        self.assertNotIn("-L", args)

    @patch("saves.client_scripts.memcard_sets.probe.subprocess.run")
    def test_probe_never_confuses_errors_with_absence(self, run):
        from .client_scripts.memcard_sets.probe import marker

        for status, expected in [(301, None), (401, None), (404, ""), (500, None), (200, None)]:
            run.return_value = SimpleNamespace(returncode=0, stdout=f"HTTP/2 {status}\r\n\r\n".encode())
            self.assertEqual(marker("https://example.invalid", "version.json", None), expected)
        run.side_effect = subprocess.TimeoutExpired("curl", 5)
        self.assertIsNone(marker("https://example.invalid", "version.json", None))

    @patch("saves.client_scripts.memcard_sets.probe.subprocess.run")
    def test_probe_rejects_unsafe_config(self, run):
        from .client_scripts.memcard_sets.probe import marker

        for url in ("file:///tmp/test", "https://a@b", 'https://a/"\nlocation', "https://a/?query"):
            self.assertIsNone(marker(url, "version.json", None))
        self.assertIsNone(marker("https://example.invalid", "version.json", "Basic abc\nlocation"))
        run.assert_not_called()

    def test_missing_curl_preserves_the_python_probe(self):
        from .client_scripts import pc_save_sync, switch_pc_sync

        for backend, path in (
            (pc_save_sync.RclonePcBackend, ".memcard-agent/version.json"),
            (switch_pc_sync.RcloneBackend, switch_pc_sync.REMOTE_CONFIG_FILENAME),
        ):
            instance = backend.__new__(backend)
            instance._http_probe_loaded = True
            instance._http_base_url = "https://example.invalid"
            instance._http_auth_header = None
            instance.remote = "test:"
            with patch("saves.client_scripts.memcard_sets.probe.marker", side_effect=FileNotFoundError) as probe, \
                    patch("urllib.request.urlopen") as urlopen:
                urlopen.return_value.__enter__.return_value.headers = {"ETag": "old"}
                self.assertEqual(instance.stat_root_file(path), "old||")
                probe.assert_called_once()
