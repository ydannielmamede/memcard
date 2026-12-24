import json
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from saves.models import DevicePairing


class DevicePairingTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = Client(enforce_csrf_checks=True)
        self.user = get_user_model().objects.create_user(
            username="pair-user", password="secret-pass"
        )

    def start(self):
        response = self.client.post(
            "/api/v1/device-pairings/",
            data=json.dumps({"device_name": "Desktop"}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()

    @override_settings(
        WEBDAV_PASS="pair-webdav-secret",
        WEBDAV_USER="memcard",
        WEBDAV_PUBLIC_URL="https://sync.example.test/webdav",
    )
    def test_approve_and_one_time_poll(self):
        data = self.start()
        pair = DevicePairing.objects.get()
        self.assertLessEqual(pair.expires_at - pair.created_at, timedelta(minutes=5))
        self.assertGreater(pair.expires_at - pair.created_at, timedelta(minutes=4, seconds=59))
        self.assertNotIn(data["polling_secret"], data["approval_url"])
        self.client.force_login(self.user)
        page = self.client.get(data["approval_url"])
        response = self.client.post(
            "/api/v1/device-pairings/approve/",
            data=json.dumps({"code": data["code"]}),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=page.cookies["csrftoken"].value,
        )
        self.assertEqual(response.status_code, 200)
        first = self.client.get(
            "/api/v1/device-pairings/poll/",
            HTTP_AUTHORIZATION="Pairing " + data["polling_secret"],
            HTTP_HOST="localhost",
        )
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json()["webdav"]["base_url"], "https://sync.example.test/webdav")
        self.assertEqual(first.json()["webdav"]["password"], "pair-webdav-secret")
        self.assertEqual(
            self.client.get(
                "/api/v1/device-pairings/poll/",
                HTTP_AUTHORIZATION="Pairing " + data["polling_secret"],
                HTTP_HOST="localhost",
            ).status_code,
            410,
        )

    def test_no_secret_in_query(self):
        self.assertEqual(
            self.client.get("/api/v1/device-pairings/poll/?token=abc").status_code, 401
        )

    def test_expired_code_rejected(self):
        data = self.start()
        DevicePairing.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.client.force_login(self.user)
        page = self.client.get(data["approval_url"])
        response = self.client.post(
            "/api/v1/device-pairings/approve/",
            data=json.dumps({"code": data["code"]}),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=page.cookies["csrftoken"].value,
        )
        self.assertEqual(response.status_code, 400)
