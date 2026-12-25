from __future__ import annotations

import json
import tempfile
from datetime import timedelta
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from saves.models import ApiToken, AuditEvent, Device, DevicePairing, UserAccessProfile
from saves.services.audit import create_api_token, hash_api_token
from saves.services.htpasswd import list_htpasswd_users, upsert_htpasswd_user


class DevicePairingTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = Client(enforce_csrf_checks=True)
        self.user = get_user_model().objects.create_user(
            username="pair-user", password="secret-pass"
        )
        UserAccessProfile.objects.create(
            user=self.user, role=UserAccessProfile.Role.ADMIN
        )

    def start(self, device_name: str = "Desktop Casa", kind: str = "desktop"):
        response = self.client.post(
            "/api/v1/device-pairings/",
            data=json.dumps({"device_name": device_name, "kind": kind}),
            content_type="application/json",
            HTTP_HOST="localhost",
        )
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()

    def _get_csrf(self, url: str) -> str:
        page = self.client.get(url, HTTP_HOST="localhost")
        self.assertEqual(page.status_code, 200)
        return page.cookies["csrftoken"].value

    def test_desktop_pairing_issues_scoped_token_once_and_links_device(self):
        data = self.start(device_name="Meu Linux", kind="desktop")
        pair = DevicePairing.objects.get()
        self.assertEqual(pair.kind, "desktop")
        self.assertLessEqual(pair.expires_at - pair.created_at, timedelta(minutes=5))
        self.assertNotIn(data["polling_secret"], data["approval_url"])
        self.assertEqual(data["device_name"], "Meu Linux")

        # Unauthenticated page redirects to login
        anon_page = self.client.get(data["approval_url"], HTTP_HOST="localhost")
        self.assertEqual(anon_page.status_code, 302)

        # Pending before approval
        pending = self.client.get(
            "/api/v1/device-pairings/poll/",
            HTTP_AUTHORIZATION="Pairing " + data["polling_secret"],
            HTTP_HOST="localhost",
        )
        self.assertEqual(pending.status_code, 202)

        self.client.force_login(self.user)
        page = self.client.get(data["approval_url"], HTTP_HOST="localhost")
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Meu Linux")
        csrf = page.cookies["csrftoken"].value

        # Missing or mismatched device name confirmation fails without approving
        bad_confirm = self.client.post(
            "/api/v1/device-pairings/approve/",
            data=json.dumps({"code": data["code"], "confirm_device_name": "Outro PC"}),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=csrf,
            HTTP_HOST="localhost",
        )
        self.assertEqual(bad_confirm.status_code, 400)
        self.assertEqual(bad_confirm.json()["error"], "device_name_confirmation_required")

        # Correct approval succeeds
        approved = self.client.post(
            "/api/v1/device-pairings/approve/",
            data=json.dumps({"code": data["code"], "confirm_device_name": "Meu Linux"}),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=csrf,
            HTTP_HOST="localhost",
        )
        self.assertEqual(approved.status_code, 200)

        # First poll delivers individual token once (no admin scope)
        first = self.client.get(
            "/api/v1/device-pairings/poll/",
            HTTP_AUTHORIZATION="Pairing " + data["polling_secret"],
            HTTP_HOST="localhost",
        )
        self.assertEqual(first.status_code, 200)
        payload = first.json()
        self.assertEqual(payload["status"], "paired")
        self.assertEqual(payload["kind"], "desktop")
        raw_token = payload["api_token"]["token"]
        scopes = payload["api_token"]["scopes"]
        self.assertTrue(raw_token.startswith("mc_"))
        self.assertEqual(set(scopes), {"readonly", "scan", "write", "agent"})
        self.assertNotIn("admin", scopes)

        # Only hash is stored in DB
        token_obj = ApiToken.objects.get(pk=DevicePairing.objects.get().api_token_id)
        self.assertEqual(token_obj.token_hash, hash_api_token(raw_token))
        self.assertNotEqual(token_obj.token_hash, raw_token)
        self.assertEqual(token_obj.device.name, "Meu Linux")

        # Second poll never repeats the secret
        second = self.client.get(
            "/api/v1/device-pairings/poll/",
            HTTP_AUTHORIZATION="Pairing " + data["polling_secret"],
            HTTP_HOST="localhost",
        )
        self.assertEqual(second.status_code, 410)
        self.assertEqual(second.json()["error"], "consumed")

        # Audit recorded
        self.assertTrue(
            AuditEvent.objects.filter(action=AuditEvent.Action.DEVICE_PAIRING).exists()
        )

    @override_settings(
        WEBDAV_PASS="pair-webdav-secret",
        WEBDAV_USER="memcard",
        WEBDAV_PUBLIC_URL="https://sync.example.test/webdav",
    )
    def test_webdav_code_pairing_and_retry_on_unconfigured(self):
        data = self.start(device_name="Deck", kind="webdav")
        self.client.force_login(self.user)
        csrf = self._get_csrf(data["approval_url"])
        resp = self.client.post(
            "/api/v1/device-pairings/approve/",
            data=json.dumps({"code": data["code"], "confirm_device_name": "Deck"}),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=csrf,
            HTTP_HOST="localhost",
        )
        self.assertEqual(resp.status_code, 200)

        with override_settings(WEBDAV_PASS=""):
            not_ready = self.client.get(
                "/api/v1/device-pairings/poll/",
                HTTP_AUTHORIZATION="Pairing " + data["polling_secret"],
                HTTP_HOST="localhost",
            )
            self.assertEqual(not_ready.status_code, 503)

        # Approval was NOT consumed when WebDAV was unavailable
        first = self.client.get(
            "/api/v1/device-pairings/poll/",
            HTTP_AUTHORIZATION="Pairing " + data["polling_secret"],
            HTTP_HOST="localhost",
        )
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json()["webdav"]["base_url"], "https://sync.example.test/webdav")
        self.assertEqual(first.json()["webdav"]["mode"], "shared_fallback")
        self.assertEqual(first.json()["webdav"]["password"], "pair-webdav-secret")

    @override_settings(
        WEBDAV_PASS="fallback-pass",
        WEBDAV_USER="memcard",
        WEBDAV_PUBLIC_URL="https://sync.example.test/webdav",
    )
    def test_authenticated_webdav_pairing_per_device_and_shared_fallback(self):
        device = Device.objects.create(name="Desktop PerDevice", notes="test")
        token_obj, raw_token = create_api_token(
            name="Desktop: Desktop PerDevice",
            scopes=("readonly", "scan", "write", "agent"),
            created_by=self.user,
            device=device,
        )
        with tempfile.TemporaryDirectory() as td:
            ht_path = Path(td) / "webdav.htpasswd"
            # Without htpasswd file -> shared_fallback
            with override_settings(WEBDAV_HTPASSWD_FILE=ht_path):
                resp_fb = self.client.post(
                    "/api/v1/device-pairings/webdav/",
                    HTTP_AUTHORIZATION=f"Bearer {raw_token}",
                    HTTP_HOST="localhost",
                )
                self.assertEqual(resp_fb.status_code, 200)
                self.assertEqual(resp_fb.json()["webdav"]["mode"], "shared_fallback")
                self.assertEqual(resp_fb.json()["webdav"]["password"], "fallback-pass")

                # Retryable: call again with same token succeeds; once htpasswd has active entries -> per_device
                upsert_htpasswd_user("memcard", "fallback-pass", seed_default=False, path=ht_path)
                resp_pd = self.client.post(
                    "/api/v1/device-pairings/webdav/",
                    HTTP_AUTHORIZATION=f"Bearer {raw_token}",
                    HTTP_HOST="localhost",
                )
                self.assertEqual(resp_pd.status_code, 200)
                dav = resp_pd.json()["webdav"]
                self.assertEqual(dav["mode"], "per_device")
                device.refresh_from_db()
                self.assertEqual(device.webdav_username, dav["username"])
                users = [u["username"] for u in list_htpasswd_users(ht_path)]
                self.assertIn(dav["username"], users)

                # Query token must be rejected
                resp_q = self.client.post(
                    f"/api/v1/device-pairings/webdav/?token={raw_token}",
                    HTTP_HOST="localhost",
                )
                self.assertEqual(resp_q.status_code, 401)

                # Revoking device blocks API with token_revoked AND removes htpasswd entry
                admin_obj, admin_token = create_api_token(
                    name="Admin Test",
                    scopes=("admin",),
                    created_by=self.user,
                )
                rev_resp = self.client.post(
                    f"/api/v1/devices/{device.pk}/revoke/",
                    HTTP_AUTHORIZATION=f"Bearer {admin_token}",
                    HTTP_HOST="localhost",
                )
                self.assertEqual(rev_resp.status_code, 200)
                self.assertEqual(rev_resp.json()["tokens_revoked"], 1)
                self.assertTrue(rev_resp.json()["webdav_removed"])

                token_obj.refresh_from_db()
                self.assertFalse(token_obj.is_active)
                blocked = self.client.get(
                    "/api/v1/me/",
                    HTTP_AUTHORIZATION=f"Bearer {raw_token}",
                    HTTP_HOST="localhost",
                )
                self.assertEqual(blocked.status_code, 401)
                self.assertEqual(blocked.json()["error"], "token_revoked")
                self.assertNotIn(
                    dav["username"],
                    [u["username"] for u in list_htpasswd_users(ht_path)],
                )
                self.assertIsNotNone(admin_obj.pk)

    def test_cancel_pairing_and_no_query_secret(self):
        self.assertEqual(
            self.client.get(
                "/api/v1/device-pairings/poll/?token=abc", HTTP_HOST="localhost"
            ).status_code,
            401,
        )
        data = self.start(device_name="CancelMe")
        cancel = self.client.post(
            "/api/v1/device-pairings/cancel/",
            HTTP_AUTHORIZATION="Pairing " + data["polling_secret"],
            HTTP_HOST="localhost",
        )
        self.assertEqual(cancel.status_code, 200)
        polled = self.client.get(
            "/api/v1/device-pairings/poll/",
            HTTP_AUTHORIZATION="Pairing " + data["polling_secret"],
            HTTP_HOST="localhost",
        )
        self.assertEqual(polled.status_code, 410)
        self.assertEqual(polled.json()["error"], "cancelled")

    def test_expired_readonly_totp_and_invalid_code_rejected(self):
        # Expired
        data = self.start(device_name="Exp")
        DevicePairing.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.client.force_login(self.user)
        csrf = self._get_csrf(data["approval_url"])
        response = self.client.post(
            "/api/v1/device-pairings/approve/",
            data=json.dumps({"code": data["code"], "confirm_device_name": "Exp"}),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=csrf,
            HTTP_HOST="localhost",
        )
        self.assertEqual(response.status_code, 400)

        # Invalid code
        bad = self.client.post(
            "/api/v1/device-pairings/approve/",
            data=json.dumps({"code": "BAD", "confirm_device_name": "Exp"}),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=csrf,
            HTTP_HOST="localhost",
        )
        self.assertEqual(bad.status_code, 400)

        # Readonly user rejected
        ro_user = get_user_model().objects.create_user(
            username="ro-user", password="secret"
        )
        UserAccessProfile.objects.create(
            user=ro_user, role=UserAccessProfile.Role.READONLY
        )
        self.client.force_login(ro_user)
        csrf_ro = self._get_csrf(data["approval_url"])
        ro_resp = self.client.post(
            "/api/v1/device-pairings/approve/",
            data=json.dumps({"code": data["code"], "confirm_device_name": "Exp"}),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=csrf_ro,
            HTTP_HOST="localhost",
        )
        self.assertEqual(ro_resp.status_code, 403)

        # TOTP-enabled user without verified 2FA session rejected
        UserAccessProfile.objects.filter(user=self.user).update(totp_enabled=True)
        self.client.force_login(self.user)
        totp_resp = self.client.post(
            "/api/v1/device-pairings/approve/",
            data=json.dumps({"code": "ABCDEFGH", "confirm_device_name": "Exp"}),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=csrf,
            HTTP_HOST="localhost",
        )
        self.assertEqual(totp_resp.status_code, 403)
        self.assertEqual(totp_resp.json()["error"], "totp_required")

    def test_rate_limits_and_host_validation(self):
        # Start rate limit (5/60s)
        for i in range(5):
            r = self.client.post(
                "/api/v1/device-pairings/",
                data=json.dumps({"device_name": f"D{i}"}),
                content_type="application/json",
                HTTP_HOST="localhost",
            )
            self.assertEqual(r.status_code, 201)
        blocked = self.client.post(
            "/api/v1/device-pairings/",
            data=json.dumps({"device_name": "D5"}),
            content_type="application/json",
            HTTP_HOST="localhost",
        )
        self.assertEqual(blocked.status_code, 429)

        # Untrusted origin rejected
        bad_origin = self.client.post(
            "/api/v1/device-pairings/",
            data=json.dumps({"device_name": "Evil"}),
            content_type="application/json",
            HTTP_ORIGIN="https://evil.example",
            HTTP_HOST="localhost",
        )
        self.assertEqual(bad_origin.status_code, 400)
        self.assertEqual(bad_origin.json()["error"], "untrusted_origin")

        # Web revocation via panel view
        cache.clear()
        device = Device.objects.create(name="PanelRevoke", notes="x")
        tok, raw_tok = create_api_token(
            name="Desktop: PanelRevoke",
            scopes=("readonly", "agent"),
            created_by=self.user,
            device=device,
        )
        self.client.force_login(self.user)
        dev_page = self.client.get("/devices/", HTTP_HOST="localhost")
        self.assertEqual(dev_page.status_code, 200)
        self.assertContains(dev_page, tok.prefix)
        csrf = dev_page.cookies["csrftoken"].value
        rev = self.client.post(
            f"/devices/{device.pk}/revoke/",
            HTTP_X_CSRFTOKEN=csrf,
            HTTP_HOST="localhost",
        )
        self.assertEqual(rev.status_code, 302)
        tok.refresh_from_db()
        self.assertFalse(tok.is_active)
        self.assertEqual(
            self.client.get(
                "/api/v1/me/",
                HTTP_AUTHORIZATION=f"Bearer {raw_tok}",
                HTTP_HOST="localhost",
            ).status_code,
            401,
        )
