from __future__ import annotations

import hashlib
import json
import tempfile
from pathlib import Path
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from saves.models import Conflict, Device, Game, SaveVersion, UserAccessProfile
from saves.services.archive import restore_version_to_active_safe
from saves.services.audit import create_api_token
from saves.services.redaction import redact_sensitive_text


class ResilienceIntegrityTests(TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.saves_root = self.root / "saves"
        self.data_dir = self.root / "data"
        self.saves_root.mkdir(parents=True)
        self.data_dir.mkdir(parents=True)
        self.user = get_user_model().objects.create_user(
            username="res-user", password="secret"
        )
        UserAccessProfile.objects.create(
            user=self.user, role=UserAccessProfile.Role.ADMIN
        )
        self.token_obj, self.token = create_api_token(
            name="Resilience Desktop",
            scopes=("readonly", "scan", "write", "agent"),
            created_by=self.user,
        )
        self.client = Client()
        self.dev_a = Device.objects.create(name="PC-A")
        self.dev_b = Device.objects.create(name="Switch-B")
        self.game = Game.objects.create(
            name="Celeste", canonical_key="celeste", platform="pc"
        )

    def tearDown(self):
        self.tmp.cleanup()

    def _make_version(self, rel_path: str, data: bytes, device: Device) -> SaveVersion:
        full = self.saves_root / rel_path
        full.parent.mkdir(parents=True, exist_ok=True)
        full.write_bytes(data)
        return SaveVersion.objects.create(
            game=self.game,
            device=device,
            relative_path=rel_path,
            origin_path=rel_path,
            sha256=hashlib.sha256(data).hexdigest(),
            size=len(data),
            modified_at=timezone.now(),
            kind=SaveVersion.Kind.SRM,
        )

    def test_redaction_strips_paths_pairing_basic_and_secrets(self):
        raw = (
            "Pairing my_pair_secret Basic dXNlcjpwYXNz "
            "Bearer mc_tok_12345678 /home/alice/saves C:\\Users\\bob\\data"
        )
        clean = redact_sensitive_text(raw, redact_paths=True)
        self.assertNotIn("my_pair_secret", clean)
        self.assertNotIn("dXNlcjpwYXNz", clean)
        self.assertNotIn("mc_tok_12345678", clean)
        self.assertNotIn("/home/alice/", clean)
        self.assertNotIn("C:\\Users\\bob\\", clean)

    def test_restore_blocks_hash_mismatch_and_corrupt_data(self):
        with override_settings(
            SAVES_ROOT=self.saves_root,
            DATA_DIR=self.data_dir,
            SNAPSHOTS_DIR=self.data_dir / "snapshots",
            ALLOW_RESTORE=True,
        ):
            payload = b"valid-save-data-" + b"A" * 64
            ver = self._make_version("retroarch/saves/celeste.srm", payload, self.dev_a)
            ver.sha256 = "0" * 64
            ver.save(update_fields=["sha256"])
            with self.assertRaises(ValueError):
                restore_version_to_active_safe(ver)

            # Corrupt all-zero payload blocked
            zeros = b"\x00" * 128
            bad_ver = self._make_version("retroarch/saves/bad.srm", zeros, self.dev_a)
            with self.assertRaises(ValueError):
                restore_version_to_active_safe(bad_ver)

    def test_disk_full_preserves_existing_active_save(self):
        with override_settings(
            SAVES_ROOT=self.saves_root,
            DATA_DIR=self.data_dir,
            SNAPSHOTS_DIR=self.data_dir / "snapshots",
            ALLOW_RESTORE=True,
        ):
            original = b"precious-existing-save-" + b"Z" * 64
            target_path = self.saves_root / "retroarch/saves/celeste.srm"
            target_path.parent.mkdir(parents=True, exist_ok=True)
            target_path.write_bytes(original)

            new_payload = b"new-save-bytes-" + b"B" * 64
            ver = SaveVersion.objects.create(
                game=self.game,
                device=self.dev_b,
                relative_path="retroarch/saves/celeste.srm",
                origin_path="retroarch/saves/celeste.srm",
                sha256=hashlib.sha256(new_payload).hexdigest(),
                size=len(new_payload),
                modified_at=timezone.now(),
                kind=SaveVersion.Kind.SRM,
            )
            with mock.patch("saves.services.archive.read_version_bytes", return_value=new_payload), \
                 mock.patch("saves.services.archive.os.replace", side_effect=OSError(28, "No space left on device")):
                with self.assertRaises(OSError):
                    restore_version_to_active_safe(ver)
            # Active save must remain intact
            self.assertEqual(target_path.read_bytes(), original)

    def test_conflict_resolve_backup_undo_and_convergence_and_policy(self):
        with override_settings(
            SAVES_ROOT=self.saves_root,
            DATA_DIR=self.data_dir,
            SNAPSHOTS_DIR=self.data_dir / "snapshots",
            ALLOW_RESTORE=True,
        ):
            data_a = b"save-version-alpha-" + b"1" * 64
            data_b = b"save-version-beta--" + b"2" * 64
            va = self._make_version("retroarch/saves/slot.srm", data_a, self.dev_a)
            vb = SaveVersion.objects.create(
                game=self.game,
                device=self.dev_b,
                relative_path="retroarch/saves/slot.srm",
                origin_path="retroarch/saves/slot.srm",
                sha256=hashlib.sha256(data_b).hexdigest(),
                size=len(data_b),
                modified_at=timezone.now(),
                kind=SaveVersion.Kind.SRM,
            )
            conflict = Conflict.objects.create(
                game=self.game,
                relative_path="retroarch/saves/slot.srm",
                reason=Conflict.Reason.TWO_HASHES,
            )
            conflict.versions.add(va, vb)

            # Default policy is ask (never clock-based auto-delete)
            self.assertEqual(self.game.conflict_policy, "ask")

            # Change per-game policy explicitly
            pol = self.client.post(
                f"/api/v1/games/{self.game.pk}/conflict-policy/",
                data=json.dumps({"conflict_policy": "prefer_pc"}),
                content_type="application/json",
                HTTP_AUTHORIZATION=f"Bearer {self.token}",
                HTTP_HOST="localhost",
            )
            self.assertEqual(pol.status_code, 200)
            self.assertEqual(pol.json()["conflict_policy"], "prefer_pc")

            # Resolve by restoring vb (saves pre-restore snapshot of data_a)
            with mock.patch("saves.services.archive.read_version_bytes", return_value=data_b), \
                 mock.patch("saves.api_v1_writes.scan_saves"):
                res = self.client.post(
                    f"/api/v1/conflicts/{conflict.pk}/resolve/",
                    data=json.dumps(
                        {
                            "chosen_version_id": vb.pk,
                            "action": "restore",
                            "confirm_text": "CONFIRMAR",
                        }
                    ),
                    content_type="application/json",
                    HTTP_AUTHORIZATION=f"Bearer {self.token}",
                    HTTP_HOST="localhost",
                )
            self.assertEqual(res.status_code, 200, res.content)
            self.assertEqual(res.json()["convergence_status"], "pending")
            self.assertTrue(res.json()["can_undo"])
            target = self.saves_root / "retroarch/saves/slot.srm"
            self.assertEqual(target.read_bytes(), data_b)

            # Confirm convergence
            conv = self.client.post(
                f"/api/v1/conflicts/{conflict.pk}/confirm-convergence/",
                HTTP_AUTHORIZATION=f"Bearer {self.token}",
                HTTP_HOST="localhost",
            )
            self.assertEqual(conv.status_code, 200)
            self.assertEqual(conv.json()["convergence_status"], "converged")

            # Undo restores pre-restore snapshot (data_a)
            with mock.patch("saves.api_v1_writes.scan_saves"):
                undo = self.client.post(
                    f"/api/v1/conflicts/{conflict.pk}/undo/",
                    data=json.dumps({"confirm_text": "CONFIRMAR"}),
                    content_type="application/json",
                    HTTP_AUTHORIZATION=f"Bearer {self.token}",
                    HTTP_HOST="localhost",
                )
            self.assertEqual(undo.status_code, 200, undo.content)
            self.assertEqual(undo.json()["convergence_status"], "reverted")
            self.assertEqual(target.read_bytes(), data_a)

    def test_api_v1_diagnostics_is_redacted_and_includes_scanner_version(self):
        resp = self.client.get(
            "/api/v1/diagnostics/",
            HTTP_AUTHORIZATION=f"Bearer {self.token}",
            HTTP_HOST="localhost",
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertTrue(body["ok"])
        self.assertIn("scanner_version", body)
        self.assertIn("webdav_health", body)
        self.assertIn("client_sync_summary", body)
        self.assertNotIn("/home/", json.dumps(body))


class FallbackJobCommitTests(TestCase):
    @mock.patch("saves.services.jobs.is_scanner_worker_alive", return_value=False)
    @mock.patch("saves.services.jobs.threading.Thread")
    def test_start_only_after_commit_and_never_after_rollback(self, thread, _alive):
        from django.db import transaction

        from saves.models import BackgroundJob
        from saves.services.jobs import enqueue_job

        with self.captureOnCommitCallbacks(execute=True):
            with transaction.atomic():
                enqueue_job(BackgroundJob.JobType.SCAN, async_mode=True)
                transaction.set_rollback(True)
        thread.return_value.start.assert_not_called()
        self.assertFalse(BackgroundJob.objects.exists())

        with self.captureOnCommitCallbacks(execute=True):
            started, _, job = enqueue_job(BackgroundJob.JobType.SCAN, async_mode=True)
            self.assertTrue(started)
            thread.return_value.start.assert_not_called()
        thread.return_value.start.assert_called_once_with()
        self.assertEqual(thread.call_args.kwargs["args"], (job.pk,))
