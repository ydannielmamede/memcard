import hashlib
import json
import tempfile
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

from django.test import SimpleTestCase

from .client_scripts.memcard_sets.contract import (
    Binding,
    InvalidSet,
    content_id,
    decide,
    local_path,
    parse_manifest,
    resolve_roots,
    validate_successor,
)


def entry(path="slot.sav", payload=b"level", root="slots"):
    return {
        "path": path,
        "root": root,
        "size": len(payload),
        "sha256": hashlib.sha256(payload).hexdigest(),
    }


def manifest(*files, base=None, deleted=None):
    return {
        "schema": 1,
        "operation": str(uuid4()),
        "base": base,
        "roots": ["slots", "meta"],
        "files": list(files),
        "deleted": deleted or [],
    }


class SaveSetContractTests(SimpleTestCase):
    def test_shared_decisions(self):
        path = (
            Path(__file__).resolve().parents[2]
            / "android/app/src/test/resources/save_set_decisions.json"
        )
        for row in json.loads(path.read_text()):
            with self.subTest(case=row["case"]):
                self.assertEqual(
                    decide(
                        base=row["base"],
                        local=row["local"],
                        remote=row["remote"],
                        readable=row.get("readable", True),
                        playing=row.get("playing", False),
                        same_binding=row.get("same_binding", True),
                    ),
                    row["expect"],
                )

    def test_binding_is_independent_of_origin(self):
        original = Binding(1, 2, "alice", "personal", "raw-v1")
        self.assertEqual(original.key, Binding(**vars(original)).key)
        for field, value in {
            "account": 2,
            "game": 1,
            "player": "bob",
            "profile": "guest",
            "format": "jksv-v1",
        }.items():
            self.assertNotEqual(original.key, replace(original, **{field: value}).key)
        with self.assertRaises(InvalidSet):
            replace(original, format="unknown")

    def test_distinct_roots_order_and_operations(self):
        files = entry(), entry(root="meta")
        first = parse_manifest(json.dumps(manifest(*files)))
        second = parse_manifest(json.dumps(manifest(*reversed(files))))
        self.assertEqual(content_id(first), content_id(second))
        self.assertNotEqual(content_id(first), content_id(manifest(entry())))
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("a", "b"):
                (Path(tmp) / name).mkdir()
            roots = resolve_roots({"slots": Path(tmp) / "a", "meta": Path(tmp) / "b"})
            self.assertEqual(local_path(roots, "slots", "x/slot"), Path(tmp) / "a/x/slot")
            with self.assertRaises(InvalidSet):
                resolve_roots({"nested": roots["slots"], "parent": Path(tmp)})
            (roots["slots"] / "escape").symlink_to(roots["meta"])
            with self.assertRaises(InvalidSet):
                local_path(roots, "slots", "escape/slot")

    def test_invalid_or_ambiguous_input(self):
        for path in (
            "../bad",
            "/abs",
            "C:/a",
            "a\\b",
            "a//b",
            "dir/.",
            "CON.txt",
            "x. ",
            "e\u0301",
        ):
            with self.subTest(path=path), self.assertRaises(InvalidSet):
                parse_manifest(json.dumps(manifest(entry(path))))
        for data in (
            manifest(),
            manifest(entry(), entry()),
            manifest(entry("X/a"), entry("x/b")),
            manifest(entry("x"), entry("x/a")),
            manifest(entry(root="missing")),
            manifest(entry() | {"size": True}),
            manifest(entry() | {"size": 2**30}),
            manifest(entry() | {"sha256": "abc"}),
            manifest(entry()) | {"schema": True},
            manifest(entry()) | {"account": 9},
            manifest(entry()) | {"roots": ["slots", "slots"]},
        ):
            with self.subTest(data=data), self.assertRaises(InvalidSet):
                parse_manifest(json.dumps(data))
        with self.assertRaises(InvalidSet):
            parse_manifest('{"schema":1,' + json.dumps(manifest(entry()))[1:])

    def test_every_removal_must_be_explicit(self):
        base = parse_manifest(json.dumps(manifest(entry(), entry("b"))))
        changed = parse_manifest(json.dumps(manifest(entry(), base=str(uuid4()))))
        with self.assertRaises(InvalidSet):
            validate_successor(base, changed)
        changed["deleted"] = [{"root": "slots", "path": "b"}]
        validate_successor(base, changed)
        with self.assertRaises(InvalidSet):
            parse_manifest(json.dumps(changed | {"base": None}))
        with self.assertRaises(InvalidSet):
            parse_manifest(json.dumps(changed | {"files": [entry("b")]}))
