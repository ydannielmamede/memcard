import io
import json
import os
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.test import SimpleTestCase

from .client_scripts.memcard_sets import agent
from .client_scripts.memcard_sets import linux as pilot
from .client_scripts.memcard_sets.contract import InvalidSet, content_id
from .tests_save_set import entry, manifest


class LinuxPilotTests(SimpleTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.roots = {name: self.base / name for name in ("meta", "slots")}
        for name, directory in self.roots.items():
            directory.mkdir()
            (directory / "slot").write_bytes(name.encode())
        self.state = self.base / "state"
        self.url = "https://example.invalid/api/v1/games/1/save-sets/player/main/raw-v1/"
        self.agent = pilot.LinuxSaveSet(self.url, "temporary", self.roots, self.state)
        self.addCleanup(self.agent.close)
        self.info = {"set": "demo", "device": 1, "schema": 1, "head": None, "uploads_enabled": True}

    def test_peer_agent_ownership_is_revalidated_and_follows_aliases(self):
        alias = self.base / "alias"
        alias.symlink_to(self.roots["slots"], target_is_directory=True)
        pc = SimpleNamespace(slug="pc", enabled=True, save_dirs=[str(alias)])
        switch = SimpleNamespace(slug="switch", enabled=True, local_dir=self.roots["slots"])
        with patch.dict(os.environ, {"HOME": str(self.base), "XDG_CONFIG_HOME": str(self.base)}):
            for game, peer, row in [
                (pc, "memcard/switch-sync.json", {"local_dir": str(alias / "nested")}),
                (switch, "memcard-pc-sync/config.json", {"custom_save_paths": [str(alias)]}),
            ]:
                config = SimpleNamespace(games=[game], state_dir=self.state)
                path = self.base / peer
                path.parent.mkdir()
                path.write_text(json.dumps({"games": [dict(row, enabled=False)]}))
                self.assertEqual(agent._validated_roots(config, game), {"main": self.roots["slots"]})
                path.write_text(json.dumps({"games": [row]}))
                with self.assertRaisesRegex(InvalidSet, "outro jogo ou agente"):
                    agent._validated_roots(config, game)
                path.write_text("{")
                with self.assertRaisesRegex(InvalidSet, "configuração"):
                    agent._validated_roots(config, game)

    def test_only_verified_unchanged_revision_can_skip_reading_content(self):
        manifest = pilot._capture(self.roots)
        receipt = {"content_id": content_id(manifest), "revision": "a"}
        info = dict(
            self.info, head={"receipt": receipt, "confirmed_here": True, "manifest": manifest}
        )
        binding = {
            "url": self.url,
            "set": "demo",
            "device": 1,
            "roots": {name: str(path) for name, path in self.roots.items()},
        }
        pilot._atomic_write_json(self.agent.state_file, {"binding": binding, "base": receipt})
        with (
            patch.object(self.agent, "_head", return_value=info),
            patch.object(pilot, "_fingerprint", return_value="same"),
            patch.object(pilot, "_capture", wraps=pilot._capture) as capture,
        ):
            self.assertEqual(self.agent.sync(), "confirm")
            self.assertEqual(self.agent.sync(), "confirm")
            self.assertEqual(capture.call_count, 1)
            with patch.object(pilot, "_fingerprint", return_value=None):
                self.assertEqual(self.agent.sync(), "confirm")
                self.assertEqual(capture.call_count, 2)
            info["head"]["receipt"] = dict(receipt, revision="b")
            with patch.object(self.agent, "_request", side_effect=TimeoutError):
                with self.assertRaises(TimeoutError):
                    self.agent.sync()
            self.assertEqual(capture.call_count, 3)

    def test_replacing_same_length_file_invalidates_index_even_with_preserved_mtime(self):
        slot = self.roots["meta"] / "slot"
        stat = slot.stat()
        with (
            patch.object(pilot, "_local_devices", return_value={stat.st_dev}),
            patch.object(pilot.time, "time_ns", return_value=stat.st_ctime_ns + 10**12),
        ):
            first = pilot._fingerprint(self.roots)
            slot.write_bytes(b"EDIT")
            pilot.os.utime(slot, ns=(stat.st_atime_ns, stat.st_mtime_ns))
            second = pilot._fingerprint(self.roots)
            self.assertFalse(first and first == second)

    def test_controlled_session_refuses_concurrent_work_and_blocks_conflicts(self):
        def play():
            with self.assertRaises(TimeoutError):
                self.agent.sync()
            other = pilot.LinuxSaveSet(self.url, "temporary", self.roots, self.base / "other")
            with self.assertRaises(BlockingIOError):
                other.sync()
            other.close()

        with patch.object(self.agent, "_compare", side_effect=["confirm", "publish", "conflict"]):
            self.assertEqual(self.agent.run_session(play), "publish")
            self.assertEqual(
                self.agent.run_session(lambda: self.fail("conflict launched")), "conflict"
            )

    def test_retries_same_snapshot_with_same_operation_and_checks_device(self):
        with (
            patch.object(self.agent, "_head", return_value=self.info),
            patch.object(self.agent, "_publish", side_effect=TimeoutError) as publish,
        ):
            for _ in range(2):
                with self.assertRaises(TimeoutError):
                    self.agent.sync()
            self.assertEqual(publish.call_args_list[0].args[0], publish.call_args_list[1].args[0])
            (self.roots["slots"] / "slot").write_bytes(b"change")
            with self.assertRaises(TimeoutError):
                self.agent.sync()
            self.assertNotEqual(
                publish.call_args_list[0].args[0]["operation"],
                publish.call_args.args[0]["operation"],
            )
            self.info["device"] = 2
            with self.assertRaises(InvalidSet):
                self.agent.sync()
            self.assertEqual(publish.call_count, 3)

    def test_rollback_or_block_after_second_root_failure(self):
        before = pilot._capture(self.roots)
        incoming = self.base / "incoming"
        for root in self.roots:
            (incoming / root).mkdir(parents=True)
            (incoming / root / "slot").write_bytes(b"next")
        after = pilot._capture({r: incoming / r for r in self.roots})
        replace = pilot._replace
        for fault in (OSError("full"), SystemExit("interrupted")):

            def interrupt(source, target):
                if source == incoming / "slots/slot":
                    raise fault
                replace(source, target)

            with patch.object(pilot, "_replace", side_effect=interrupt):
                with self.assertRaises(type(fault)):
                    pilot._apply(self.roots, self.state, before, after, incoming)
            marker = self.state / "restore.json"
            if isinstance(fault, OSError):
                self.assertFalse(marker.exists())
                self.assertEqual(content_id(pilot._capture(self.roots)), content_id(before))
            else:
                backup = Path(json.loads(marker.read_text())["backup"])
                self.assertEqual((backup / "meta/slot").read_bytes(), b"meta")
                slot = self.roots["slots"] / "slot"
                for changed in (slot, backup / "meta/slot"):
                    saved = changed.read_bytes()
                    changed.write_bytes(b"other")
                    with self.assertRaises(InvalidSet), self.agent._session():
                        self.fail("unsafe recovery")
                    self.assertTrue(marker.exists())
                    self.assertEqual(changed.read_bytes(), b"other")
                    changed.write_bytes(saved)
                with self.agent._session():
                    self.assertFalse(marker.exists())
                    self.assertEqual(content_id(pilot._capture(self.roots)), content_id(before))
                self.assertTrue(backup.is_dir())

    def test_crash_after_last_write_keeps_complete_revision_and_backup(self):
        before = pilot._capture(self.roots)
        incoming = self.base / "incoming"
        for root in self.roots:
            (incoming / root).mkdir(parents=True)
            (incoming / root / "slot").write_bytes(b"next")
        after = pilot._capture({r: incoming / r for r in self.roots})
        replace = pilot._replace

        def interrupt(source, target):
            replace(source, target)
            if source == incoming / "slots/slot":
                raise SystemExit()

        with patch.object(pilot, "_replace", side_effect=interrupt), self.assertRaises(SystemExit):
            pilot._apply(self.roots, self.state, before, after, incoming)
        with self.agent._session():
            self.assertEqual(content_id(pilot._capture(self.roots)), content_id(after))
            self.assertFalse((self.state / "restore.json").exists())
        (backup,) = (self.state / "backups").iterdir()
        self.assertEqual((backup / "slots/slot").read_bytes(), b"slots")

    def test_invalid_download_is_rejected_without_touching_disk_saves(self):
        head = {"manifest": manifest(entry("slot", b"new")), "receipt": {"revision": "example"}}
        for data in (b"ne", b"bad", b"new-extra"):
            response = Mock(raw=io.BytesIO(data))
            with (
                tempfile.TemporaryDirectory() as stage,
                patch.object(self.agent, "_request", return_value=response),
            ):
                response.__enter__ = Mock(return_value=response)
                response.__exit__ = Mock(return_value=False)
                with self.assertRaises(InvalidSet):
                    self.agent._download(head, Path(stage))
            self.assertEqual((self.roots["slots"] / "slot").read_bytes(), b"slots")

    def test_cannot_mix_state_and_saves_or_follow_links(self):
        with self.assertRaises(InvalidSet):
            pilot.LinuxSaveSet(self.url, "temporary", self.roots, self.roots["slots"] / "state")
        with self.assertRaises(InvalidSet):
            pilot.LinuxSaveSet(
                self.url.replace("https:", "http:"), "temporary", self.roots, self.state
            )
        (self.roots["slots"] / "link").symlink_to(self.base / "meta/slot")
        with self.assertRaises(InvalidSet):
            pilot._capture(self.roots)

    def test_refuses_to_remove_unlisted_slot(self):
        before = pilot._capture(self.roots)
        after = manifest(entry("slot", b"new"))
        with self.assertRaises(InvalidSet):
            pilot._apply(self.roots, self.state, before, after, self.base / "missing")
        self.assertEqual(content_id(before), content_id(pilot._capture(self.roots)))

    def test_space_check_precedes_every_local_write(self):
        before = pilot._capture(self.roots)
        with patch.object(pilot.shutil, "disk_usage", return_value=Mock(free=1)):
            with self.assertRaisesRegex(InvalidSet, "Espaço"):
                pilot._apply(self.roots, self.state, before, before, self.base)
        self.assertFalse((self.state / "backups").exists())
        self.assertFalse((self.state / "restore.json").exists())
        self.assertEqual(content_id(before), content_id(pilot._capture(self.roots)))
