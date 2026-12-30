from __future__ import annotations

import hashlib
import json
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from saves.models import Conflict, Device, Game, SaveVersion, UserAccessProfile
from saves.services.audit import create_api_token


class ApiV1WritesTests(TestCase):
    def setUp(self):
        cache.clear()
        self.tmpdir = tempfile.TemporaryDirectory()
        self.saves_root = Path(self.tmpdir.name) / "saves"
        self.archive_dir = Path(self.tmpdir.name) / "snapshots"
        self.saves_root.mkdir(parents=True, exist_ok=True)
        self.archive_dir.mkdir(parents=True, exist_ok=True)

        self.override = override_settings(
            SAVES_ROOT=self.saves_root,
            SNAPSHOT_ARCHIVE_DIR=self.archive_dir,
            ALLOW_RESTORE=True,
            RATE_LIMIT_ENABLED=True,
            API_V1_WRITE_RATE_LIMIT_MAX=60,
            API_V1_WRITE_RATE_LIMIT_WINDOW=60,
        )
        self.override.enable()

        self.device = Device.objects.create(name="Desktop Linux")
        self.game = Game.objects.create(
            name="Chrono Trigger",
            canonical_key="chrono trigger",
            platform="snes",
        )
        save_dir = self.saves_root / "retroarch" / "saves"
        save_dir.mkdir(parents=True, exist_ok=True)
        self.save_bytes_a = b"CHRONO_SAVE_PAYLOAD_ALPHA_" * 20
        self.save_bytes_b = b"CHRONO_SAVE_PAYLOAD_BRAVO_" * 20
        self.save_path = save_dir / "Chrono Trigger.srm"
        self.save_path.write_bytes(self.save_bytes_a)
        sha_a = hashlib.sha256(self.save_bytes_a).hexdigest()
        sha_b = hashlib.sha256(self.save_bytes_b).hexdigest()

        snap_b = self.archive_dir / sha_b[:2] / sha_b
        snap_b.parent.mkdir(parents=True, exist_ok=True)
        snap_b.write_bytes(self.save_bytes_b)

        self.ver_a = SaveVersion.objects.create(
            game=self.game,
            device=self.device,
            relative_path="retroarch/saves/Chrono Trigger.srm",
            sha256=sha_a,
            size=len(self.save_bytes_a),
            modified_at=timezone.now(),
            kind=SaveVersion.Kind.SRM,
        )
        self.ver_b = SaveVersion.objects.create(
            game=self.game,
            device=self.device,
            relative_path="retroarch/saves/Chrono Trigger.srm",
            sha256=sha_b,
            size=len(self.save_bytes_b),
            modified_at=timezone.now(),
            kind=SaveVersion.Kind.SRM,
            archived_path=f"{sha_b[:2]}/{sha_b}",
        )
        self.conflict = Conflict.objects.create(
            game=self.game,
            relative_path="retroarch/saves/Chrono Trigger.srm",
            reason=Conflict.Reason.TWO_HASHES,
        )
        self.conflict.versions.add(self.ver_a, self.ver_b)

        self.ro_obj, self.ro_token = create_api_token(name="RO", scopes=["readonly"])
        self.wr_obj, self.wr_token = create_api_token(name="WR", scopes=["readonly", "write"])
        self.ad_obj, self.ad_token = create_api_token(
            name="AD", scopes=["readonly", "write", "admin", "scan"]
        )

    def tearDown(self):
        self.override.disable()
        self.tmpdir.cleanup()

    def _auth(self, token: str) -> dict[str, str]:
        return {"HTTP_AUTHORIZATION": f"Bearer {token}"}

    def test_me_and_auth_failures(self):
        resp = self.client.get("/api/v1/me/")
        self.assertEqual(resp.status_code, 401)
        self.assertEqual(resp["Cache-Control"], "no-store")

        resp = self.client.get("/api/v1/me/", **self._auth("mc_invalid"))
        self.assertEqual(resp.status_code, 401)

        resp = self.client.get("/api/v1/me/", **self._auth(self.wr_token))
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["user_role"], "write")
        self.assertTrue(data["allow_restore"])
        self.assertIn("write", data["scopes"])

    def test_scope_isolation_readonly_vs_write_vs_admin(self):
        # readonly cannot mutate
        resp = self.client.post(
            f"/api/v1/games/{self.game.pk}/favorite/",
            data=json.dumps({"is_favorite": True}),
            content_type="application/json",
            **self._auth(self.ro_token),
        )
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(resp.json()["error"], "insufficient_scope")

        # write can mutate game, cannot access admin tokens
        resp = self.client.post(
            f"/api/v1/games/{self.game.pk}/favorite/",
            data=json.dumps({"is_favorite": True}),
            content_type="application/json",
            **self._auth(self.wr_token),
        )
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["is_favorite"])

        resp = self.client.get("/api/v1/tokens/", **self._auth(self.wr_token))
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(resp.json()["error"], "insufficient_scope")

        # query token must not authorize POST writes
        resp = self.client.post(
            f"/api/v1/games/{self.game.pk}/favorite/?token={self.wr_token}",
            data=json.dumps({"is_favorite": False}),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 401)

    def test_retention_pin_and_download(self):
        resp = self.client.post(
            f"/api/v1/games/{self.game.pk}/retention/",
            data=json.dumps({"retention_keep_override": 15}),
            content_type="application/json",
            **self._auth(self.wr_token),
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["retention_keep_override"], 15)

        resp = self.client.post(
            f"/api/v1/games/{self.game.pk}/retention/",
            data=json.dumps({"retention_keep_override": 999}),
            content_type="application/json",
            **self._auth(self.wr_token),
        )
        self.assertEqual(resp.status_code, 400)

        resp = self.client.post(
            f"/api/v1/versions/{self.ver_a.pk}/pin/",
            data=json.dumps({"pinned": True, "note": "Endgame"}),
            content_type="application/json",
            **self._auth(self.wr_token),
        )
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["pinned"])
        self.assertEqual(resp.json()["note"], "Endgame")

        resp = self.client.get(
            f"/api/v1/versions/{self.ver_b.pk}/download/",
            **self._auth(self.ro_token),
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp["X-MemCard-SHA256"], self.ver_b.sha256)
        body = b"".join(resp.streaming_content)
        self.assertEqual(body, self.save_bytes_b)

    def test_conflict_detail_resolve_and_restore(self):
        resp = self.client.get(
            f"/api/v1/conflicts/{self.conflict.pk}/",
            **self._auth(self.ro_token),
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(len(data["candidates"]), 2)
        self.assertTrue(data["allow_restore"])

        # restore requires CONFIRMAR
        resp = self.client.post(
            f"/api/v1/conflicts/{self.conflict.pk}/resolve/",
            data=json.dumps(
                {"chosen_version_id": self.ver_b.pk, "action": "restore", "confirm_text": "nope"}
            ),
            content_type="application/json",
            **self._auth(self.wr_token),
        )
        self.assertEqual(resp.status_code, 400)

        resp = self.client.post(
            f"/api/v1/conflicts/{self.conflict.pk}/resolve/",
            data=json.dumps(
                {
                    "chosen_version_id": self.ver_b.pk,
                    "action": "restore",
                    "confirm_text": "CONFIRMAR",
                    "note": "Preferir bravo",
                }
            ),
            content_type="application/json",
            **self._auth(self.wr_token),
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(self.save_path.read_bytes(), self.save_bytes_b)
        self.conflict.refresh_from_db()
        self.assertFalse(self.conflict.is_open)

    def test_game_detail_reports_only_active_bases_for_this_game(self):
        from saves.models import TrackedFile

        tracked = TrackedFile.objects.create(
            relative_path=self.ver_a.relative_path, size=self.ver_a.size,
            mtime_ns=self.save_path.stat().st_mtime_ns, last_sha256=self.ver_a.sha256,
        )
        TrackedFile.objects.create(
            relative_path="other/slot.srm", size=1, mtime_ns=1, last_sha256="a" * 64,
        )
        url = f"/api/v1/games/{self.game.pk}/"
        result = self.client.get(url, **self._auth(self.ro_token)).json()
        self.assertEqual(result["versions"][0]["id"], self.ver_b.pk)
        self.assertEqual(result["upload_bases"], {self.ver_a.relative_path: self.ver_a.sha256})
        tracked.missing = True
        tracked.save()
        self.assertEqual(self.client.get(url, **self._auth(self.ro_token)).json()["upload_bases"], {})

    def _conditional_upload(self, base, data):
        return self.client.post(
            f"/api/v1/games/{self.game.pk}/upload-save/",
            data={"target_path": self.ver_a.relative_path, "base_sha256": base,
                  "save_file": SimpleUploadedFile(self.save_path.name, data)},
            **self._auth(self.wr_token),
        )

    def test_upload_same_base_replay_and_two_writers(self):
        from saves.models import ScanRun

        first = b"SAVE_FROM_DEVICE_A_0024" * 32
        second = b"SAVE_FROM_DEVICE_B_0072" * 32
        base = self.ver_a.sha256
        digest = hashlib.sha256(first).hexdigest()
        result = self._conditional_upload(base, first)
        self.assertEqual(result.status_code, 200, result.content)
        self.assertFalse(result.json()["already_current"])
        self.assertEqual(result.json()["sha256"], digest)
        before = self.save_path.stat()
        scans = ScanRun.objects.count()
        # Same submission after losing the HTTP response.
        replay = self._conditional_upload(base, first)
        self.assertEqual(replay.status_code, 200)
        self.assertTrue(replay.json()["already_current"])
        self.assertEqual(ScanRun.objects.count(), scans)
        stale = self._conditional_upload(base, second)
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(stale.json()["current_sha256"], digest)
        self.assertEqual(self.save_path.stat().st_ino, before.st_ino)
        self.assertEqual(self.save_path.read_bytes(), first)
        self.assertEqual(self._conditional_upload(digest, second).status_code, 200)
        self.assertEqual(self.save_path.read_bytes(), second)

    def test_conditional_upload_rejects_missing_changed_and_invalid_base(self):
        new = b"DO_NOT_OVERWRITE_OFFLINE_CHANGES" * 24
        self.assertEqual(self._conditional_upload("", new).status_code, 400)
        self.save_path.write_bytes(self.save_bytes_b)
        self.assertEqual(self._conditional_upload(self.ver_a.sha256, new).status_code, 409)
        self.assertEqual(self.save_path.read_bytes(), self.save_bytes_b)
        self.save_path.unlink()
        self.assertEqual(self._conditional_upload(self.ver_a.sha256, new).status_code, 409)
        self.assertFalse(self.save_path.exists())

    def test_external_write_during_snapshot_aborts_upload(self):
        from saves.services.archive import store_snapshot

        def external_update(path, digest):
            snapshot = store_snapshot(path, digest)
            path.write_bytes(self.save_bytes_b)
            return snapshot

        with patch("saves.services.archive.store_snapshot", side_effect=external_update):
            result = self._conditional_upload(self.ver_a.sha256, b"SAVE_FROM_A" * 64)
        self.assertEqual(result.status_code, 409)
        self.assertEqual(self.save_path.read_bytes(), self.save_bytes_b)
        self.assertFalse(list(self.save_path.parent.glob(".upload-*")))

    def test_upload_corrupt_blocked_and_allow_restore_false(self):
        corrupt = SimpleUploadedFile("Chrono Trigger.srm", b"\x00" * 512)
        resp = self.client.post(
            f"/api/v1/games/{self.game.pk}/upload-save/",
            data={
                "target_path": "retroarch/saves/Chrono Trigger.srm",
                "save_file": corrupt,
            },
            **self._auth(self.wr_token),
        )
        self.assertEqual(resp.status_code, 422)
        self.assertEqual(resp.json()["error"], "corrupt_save")

        good_payload = b"VALID_NEW_CHRONO_SAVE_1234567890" * 16
        good = SimpleUploadedFile("Chrono Trigger.srm", good_payload)
        resp = self.client.post(
            f"/api/v1/games/{self.game.pk}/upload-save/",
            data={
                "target_path": "retroarch/saves/Chrono Trigger.srm",
                "save_file": good,
            },
            **self._auth(self.wr_token),
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(self.save_path.read_bytes(), good_payload)

        with override_settings(ALLOW_RESTORE=False):
            resp = self.client.post(
                f"/api/v1/versions/{self.ver_a.pk}/restore/",
                data=json.dumps({"confirm_text": "CONFIRMAR"}),
                content_type="application/json",
                **self._auth(self.wr_token),
            )
            self.assertEqual(resp.status_code, 403)
            self.assertEqual(resp.json()["error"], "restore_disabled")

    def test_admin_devices_tokens_shared_settings_audit_and_prune(self):
        resp = self.client.post(
            "/api/v1/devices/",
            data=json.dumps({"name": "Steam Deck", "notes": "Portátil"}),
            content_type="application/json",
            **self._auth(self.ad_token),
        )
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.json()["device"]["name"], "Steam Deck")

        resp = self.client.get("/api/v1/tokens/", **self._auth(self.ad_token))
        self.assertEqual(resp.status_code, 200)
        for tok in resp.json()["tokens"]:
            self.assertNotIn("token_hash", tok)

        resp = self.client.post(
            f"/api/v1/tokens/{self.ro_obj.pk}/revoke/",
            **self._auth(self.ad_token),
        )
        self.assertEqual(resp.status_code, 200)
        # revoked token must immediately return 401
        resp = self.client.get("/api/v1/me/", **self._auth(self.ro_token))
        self.assertEqual(resp.status_code, 401)

        resp = self.client.post(
            "/api/v1/settings/shared/",
            data=json.dumps({"retention_keep_saves": 12, "retention_policy": "linear"}),
            content_type="application/json",
            **self._auth(self.ad_token),
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["retention_keep_saves"], 12)
        self.assertEqual(resp.json()["retention_policy"], "linear")

        resp = self.client.post(
            "/api/v1/storage/prune/",
            data=json.dumps({"dry_run": True}),
            content_type="application/json",
            **self._auth(self.wr_token),
        )
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["dry_run"])

        resp = self.client.get("/api/v1/audit/", **self._auth(self.ad_token))
        self.assertEqual(resp.status_code, 200)
        self.assertGreaterEqual(len(resp.json()["events"]), 1)

    def test_session_post_requires_csrf_and_admin_role(self):
        user = get_user_model().objects.create_user(username="alice", password="pw")
        UserAccessProfile.objects.create(user=user, role=UserAccessProfile.Role.ADMIN)
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(user)

        resp = csrf_client.post(
            f"/api/v1/games/{self.game.pk}/favorite/",
            data=json.dumps({"is_favorite": True}),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(resp.json()["error"], "csrf_failed")

    def test_rate_limit_on_api_v1_writes(self):
        with override_settings(API_V1_WRITE_RATE_LIMIT_MAX=2, API_V1_WRITE_RATE_LIMIT_WINDOW=60):
            r1 = self.client.post(
                f"/api/v1/games/{self.game.pk}/favorite/",
                data=json.dumps({"is_favorite": True}),
                content_type="application/json",
                **self._auth(self.wr_token),
            )
            r2 = self.client.post(
                f"/api/v1/games/{self.game.pk}/favorite/",
                data=json.dumps({"is_favorite": False}),
                content_type="application/json",
                **self._auth(self.wr_token),
            )
            r3 = self.client.post(
                f"/api/v1/games/{self.game.pk}/favorite/",
                data=json.dumps({"is_favorite": True}),
                content_type="application/json",
                **self._auth(self.wr_token),
            )
            self.assertEqual(r1.status_code, 200)
            self.assertEqual(r2.status_code, 200)
            self.assertEqual(r3.status_code, 429)
            self.assertIn("Retry-After", r3)

    def test_game_cover_and_banner_media_endpoints(self):
        png_bytes = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01"
            b"\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
            b"\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00\x05\x00\x01"
            b"\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        # Sem capa inicialmente
        resp = self.client.get(f"/api/v1/games/{self.game.pk}/", **self._auth(self.ro_token))
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(resp.json()["game"]["has_cover"])
        self.assertFalse(resp.json()["game"]["has_banner"])

        resp = self.client.get(f"/api/v1/games/{self.game.pk}/cover/", **self._auth(self.ro_token))
        self.assertEqual(resp.status_code, 404)

        resp = self.client.get(f"/api/v1/games/{self.game.pk}/cover/")
        self.assertEqual(resp.status_code, 401)

        # Com capa salva no MEDIA_ROOT temporário
        media_root = Path(self.tmpdir.name) / "media"
        with override_settings(MEDIA_ROOT=media_root):
            self.game.cover.save("chrono_test.png", SimpleUploadedFile("chrono_test.png", png_bytes, content_type="image/png"))
            resp = self.client.get("/api/v1/games/", **self._auth(self.ro_token))
            self.assertEqual(resp.status_code, 200)
            self.assertTrue(resp.json()["games"][0]["has_cover"])

            resp = self.client.get(f"/api/v1/games/{self.game.pk}/cover/", **self._auth(self.ro_token))
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp["Content-Type"], "image/png")
            self.assertEqual(b"".join(resp.streaming_content), png_bytes)

    def test_games_sort_recent_and_latest_version_fields(self):
        from datetime import timedelta

        # Favorito antigo
        self.game.is_favorite = True
        self.game.save(update_fields=["is_favorite"])
        older_ts = timezone.now() - timedelta(days=2)
        SaveVersion.objects.filter(game=self.game).update(modified_at=older_ts)

        # Não-favorito mais recente
        newer_device = Device.objects.create(name="Steam Deck", slug="steam-deck")
        newer_game = Game.objects.create(
            name="Hades II",
            canonical_key="pc:hades-ii",
            platform="PC",
            is_favorite=False,
        )
        newer_ts = timezone.now() - timedelta(minutes=8)
        newer_ver = SaveVersion.objects.create(
            game=newer_game,
            device=newer_device,
            relative_path="pc/Hades II/hades2_latest.zip",
            sha256="b" * 64,
            size=4096,
            modified_at=newer_ts,
            kind=SaveVersion.Kind.PC,
        )

        # Jogo sem versões (deve ficar por último em sort=recent)
        empty_game = Game.objects.create(
            name="AAA Empty",
            canonical_key="pc:aaa-empty",
            platform="PC",
            is_favorite=False,
        )

        resp_default = self.client.get("/api/v1/games/", **self._auth(self.ro_token))
        self.assertEqual(resp_default.status_code, 200)
        self.assertEqual(resp_default.json()["games"][0]["id"], self.game.pk)

        resp_recent = self.client.get("/api/v1/games/?sort=recent", **self._auth(self.ro_token))
        self.assertEqual(resp_recent.status_code, 200)
        items = resp_recent.json()["games"]
        self.assertEqual([g["id"] for g in items], [newer_game.pk, self.game.pk, empty_game.pk])
        first = items[0]
        self.assertEqual(first["latest_version_id"], newer_ver.pk)
        self.assertEqual(first["latest_device"], "Steam Deck")
        self.assertEqual(first["latest_sha256"], "b" * 64)
        self.assertEqual(first["latest_size"], 4096)
        self.assertEqual(first["latest_filename"], "hades2_latest.zip")
        self.assertEqual(first["latest_relative_path"], "pc/Hades II/hades2_latest.zip")
        last = items[-1]
        self.assertIsNone(last["latest_version_id"])
        self.assertIsNone(last["latest_filename"])
        self.assertIsNone(last["latest_device"])

    def test_game_fetch_cover_and_banner_endpoints(self):
        png_bytes = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01"
            b"\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
            b"\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00\x05\x00\x01"
            b"\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        # Escopo readonly bloqueado
        resp = self.client.post(
            f"/api/v1/games/{self.game.pk}/fetch-cover/",
            data=json.dumps({"force": False}),
            content_type="application/json",
            **self._auth(self.ro_token),
        )
        self.assertEqual(resp.status_code, 403)

        # Sem STEAMGRIDDB_API_KEY configurada -> 400
        with patch("saves.api_v1_writes.get_setting", return_value=""):
            resp = self.client.post(
                f"/api/v1/games/{self.game.pk}/fetch-banner/",
                data=json.dumps({"force": True}),
                content_type="application/json",
                **self._auth(self.wr_token),
            )
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.json()["error"], "steamgriddb_not_configured")

        media_root = Path(self.tmpdir.name) / "media_fetch"

        def fake_fetch_cover(game, *, force=False):
            game.cover.save("chrono_cov.png", SimpleUploadedFile("chrono_cov.png", png_bytes, content_type="image/png"), save=False)
            game.cover_checked_at = timezone.now()
            game.save(update_fields=["cover", "cover_checked_at"])
            return True

        def fake_fetch_banner(game, *, force=False):
            game.banner.save("chrono_ban.png", SimpleUploadedFile("chrono_ban.png", png_bytes, content_type="image/png"), save=False)
            game.banner_checked_at = timezone.now()
            game.save(update_fields=["banner", "banner_checked_at"])
            return True

        with (
            override_settings(MEDIA_ROOT=media_root),
            patch("saves.api_v1_writes.get_setting", return_value="sgdb_key_123"),
            patch("saves.api_v1.get_setting", return_value="sgdb_key_123"),
            patch("saves.api_v1_writes.fetch_cover_for_game", side_effect=fake_fetch_cover),
            patch("saves.api_v1_writes.fetch_banner_for_game", side_effect=fake_fetch_banner),
        ):
            r_cov = self.client.post(
                f"/api/v1/games/{self.game.pk}/fetch-cover/",
                data=json.dumps({"force": True}),
                content_type="application/json",
                **self._auth(self.wr_token),
            )
            self.assertEqual(r_cov.status_code, 200)
            self.assertTrue(r_cov.json()["updated"])
            self.assertTrue(r_cov.json()["has_media"])

            r_ban = self.client.post(
                f"/api/v1/games/{self.game.pk}/fetch-banner/",
                data=json.dumps({"force": True}),
                content_type="application/json",
                **self._auth(self.wr_token),
            )
            self.assertEqual(r_ban.status_code, 200)
            self.assertTrue(r_ban.json()["updated"])
            self.assertTrue(r_ban.json()["has_media"])

            detail = self.client.get(f"/api/v1/games/{self.game.pk}/", **self._auth(self.ro_token))
            self.assertEqual(detail.status_code, 200)
            g = detail.json()["game"]
            self.assertTrue(g["has_cover"])
            self.assertTrue(g["has_banner"])
            self.assertTrue(g["cover_checked"])
            self.assertTrue(g["banner_checked"])
            self.assertTrue(g["steamgriddb_configured"])

    def test_sgdb_proxy_endpoints_auth_and_domain_filtering(self):
        # Sem auth -> 401
        self.assertEqual(self.client.get("/api/v1/sgdb/search/?q=test").status_code, 401)
        self.assertEqual(self.client.get("/api/v1/sgdb/assets/123/").status_code, 401)

        # Sem chave configurada -> configured: False (200)
        with patch("saves.api_v1.get_setting", return_value=""):
            r = self.client.get("/api/v1/sgdb/search/?q=sample", **self._auth(self.ro_token))
            self.assertEqual(r.status_code, 200)
            self.assertFalse(r.json()["configured"])
            self.assertEqual(r.json()["results"], [])

            ra = self.client.get("/api/v1/sgdb/assets/42/", **self._auth(self.ro_token))
            self.assertEqual(ra.status_code, 200)
            self.assertFalse(ra.json()["configured"])

        # Com chave mockada -> retorna candidatos válidos e descarta host externo não permitido
        def fake_sgdb_get(url, *, headers, params=None):
            if "search/autocomplete" in url:
                return {"data": [{"id": 99, "name": "Sample Game", "verified": True}]}
            if "icons/game/99" in url:
                return {
                    "data": [
                        {"url": "https://cdn2.steamgriddb.com/icon/ok.ico", "thumb": "https://cdn2.steamgriddb.com/icon/ok.ico"},
                        {"url": "https://evil.example.com/bad.ico", "thumb": "https://evil.example.com/bad.ico"},
                    ]
                }
            return {"data": [{"url": "https://cdn2.steamgriddb.com/grid/ok.png", "thumb": "https://cdn2.steamgriddb.com/thumb/ok.png"}]}

        with (
            patch("saves.api_v1.get_setting", return_value="sgdb-secret"),
            patch("saves.services.covers._sgdb_get_json", side_effect=fake_sgdb_get),
        ):
            rs = self.client.get("/api/v1/sgdb/search/?q=Sample", **self._auth(self.ro_token))
            self.assertEqual(rs.status_code, 200)
            self.assertTrue(rs.json()["configured"])
            self.assertEqual(rs.json()["results"][0]["id"], 99)

            ra = self.client.get("/api/v1/sgdb/assets/99/", **self._auth(self.ro_token))
            self.assertEqual(ra.status_code, 200)
            icons = ra.json()["icons"]
            self.assertEqual(len(icons), 1)
            self.assertEqual(icons[0]["url"], "https://cdn2.steamgriddb.com/icon/ok.ico")
            self.assertNotIn("sgdb-secret", ra.content.decode("utf-8"))

    def test_restore_pc_zip_creates_newer_timestamped_archive(self):
        import re
        from datetime import datetime

        mega_dir = self.saves_root / "pc" / "Megabonk"
        mega_dir.mkdir(parents=True, exist_ok=True)
        import io
        import zipfile

        def _make_zip_bytes(label: str) -> bytes:
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as zf:
                zf.writestr("save.dat", label)
            return buf.getvalue()

        old_bytes = _make_zip_bytes("OLD-MEGABONK-SAVE")
        new_bytes = _make_zip_bytes("NEW-MEGABONK-SAVE")
        old_rel = "pc/Megabonk/Megabonk_19-12-2026_01-49-32.zip"
        new_rel = "pc/Megabonk/Megabonk_20-12-2026_23-59-59.zip"
        (self.saves_root / old_rel).write_bytes(old_bytes)
        (self.saves_root / new_rel).write_bytes(new_bytes)

        game_pc = Game.objects.create(name="Megabonk", canonical_key="megabonk", platform="PC")
        old_ver = SaveVersion.objects.create(
            game=game_pc,
            device=self.device,
            relative_path=old_rel,
            sha256=hashlib.sha256(old_bytes).hexdigest(),
            size=len(old_bytes),
            modified_at=timezone.now(),
            kind=SaveVersion.Kind.PC,
            integrity_status=SaveVersion.IntegrityStatus.OK,
        )
        SaveVersion.objects.create(
            game=game_pc,
            device=self.device,
            relative_path=new_rel,
            sha256=hashlib.sha256(new_bytes).hexdigest(),
            size=len(new_bytes),
            modified_at=timezone.now(),
            kind=SaveVersion.Kind.PC,
            integrity_status=SaveVersion.IntegrityStatus.OK,
        )

        with override_settings(
            ALLOW_RESTORE=True,
            SAVES_ROOT=self.saves_root,
            ARCHIVE_DIR=self.archive_dir,
        ):
            resp = self.client.post(
                f"/api/v1/versions/{old_ver.pk}/restore/",
                data=json.dumps({"confirm_text": "CONFIRMAR"}),
                content_type="application/json",
                **self._auth(self.wr_token),
            )
        self.assertEqual(resp.status_code, 200)
        restored_path = resp.json()["restored_path"]
        self.assertTrue(restored_path.startswith("pc/Megabonk/Megabonk_"))
        self.assertNotEqual(restored_path, old_rel)
        self.assertNotEqual(restored_path, new_rel)
        m = re.fullmatch(r"pc/Megabonk/Megabonk_(\d{2}-\d{2}-\d{4}_\d{2}-\d{2}-\d{2})(?:-\d+)?\.zip", restored_path)
        self.assertIsNotNone(m)
        restored_dt = datetime.strptime(m.group(1), "%d-%m-%Y_%H-%M-%S")
        newer_dt = datetime.strptime("20-12-2026_23-59-59", "%d-%m-%Y_%H-%M-%S")
        self.assertGreater(restored_dt, newer_dt)
        self.assertEqual((self.saves_root / restored_path).read_bytes(), old_bytes)

    def test_delete_version_auth_confirmation_and_allow_restore(self):
        # readonly forbidden
        resp = self.client.post(
            f"/api/v1/versions/{self.ver_a.pk}/delete/",
            data=json.dumps({"confirm_text": "CONFIRMAR"}),
            content_type="application/json",
            **self._auth(self.ro_token),
        )
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(resp.json()["error"], "insufficient_scope")

        # missing CONFIRMAR -> 400
        resp = self.client.post(
            f"/api/v1/versions/{self.ver_a.pk}/delete/",
            data=json.dumps({"confirm_text": "nao"}),
            content_type="application/json",
            **self._auth(self.wr_token),
        )
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.json()["error"], "confirmation_required")

        # game delete also requires CONFIRMAR
        resp = self.client.post(
            f"/api/v1/games/{self.game.pk}/delete/",
            data=json.dumps({}),
            content_type="application/json",
            **self._auth(self.wr_token),
        )
        self.assertEqual(resp.status_code, 400)

        # ALLOW_RESTORE=False -> 403
        with override_settings(ALLOW_RESTORE=False):
            resp = self.client.post(
                f"/api/v1/versions/{self.ver_a.pk}/delete/",
                data=json.dumps({"confirm_text": "CONFIRMAR"}),
                content_type="application/json",
                **self._auth(self.wr_token),
            )
            self.assertEqual(resp.status_code, 403)
            self.assertEqual(resp.json()["error"], "restore_disabled")

    def test_delete_old_version_preserves_active_and_shared_snapshot(self):
        from saves.models import AuditEvent

        # Shared snapshot blob referenced by another version of another game
        shared_sha = self.ver_b.sha256
        shared_rel = self.ver_b.archived_path
        other_game = Game.objects.create(
            name="Other Game",
            canonical_key="other game",
            platform="snes",
        )
        SaveVersion.objects.create(
            game=other_game,
            device=self.device,
            relative_path="retroarch/saves/Other Game.srm",
            sha256=shared_sha,
            size=len(self.save_bytes_b),
            modified_at=timezone.now(),
            kind=SaveVersion.Kind.SRM,
            archived_path=shared_rel,
        )

        resp = self.client.post(
            f"/api/v1/versions/{self.ver_b.pk}/delete/",
            data=json.dumps({"confirm_text": "CONFIRMAR"}),
            content_type="application/json",
            **self._auth(self.wr_token),
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["ok"])
        self.assertFalse(data["game_deleted"])
        self.assertEqual(data["deleted_active_files"], [])
        self.assertEqual(data["deleted_snapshots"], 0)
        # Active file for ver_a untouched, shared snapshot untouched
        self.assertTrue(self.save_path.is_file())
        self.assertTrue((self.archive_dir / shared_rel).is_file())
        # Conflict had only 2 versions; removing 1 drops orphan conflict
        self.assertFalse(Conflict.objects.filter(pk=self.conflict.pk).exists())
        self.assertTrue(
            AuditEvent.objects.filter(action=AuditEvent.Action.SAVE_DELETE).exists()
        )

    def test_delete_active_version_cleans_file_sidecar_manifest_and_tracked(self):
        from saves.models import TrackedFile

        # Prepare RetroArch manifest + state + png sidecar
        manifest_path = self.saves_root / "retroarch" / "manifest.server"
        manifest_path.write_text(
            json.dumps(
                [
                    {"path": "saves/Chrono Trigger.srm", "hash": "aaa"},
                    {"path": "states/Chrono Trigger.state1", "hash": "bbb"},
                    {"path": "saves/Keep Me.srm", "hash": "ccc"},
                ]
            ),
            encoding="utf-8",
        )
        state_path = self.saves_root / "retroarch" / "states" / "Chrono Trigger.state1"
        state_path.parent.mkdir(parents=True, exist_ok=True)
        state_bytes = b"STATE_PAYLOAD_" * 10
        state_path.write_bytes(state_bytes)
        png_sidecar = Path(f"{state_path}.png")
        png_sidecar.write_bytes(b"\x89PNGsidecar")
        state_sha = hashlib.sha256(state_bytes).hexdigest()
        snap_state = self.archive_dir / state_sha[:2] / state_sha
        snap_state.parent.mkdir(parents=True, exist_ok=True)
        snap_state.write_bytes(state_bytes)

        state_ver = SaveVersion.objects.create(
            game=self.game,
            device=self.device,
            relative_path="retroarch/states/Chrono Trigger.state1",
            sha256=state_sha,
            size=len(state_bytes),
            modified_at=timezone.now(),
            kind=SaveVersion.Kind.STATE,
            archived_path=f"{state_sha[:2]}/{state_sha}",
        )
        TrackedFile.objects.create(
            relative_path="retroarch/states/Chrono Trigger.state1",
            size=len(state_bytes),
            mtime_ns=123,
            last_sha256=state_sha,
        )

        resp = self.client.post(
            f"/api/v1/versions/{state_ver.pk}/delete/",
            data=json.dumps({"confirm_text": "CONFIRMAR"}),
            content_type="application/json",
            **self._auth(self.wr_token),
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["manifest_updated"])
        self.assertEqual(data["deleted_snapshots"], 1)
        self.assertFalse(state_path.exists())
        self.assertFalse(png_sidecar.exists())
        self.assertFalse(snap_state.exists())
        self.assertFalse(
            TrackedFile.objects.filter(
                relative_path="retroarch/states/Chrono Trigger.state1"
            ).exists()
        )
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        paths = [entry["path"] for entry in manifest]
        self.assertNotIn("states/Chrono Trigger.state1", paths)
        self.assertIn("saves/Keep Me.srm", paths)

    def test_delete_last_pc_version_and_delete_game_write_tombstone_and_prevent_rescan(self):
        from saves.services.scanner import scan_saves

        pc_dir = self.saves_root / "pc" / "Hades"
        pc_dir.mkdir(parents=True, exist_ok=True)
        zip_path = pc_dir / "Hades_20-12-2026_12-00-00.zip"
        zip_bytes = b"PK\x03\x04HADES_SAVE_DATA"
        zip_path.write_bytes(zip_bytes)
        zip_sha = hashlib.sha256(zip_bytes).hexdigest()
        snap_path = self.archive_dir / zip_sha[:2] / zip_sha
        snap_path.parent.mkdir(parents=True, exist_ok=True)
        snap_path.write_bytes(zip_bytes)

        cdir = self.saves_root / "pc" / ".memcard-conflicts"
        cdir.mkdir(parents=True, exist_ok=True)
        (cdir / "hades.json").write_text('{"game":"Hades"}', encoding="utf-8")

        game_pc = Game.objects.create(name="Hades", canonical_key="hades", platform="PC")
        ver_pc = SaveVersion.objects.create(
            game=game_pc,
            device=self.device,
            relative_path="pc/Hades/Hades_20-12-2026_12-00-00.zip",
            sha256=zip_sha,
            size=len(zip_bytes),
            modified_at=timezone.now(),
            kind=SaveVersion.Kind.PC,
            archived_path=f"{zip_sha[:2]}/{zip_sha}",
        )

        # Deleting the only version removes game + writes tombstone + clears conflict descriptor
        resp = self.client.post(
            f"/api/v1/versions/{ver_pc.pk}/delete/",
            data=json.dumps({"confirm_text": "CONFIRMAR"}),
            content_type="application/json",
            **self._auth(self.wr_token),
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["game_deleted"])
        self.assertTrue(data["tombstone_written"])
        self.assertFalse(Game.objects.filter(pk=game_pc.pk).exists())
        self.assertFalse(zip_path.exists())
        self.assertFalse(snap_path.exists())
        self.assertFalse((cdir / "hades.json").exists())
        tombstone_file = self.saves_root / "pc" / ".memcard-deleted" / "hades.json"
        self.assertTrue(tombstone_file.is_file())
        tb = json.loads(tombstone_file.read_text(encoding="utf-8"))
        self.assertEqual(tb["scope"], "game")

        # Full game delete on Chrono Trigger removes everything + rescan does not recreate
        media_root = Path(self.tmpdir.name) / "media_del"
        with override_settings(MEDIA_ROOT=media_root):
            self.game.cover.save(
                "ct_cov.png",
                SimpleUploadedFile("ct_cov.png", b"\x89PNG\r\n\x1a\n", content_type="image/png"),
            )
            cover_path = Path(self.game.cover.path)
            self.assertTrue(cover_path.is_file())
            resp = self.client.post(
                f"/api/v1/games/{self.game.pk}/delete/",
                data=json.dumps({"confirm_text": "CONFIRMAR"}),
                content_type="application/json",
                **self._auth(self.wr_token),
            )
            self.assertEqual(resp.status_code, 200)
            self.assertTrue(resp.json()["game_deleted"])
            self.assertFalse(Game.objects.filter(pk=self.game.pk).exists())
            self.assertFalse(self.save_path.exists())
            self.assertFalse(cover_path.exists())

        with override_settings(SAVES_ROOT=self.saves_root, SNAPSHOT_ARCHIVE_DIR=self.archive_dir):
            scan_saves(wait_for_lock=True)
        self.assertFalse(Game.objects.filter(name="Hades").exists())
        self.assertFalse(Game.objects.filter(name="Chrono Trigger").exists())

    def test_api_v1_requires_totp_for_2fa_session(self):
        from django.contrib.auth import get_user_model

        User = get_user_model()
        u = User.objects.create_user(username="totp_user", password="pw")
        UserAccessProfile.objects.update_or_create(
            user=u, defaults={"role": UserAccessProfile.Role.ADMIN, "totp_enabled": True}
        )
        c = Client()
        c.force_login(u)
        self.assertEqual(c.get("/api/v1/games/").status_code, 401)
        resp_post = c.post(
            f"/api/v1/games/{self.game.pk}/favorite/",
            data=json.dumps({"is_favorite": True}),
            content_type="application/json",
        )
        self.assertEqual(resp_post.status_code, 401)
        self.assertEqual(resp_post.json().get("error"), "totp_required")

    def test_api_v1_games_index_and_parse_bool(self):
        resp = self.client.get("/api/v1/games/index/", **self._auth(self.ro_token))
        self.assertEqual(resp.status_code, 200)
        payload = resp.json()
        self.assertTrue(payload["ok"])
        self.assertGreaterEqual(payload["total"], 1)
        self.assertTrue(any(g["id"] == self.game.pk for g in payload["games"]))

        # String "false" must NOT evaluate to True
        self.game.is_favorite = True
        self.game.save(update_fields=["is_favorite"])
        fav_resp = self.client.post(
            f"/api/v1/games/{self.game.pk}/favorite/",
            data=json.dumps({"is_favorite": "false"}),
            content_type="application/json",
            **self._auth(self.wr_token),
        )
        self.assertEqual(fav_resp.status_code, 200)
        self.assertFalse(fav_resp.json()["is_favorite"])

    def test_device_pairing_webdav_rejects_readonly_session(self):
        from django.contrib.auth import get_user_model

        User = get_user_model()
        ro_u = User.objects.create_user(username="ro_pair", password="pw")
        UserAccessProfile.objects.update_or_create(
            user=ro_u, defaults={"role": UserAccessProfile.Role.READONLY}
        )
        c = Client(enforce_csrf_checks=True)
        c.force_login(ro_u)
        resp = c.post("/api/v1/device-pairings/webdav/")
        self.assertEqual(resp.status_code, 403)

    def test_read_blob_bytes_zst_without_zstandard_raises(self):
        from unittest.mock import patch

        from saves.services import archive

        zst_file = Path(self.tmpdir.name) / "sample.zst"
        zst_file.write_bytes(b"\x28\xb5\x2f\xfdFAKE")
        with patch.object(archive, "_zstd", None):
            with self.assertRaises(RuntimeError):
                archive.read_blob_bytes(zst_file)

