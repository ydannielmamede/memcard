import json
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import CommandError, call_command
from django.test import Client, TestCase, override_settings

from .models import Device, Game, SaveSet, SaveSetChunk, SaveSetConfirmation, SaveSetRevision
from .services.audit import create_api_token
from .services.save_set_publication import BLOCK
from .tests_save_set import entry, manifest


@override_settings(ALLOW_RESTORE=True, RATE_LIMIT_ENABLED=False)
class SaveSetApiTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user("owner")
        self.game = Game.objects.create(name="Game", platform="pc", canonical_key="test")
        self.url = f"/api/v1/games/{self.game.pk}/save-sets/player/main/raw-v1/"
        self.a = self.paired("one")
        self.b = self.paired("two")

    def paired(self, name, scopes=("write",), owner=None):
        _, token = create_api_token(
            name=name,
            scopes=scopes,
            created_by=owner or self.owner,
            device=Device.objects.create(name=name),
        )
        return Client(HTTP_AUTHORIZATION=f"Bearer {token}")

    def send(self, data, payload=b"level", client=None, url=None):
        fields = {"manifest": json.dumps(data)}
        if payload is not None:
            fields["payload"] = SimpleUploadedFile("set.bin", payload)
        return (client or self.a).post(url or self.url, fields)

    def revision(self, receipt):
        return self.url + "revisions/" + receipt["revision"] + "/"

    @override_settings(ALLOW_RESTORE=False)
    def test_upload_respects_server_switch(self):
        self.assertFalse(self.a.get(self.url).json()["uploads_enabled"])
        self.assertEqual(self.send(manifest(entry())).status_code, 403)
        self.assertFalse(SaveSet.objects.exists())

    def test_pause_and_resume_one_binding_without_discarding_history(self):
        key = self.a.get(self.url).json()["set"]
        first = self.send(manifest(entry())).json()["receipt"]
        url = self.revision(first)
        pending = manifest(entry(payload=b"new"), base=first["revision"])
        with self.settings(SAVE_SET_PUBLISH_KEYS=frozenset()):
            self.assertFalse(self.a.get(self.url).json()["uploads_enabled"])
            self.assertEqual(self.send(pending, b"new", self.b).status_code, 403)
            self.assertEqual(self.b.get(self.url).json()["head"]["receipt"], first)
            self.assertEqual(b"".join(self.b.get(url + "payload/").streaming_content), b"level")
            self.assertEqual(SaveSetRevision.objects.count(), 1)
        with self.settings(SAVE_SET_PUBLISH_KEYS={key}):
            other = self.url.replace("/main/", "/secondary/")
            self.assertFalse(self.b.get(other).json()["uploads_enabled"])
            self.assertEqual(self.send(manifest(entry()), url=other).status_code, 403)
            self.assertTrue(self.b.get(self.url).json()["uploads_enabled"])
            accepted = self.send(pending, b"new", self.b).json()["receipt"]
            self.assertTrue(accepted["accepted"])
            self.assertEqual(self.send(pending, b"new", self.b).json()["receipt"], accepted)
            self.assertEqual(SaveSetRevision.objects.count(), 2)
            self.assertEqual(b"".join(self.a.get(url + "payload/").streaming_content), b"level")

    def test_export_only_confirmed_revision_with_two_roots_after_advance(self):
        first = self.send(manifest(entry(), entry("slot.sav", b"i", "meta")), b"ilevel").json()[
            "receipt"
        ]
        with TemporaryDirectory() as tmp:
            args = ("export_save_set", first["set"], first["revision"], tmp)
            with self.assertRaises(CommandError):
                call_command(*args)
            body = {"content_id": first["content_id"]}
            self.b.post(self.revision(first) + "confirm/", body, content_type="application/json")
            second = self.send(
                manifest(
                    entry(payload=b"other"), entry("slot.sav", b"i", "meta"), base=first["revision"]
                ),
                b"iother",
            ).json()["receipt"]
            with self.settings(SAVE_SET_PUBLISH_KEYS=frozenset()):
                out = Path(call_command(*args, stdout=StringIO()))
            self.assertEqual((out / "slots/slot.sav").read_bytes(), b"level")
            self.assertEqual((out / "meta/slot.sav").read_bytes(), b"i")
            self.assertEqual(self.a.get(self.url).json()["head"]["receipt"], second)
            with self.assertRaises(CommandError):
                call_command("export_save_set", "different", first["revision"], tmp)
            self.assertEqual(len(list(Path(tmp).iterdir())), 1)

    def test_export_corrupt_payload_never_completes(self):
        first = self.send(manifest(entry())).json()["receipt"]
        self.b.post(
            self.revision(first) + "confirm/",
            {"content_id": first["content_id"]},
            content_type="application/json",
        )
        with TemporaryDirectory() as tmp:
            for content in (b"other", b"leve", b"level+"):
                SaveSetChunk.objects.filter(revision_id=first["revision"]).update(data=content)
                with self.assertRaises(CommandError):
                    call_command("export_save_set", first["set"], first["revision"], tmp)
                self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_confirm_is_separate_and_only_for_the_bound_device(self):
        self.assertIsNone(self.a.get(self.url).json()["head"])
        receipt = self.send(manifest(entry(), entry("index", b"i", "meta")), b"ilevel").json()[
            "receipt"
        ]
        url = self.revision(receipt)
        self.assertEqual(b"".join(self.b.get(url + "payload/").streaming_content), b"ilevel")
        self.assertFalse(self.a.get(self.url).json()["head"]["confirmed_here"])
        self.assertEqual(
            self.b.post(
                url + "confirm/", {"content_id": "other"}, content_type="application/json"
            ).status_code,
            400,
        )
        body = {"content_id": receipt["content_id"]}
        first = self.b.post(url + "confirm/", body, content_type="application/json")
        self.assertEqual(first.status_code, 200)
        self.assertEqual(
            first.json(),
            self.b.post(url + "confirm/", body, content_type="application/json").json(),
        )
        self.assertNotEqual(first.json()["device"], receipt["device"])
        self.assertTrue(self.b.get(self.url).json()["head"]["confirmed_here"])
        self.assertFalse(self.a.get(self.url).json()["head"]["confirmed_here"])
        self.assertEqual(SaveSetConfirmation.objects.count(), 1)

    def test_lost_receipt_after_third_party_advance_never_rewinds(self):
        first = manifest(entry())
        original = self.send(first).json()
        published = self.send(
            manifest(entry(payload=b"other"), base=original["receipt"]["revision"]),
            b"other",
            self.b,
        ).json()["receipt"]
        self.assertEqual(original, self.send(first).json())
        self.assertEqual(self.a.get(self.url).json()["head"]["receipt"], published)
        changed = first | {"files": [entry(payload=b"new")]}
        self.assertEqual(self.send(changed, b"new").json()["error"], "operation_reused")
        self.assertEqual(SaveSetRevision.objects.count(), 2)

    def test_rejected_proposal_remains_downloadable_and_is_not_a_base(self):
        accepted = self.send(manifest(entry())).json()["receipt"]
        candidate = manifest(entry(payload=b"new"))
        conflict = self.send(candidate, b"new", self.b)
        self.assertEqual(conflict.status_code, 409)
        receipt = conflict.json()["receipt"]
        self.assertEqual(receipt["head_at_decision"], accepted["revision"])
        self.assertFalse(receipt["accepted"])
        history = self.a.get(self.url + "revisions/").json()
        self.assertCountEqual(history["revisions"], [receipt, accepted])
        self.assertIsNone(history["next"])
        url = self.revision(receipt)
        self.assertEqual(b"".join(self.b.get(url + "payload/").streaming_content), b"new")
        self.assertEqual(
            self.a.post(
                url + "confirm/",
                {"content_id": receipt["content_id"]},
                content_type="application/json",
            ).status_code,
            400,
        )
        self.assertEqual(self.send(manifest(entry(), base=receipt["revision"])).status_code, 400)
        self.assertEqual(self.send(candidate, b"new", self.b).json(), conflict.json())
        self.assertEqual(SaveSetRevision.objects.count(), 2)
        self.assertEqual(self.a.get(self.url).json()["head"]["receipt"], accepted)

    def test_incomplete_transfers_and_unverified_deletions_never_change_head(self):
        current = self.send(manifest(entry(), entry("x")), b"levellevel").json()["receipt"]
        base = current["revision"]
        for payload in (None, b"leve", b"levex", b"levellevela", b"levelLEvel"):
            response = self.send(manifest(entry(), entry("x"), base=base), payload)
            self.assertEqual(response.status_code, 400)
        self.assertEqual(self.send(manifest(entry(), base=base)).status_code, 400)
        self.assertEqual(self.send(manifest(entry(), base=str(uuid4()))).status_code, 400)
        self.assertEqual(self.a.get(self.url).json()["head"]["receipt"], current)
        self.assertEqual(SaveSetRevision.objects.count(), 1)
        deleted = [{"root": "slots", "path": path} for path in ("slot.sav", "x")]
        self.assertEqual(
            self.send(manifest(base=base, deleted=deleted), None).json()["receipt"]["content_id"],
            "deleted",
        )
        self.assertEqual(
            b"".join(self.b.get(self.revision(current) + "payload/").streaming_content),
            b"levellevel",
        )

    def test_partial_chunk_failure_rolls_back_and_retry_succeeds(self):
        first = self.send(manifest(entry())).json()["receipt"]
        payload = b"a" * BLOCK + b"b"
        data = manifest(entry(payload=payload), base=first["revision"])
        create = SaveSetChunk.objects.create

        def fail_second(**kw):
            if kw["position"]:
                raise OSError("disk full")
            return create(**kw)

        with patch.object(SaveSetChunk.objects, "create", side_effect=fail_second):
            failure = self.send(data, payload)
            self.assertEqual(failure.status_code, 503)
            self.assertEqual(failure.json()["error"], "storage_unavailable")
        self.assertEqual(SaveSetRevision.objects.count(), 1)
        self.assertEqual(SaveSetChunk.objects.count(), 1)
        self.assertEqual(self.a.get(self.url).json()["head"]["receipt"], first)
        accepted = self.send(data, payload).json()["receipt"]
        self.assertEqual(
            b"".join(self.b.get(self.revision(accepted) + "payload/").streaming_content), payload
        )

    def test_scope_account_profile_and_format_are_isolated(self):
        _, unpaired = create_api_token(name="no-device", scopes=["write"], created_by=self.owner)
        self.assertEqual(self.client.get(self.url).status_code, 401)
        self.assertEqual(
            Client(HTTP_AUTHORIZATION=f"Bearer {unpaired}").get(self.url).status_code, 403
        )
        self.assertEqual(
            self.send(manifest(entry()), client=self.paired("reader", ("readonly",))).status_code,
            403,
        )
        self.assertEqual(self.a.get(self.url.replace("raw-v1", "unknown")).status_code, 400)
        receipt = self.send(manifest(entry())).json()["receipt"]
        other = self.paired("elsewhere", owner=get_user_model().objects.create_user("other"))
        self.assertIsNone(other.get(self.url).json()["head"])
        self.assertEqual(other.get(self.revision(receipt) + "payload/").status_code, 404)
        for replacement in ("player/guest/raw-v1", "player/main/jksv-v1", "friend/main/raw-v1"):
            url = self.url.replace("player/main/raw-v1", replacement)
            self.assertIsNone(self.a.get(url).json()["head"])
            self.assertEqual(
                self.send(manifest(entry(), base=receipt["revision"]), url=url).status_code, 400
            )
        self.assertEqual(SaveSet.objects.count(), 1)

    def test_recover_receipt_is_scoped_to_device_and_binding(self):
        first = self.send(manifest(entry())).json()["receipt"]
        second = self.send(
            manifest(entry(payload=b"2"), base=first["revision"]), b"2", self.b
        ).json()["receipt"]
        url = self.url + "?operation=" + first["operation"]
        data = self.a.get(url).json()
        self.assertEqual(data["operation_receipt"], first)
        self.assertEqual(data["head"]["receipt"], second)
        self.assertIsNone(self.b.get(url).json()["operation_receipt"])
        self.assertIsNone(self.a.get(url.replace("/main/", "/other/")).json()["operation_receipt"])
        self.assertEqual(self.a.get(self.url + "?operation=bad").status_code, 400)
        self.assertIsNone(data["head"]["confirmed_at"])
        self.a.post(
            self.revision(second) + "confirm/",
            {"content_id": second["content_id"]},
            content_type="application/json",
        )
        self.assertTrue(self.a.get(url).json()["head"]["confirmed_at"])

    def test_retroarch_sram_rejects_states_even_from_legacy_clients(self):
        url = self.url.replace("raw-v1", "retroarch-sram-v1")
        for path in ("slot.state", "States/slot.srm", "game.state1.sav", "game.bin"):
            self.assertEqual(self.send(manifest(entry(path)), url=url).status_code, 400)
        self.assertFalse(SaveSetRevision.objects.exists())
        self.assertEqual(self.send(manifest(entry("snes/slot.srm")), url=url).status_code, 200)
