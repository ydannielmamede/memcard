from __future__ import annotations

import hashlib
import json
import tempfile
from pathlib import Path
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, TestCase, override_settings

from saves.models import (
    ApiToken,
    Conflict,
    Device,
    DevicePairing,
    Game,
    SaveVersion,
    UserAccessProfile,
)
from saves.services import app_releases
from saves.services.audit import create_api_token
from saves.services.parser import parse_save_path
from saves.services.qr_svg import build_qr_matrix, render_qr_svg


class AndroidBackendStage0Tests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = Client(enforce_csrf_checks=True)
        self.user = get_user_model().objects.create_user(
            username="android-admin", password="secret-pass"
        )
        UserAccessProfile.objects.create(
            user=self.user, role=UserAccessProfile.Role.ADMIN
        )

    def test_parse_android_bucket_zip_and_exclusions(self):
        parsed = parse_save_path("android/Hollow Knight/Android - pixel8 - 20261228T180000Z.zip")
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.platform, "Android")
        self.assertEqual(parsed.core, "Android")
        self.assertEqual(parsed.kind, SaveVersion.Kind.ANDROID)
        self.assertEqual(parsed.device_hint, "android")
        self.assertEqual(parsed.game_name, "Hollow Knight")

        self.assertIsNone(parse_save_path("android/Hollow Knight/loose.sav"))
        self.assertIsNone(parse_save_path("android/Hollow Knight/.memcard-conflicts/foo.zip"))

    def test_conflict_policy_accepts_prefer_android(self):
        game = Game.objects.create(
            name="Stardew Valley",
            canonical_key="stardew-valley",
            platform="Android",
        )
        _tok, raw = create_api_token(
            name="Android: Pixel 8",
            scopes=("readonly", "write"),
            created_by=self.user,
        )
        resp = self.client.post(
            f"/api/v1/games/{game.pk}/conflict-policy/",
            data=json.dumps({"conflict_policy": "prefer_android"}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {raw}",
            HTTP_HOST="localhost",
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        game.refresh_from_db()
        self.assertEqual(game.conflict_policy, "prefer_android")
        self.assertIn("android_conflict", dict(Conflict.Reason.choices))

    def test_android_qr_deep_link_and_claim_flow(self):
        self.client.force_login(self.user)
        connect_page = self.client.get("/connect/", HTTP_HOST="localhost")
        self.assertEqual(connect_page.status_code, 200)
        csrf = connect_page.cookies["csrftoken"].value

        dl_resp = self.client.post(
            "/connect/desktop-deep-link/",
            data=json.dumps({"kind": "android"}),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=csrf,
            HTTP_HOST="localhost",
        )
        self.assertEqual(dl_resp.status_code, 201, dl_resp.content)
        dl = dl_resp.json()
        self.assertEqual(dl["kind"], DevicePairing.Kind.ANDROID)
        self.assertTrue(dl["deep_link"].startswith("memcard://pair?"))
        self.assertIn("<svg", dl["qr_svg"])
        self.assertIn("</svg>", dl["qr_svg"])

        claim_resp = self.client.post(
            "/api/v1/device-pairings/claim/",
            data=json.dumps({"code": dl["code"], "device_name": "Pixel 8"}),
            content_type="application/json",
            HTTP_HOST="localhost",
        )
        self.assertEqual(claim_resp.status_code, 200, claim_resp.content)
        claimed = claim_resp.json()
        self.assertEqual(claimed["kind"], DevicePairing.Kind.ANDROID)
        self.assertEqual(claimed["device"]["name"], "Pixel 8")
        token_obj = ApiToken.objects.get(device_id=claimed["device"]["id"])
        self.assertTrue(token_obj.name.startswith("Android:"))
        device = Device.objects.get(pk=claimed["device"]["id"])
        self.assertIn("Android", device.notes)

    def test_android_presets_endpoint_etag_and_304(self):
        unauth = self.client.get("/api/v1/presets/android/", HTTP_HOST="localhost")
        self.assertEqual(unauth.status_code, 401)

        _tok, raw = create_api_token(
            name="Android: Test",
            scopes=("readonly",),
            created_by=self.user,
        )
        first = self.client.get(
            "/api/v1/presets/android/",
            HTTP_AUTHORIZATION=f"Bearer {raw}",
            HTTP_HOST="localhost",
        )
        self.assertEqual(first.status_code, 200)
        etag = first["ETag"]
        self.assertTrue(etag.startswith('"') and etag.endswith('"'))
        data = first.json()
        self.assertEqual(data["schema_version"], 1)
        self.assertGreaterEqual(len(data["presets"]), 15)

        second = self.client.get(
            "/api/v1/presets/android/",
            HTTP_AUTHORIZATION=f"Bearer {raw}",
            HTTP_IF_NONE_MATCH=etag,
            HTTP_HOST="localhost",
        )
        self.assertEqual(second.status_code, 304)
        self.assertEqual(second["ETag"], etag)

    def test_app_releases_android_local_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            apk = tmp_path / "memcard-android-1.0.0.apk"
            apk.write_bytes(b"fake-apk-bytes")
            sha = hashlib.sha256(b"fake-apk-bytes").hexdigest()
            (tmp_path / "SHA256SUMS").write_text(f"{sha}  {apk.name}\n", encoding="utf-8")

            with (
                mock.patch.object(app_releases, "_releases_dir", return_value=tmp_path / "empty"),
                mock.patch.object(app_releases, "_repo_android_releases_dir", return_value=tmp_path),
                mock.patch.object(app_releases, "_fetch_github_latest_release", return_value=None),
            ):
                releases = app_releases.get_app_releases(force_refresh=True)
                mobile = releases["mobile_apk"]
                self.assertTrue(mobile["available"])
                self.assertEqual(mobile["source"], "local")
                self.assertEqual(mobile["version"], "1.0.0")
                self.assertEqual(mobile["sha256"], sha)

    def test_qr_svg_generator_matrix_and_svg(self):
        uri = "memcard://pair?server=http%3A%2F%2F192.168.0.10%3A8000&code=ABCD2345"
        mat = build_qr_matrix(uri)
        self.assertEqual(len(mat), len(mat[0]))
        self.assertGreaterEqual(len(mat), 25)
        svg = render_qr_svg(uri)
        self.assertIn('role="img"', svg)
        self.assertIn('fill="#0b0c0e"', svg)

    @override_settings(
        PANEL_PUBLIC_URL="",
        ALLOWED_HOSTS=[
            "localhost",
            "127.0.0.1",
            "saves.seu-dominio.com",
            "192.168.0.52",
            "testserver",
        ],
        PANEL_PORT="8000",
    )
    def test_android_qr_resolves_non_loopback_host_from_allowed_hosts(self):
        self.client.force_login(self.user)
        page = self.client.get("/connect/", HTTP_HOST="127.0.0.1:8000")
        self.assertEqual(page.status_code, 200)
        csrf = page.cookies["csrftoken"].value

        dl_resp = self.client.post(
            "/connect/desktop-deep-link/",
            data=json.dumps({"kind": "android"}),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=csrf,
            HTTP_HOST="127.0.0.1:8000",
        )
        self.assertEqual(dl_resp.status_code, 201, dl_resp.content)
        dl = dl_resp.json()
        self.assertEqual(dl["server"], "http://192.168.0.52:8000")
        self.assertIn("192.168.0.52%3A8000", dl["deep_link"])
        self.assertNotIn("127.0.0.1", dl["deep_link"])
        self.assertNotIn("seu-dominio", dl["deep_link"])

    @override_settings(
        PANEL_PUBLIC_URL="https://saves.myhome.net",
        ALLOWED_HOSTS=[
            "localhost",
            "127.0.0.1",
            "192.168.0.52",
            "saves.myhome.net",
            "testserver",
        ],
    )
    def test_android_qr_prefers_panel_public_url_and_accepts_validated_server_override(self):
        self.client.force_login(self.user)
        page = self.client.get("/connect/", HTTP_HOST="127.0.0.1:8000")
        csrf = page.cookies["csrftoken"].value

        pub_resp = self.client.post(
            "/connect/desktop-deep-link/",
            data=json.dumps({"kind": "android"}),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=csrf,
            HTTP_HOST="127.0.0.1:8000",
        )
        self.assertEqual(pub_resp.status_code, 201, pub_resp.content)
        self.assertEqual(pub_resp.json()["server"], "https://saves.myhome.net")

        override_resp = self.client.post(
            "/connect/desktop-deep-link/",
            data=json.dumps({"kind": "android", "server_url": "http://192.168.0.52:8000/"}),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=csrf,
            HTTP_HOST="127.0.0.1:8000",
        )
        self.assertEqual(override_resp.status_code, 201, override_resp.content)
        self.assertEqual(override_resp.json()["server"], "http://192.168.0.52:8000")

        evil_resp = self.client.post(
            "/connect/desktop-deep-link/",
            data=json.dumps({"kind": "android", "server_url": "https://evil.invalid"}),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=csrf,
            HTTP_HOST="127.0.0.1:8000",
        )
        self.assertEqual(evil_resp.status_code, 400, evil_resp.content)
        self.assertEqual(evil_resp.json()["error"], "invalid_server_url")

    @override_settings(
        WEBDAV_PASS="secret-dav",
        WEBDAV_USER="memcard",
        WEBDAV_PUBLIC_URL="http://127.0.0.1:8083",
        ALLOWED_HOSTS=["localhost", "192.168.0.52"],
    )
    def test_webdav_pairing_rewrites_loopback_public_url_for_lan_client(self):
        device = Device.objects.create(name="Pixel LAN", notes="MemCard Android (pareado)")
        _tok, raw = create_api_token(
            name="Android: Pixel LAN",
            scopes=("readonly", "scan", "write", "agent"),
            created_by=self.user,
            device=device,
        )
        with tempfile.TemporaryDirectory() as tmp:
            ht_path = Path(tmp) / "webdav.htpasswd"
            with override_settings(WEBDAV_HTPASSWD_FILE=ht_path):
                resp = self.client.post(
                    "/api/v1/device-pairings/webdav/",
                    HTTP_AUTHORIZATION=f"Bearer {raw}",
                    HTTP_HOST="192.168.0.52:8000",
                )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()["webdav"]["base_url"], "http://192.168.0.52:8083")

    def test_device_pairing_claim_accepts_spaces_and_hyphens(self):
        self.client.force_login(self.user)
        page = self.client.get("/connect/", HTTP_HOST="localhost")
        csrf = page.cookies["csrftoken"].value

        dl1 = self.client.post(
            "/connect/desktop-deep-link/",
            data=json.dumps({"kind": "android"}),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=csrf,
            HTTP_HOST="localhost",
        ).json()
        dl2 = self.client.post(
            "/connect/desktop-deep-link/",
            data=json.dumps({"kind": "android"}),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=csrf,
            HTTP_HOST="localhost",
        ).json()

        c1 = f"{dl1['code'][:4]} {dl1['code'][4:]}"
        c2 = f"{dl2['code'][:4].lower()}-{dl2['code'][4:].lower()}"

        r1 = self.client.post(
            "/api/v1/device-pairings/claim/",
            data=json.dumps({"code": c1, "device_name": "Phone Space"}),
            content_type="application/json",
            HTTP_HOST="localhost",
        )
        self.assertEqual(r1.status_code, 200, r1.content)
        self.assertTrue(r1.json()["ok"])

        r2 = self.client.post(
            "/api/v1/device-pairings/claim/",
            data=json.dumps({"code": c2, "device_name": "Phone Hyphen"}),
            content_type="application/json",
            HTTP_HOST="localhost",
        )
        self.assertEqual(r2.status_code, 200, r2.content)
        self.assertTrue(r2.json()["ok"])

    def test_api_v1_releases_and_download(self):
        unauth = self.client.get("/api/v1/releases/", HTTP_HOST="localhost")
        self.assertEqual(unauth.status_code, 401)

        unauth_dl = self.client.get(
            "/api/v1/releases/mobile-apk/download/", HTTP_HOST="localhost"
        )
        self.assertEqual(unauth_dl.status_code, 401)

        _tok, raw = create_api_token(
            name="Android: Updater",
            scopes=("readonly",),
            created_by=self.user,
        )

        invalid = self.client.get(
            "/api/v1/releases/unknown/download/",
            HTTP_AUTHORIZATION=f"Bearer {raw}",
            HTTP_HOST="localhost",
        )
        self.assertEqual(invalid.status_code, 404)
        self.assertEqual(invalid.json()["error"], "invalid_platform")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            apk_bytes = b"PK\x03\x04fake-android-release-1.1.0"
            apk = tmp_path / "memcard-android-1.1.0.apk"
            apk.write_bytes(apk_bytes)
            sha = hashlib.sha256(apk_bytes).hexdigest()
            (tmp_path / "SHA256SUMS").write_text(f"{sha}  {apk.name}\n", encoding="utf-8")

            with (
                mock.patch.object(app_releases, "_releases_dir", return_value=tmp_path / "empty"),
                mock.patch.object(app_releases, "_repo_android_releases_dir", return_value=tmp_path),
                mock.patch.object(app_releases, "_fetch_github_latest_release", return_value=None),
            ):
                resp = self.client.get(
                    "/api/v1/releases/?refresh=1",
                    HTTP_AUTHORIZATION=f"Bearer {raw}",
                    HTTP_HOST="localhost",
                )
                self.assertEqual(resp.status_code, 200, resp.content)
                data = resp.json()
                self.assertTrue(data["ok"])
                mobile = data["mobile_apk"]
                self.assertTrue(mobile["available"])
                self.assertEqual(mobile["version"], "1.1.0")
                self.assertEqual(mobile["sha256"], sha)
                self.assertEqual(
                    mobile["api_download_url"],
                    "/api/v1/releases/mobile-apk/download/",
                )

                dl_resp = self.client.get(
                    "/api/v1/releases/mobile-apk/download/",
                    HTTP_AUTHORIZATION=f"Bearer {raw}",
                    HTTP_HOST="localhost",
                )
                self.assertEqual(dl_resp.status_code, 200)
                self.assertEqual(dl_resp["X-MemCard-SHA256"], sha)
                self.assertEqual(b"".join(dl_resp.streaming_content), apk_bytes)

    def test_api_v1_games_index_includes_media_flags(self):
        Game.objects.create(
            name="Zelda Test",
            canonical_key="zelda-test",
            platform="Android",
        )
        _tok, raw = create_api_token(
            name="Android: Media Flags",
            scopes=("readonly",),
            created_by=self.user,
        )
        resp = self.client.get(
            "/api/v1/games/index/",
            HTTP_AUTHORIZATION=f"Bearer {raw}",
            HTTP_HOST="localhost",
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        games = resp.json()["games"]
        self.assertEqual(len(games), 1)
        self.assertIn("has_cover", games[0])
        self.assertIn("has_banner", games[0])
        self.assertFalse(games[0]["has_cover"])
        self.assertFalse(games[0]["has_banner"])
