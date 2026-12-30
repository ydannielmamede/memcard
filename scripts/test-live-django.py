#!/usr/bin/env python3
"""Run the desktop HTTP integration against an isolated, temporary MemCard instance."""
import hashlib
import os
import secrets
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from socketserver import ThreadingMixIn
from wsgiref.simple_server import WSGIServer, make_server

ROOT = Path(__file__).resolve().parents[1]


class LocalServer(ThreadingMixIn, WSGIServer):
    pass


def check_two_writers(url, fixture):
    import requests

    path = fixture.ver_a.relative_path
    original = hashlib.sha256(fixture.save_path.read_bytes()).hexdigest()
    endpoint = f"{url}/api/v1/games/{fixture.game.pk}/upload-save/"
    start = threading.Barrier(2, timeout=10)

    def send(payload, concurrent=False):
        with requests.Session() as client:
            client.trust_env = False
            if concurrent:
                start.wait()
            return client.post(
                endpoint, timeout=20,
                headers={"Authorization": f"Bearer {fixture.wr_token}"},
                data={"target_path": path, "base_sha256": original},
                files={"save_file": (fixture.save_path.name, payload)},
            )

    candidates = [b"COOP_DEVICE_A_PROGRESS" * 32, b"COOP_DEVICE_B_PROGRESS" * 32]
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda data: send(data, True), candidates))
    assert sorted(r.status_code for r in results) == [200, 409], [r.text for r in results]
    winner = next(i for i, r in enumerate(results) if r.status_code == 200)
    digest = hashlib.sha256(candidates[winner]).hexdigest()
    assert results[1 - winner].json()["current_sha256"] == digest
    assert fixture.save_path.read_bytes() == candidates[winner]
    previous_inode = fixture.save_path.stat().st_ino
    replay = send(candidates[winner])
    assert replay.status_code == 200 and replay.json()["already_current"]
    assert fixture.save_path.stat().st_ino == previous_inode
    print("Concurrent uploads passed. One commit, one conflict, one idempotent retry.")


def main():
    with tempfile.TemporaryDirectory(prefix="memcard-e2e-") as tmp:
        base = Path(tmp)
        # Do not inherit real database, storage, notification or backup settings.
        cargo_env = os.environ.copy()
        os.environ.clear()
        os.environ.update(
            DJANGO_SETTINGS_MODULE="config.settings",
            HOME=tmp,
            PATH=cargo_env.get("PATH", os.defpath),
            DATA_DIR=str(base / "data"),
            SAVES_ROOT=str(base / "saves"),
            SECRET_KEY=secrets.token_urlsafe(48),
            ALLOWED_HOSTS="127.0.0.1",
            MEMCARD_DISABLE_RELEASE_FETCH="1",
        )
        sys.path.insert(0, str(ROOT / "panel"))
        import django
        django.setup()
        from django.conf import settings
        from django.core.management import call_command
        from django.core.wsgi import get_wsgi_application
        from django.db import connections
        from saves.models import TrackedFile
        from saves.tests_api_v1_writes import ApiV1WritesTests

        db_path = Path(settings.DATABASES["default"]["NAME"])
        if not db_path.resolve().is_relative_to(base):
            raise RuntimeError("Expected an isolated SQLite database")
        call_command("migrate", interactive=False, verbosity=0)
        # Reuse the same synthetic versions, conflict and scopes as the Django API tests.
        fixture = ApiV1WritesTests()
        fixture.setUp()
        try:
            TrackedFile.objects.create(
                relative_path=fixture.ver_a.relative_path, size=fixture.ver_a.size,
                mtime_ns=fixture.save_path.stat().st_mtime_ns, last_sha256=fixture.ver_a.sha256,
            )
            with make_server("127.0.0.1", 0, get_wsgi_application(), server_class=LocalServer) as server:
                cargo_env.update(
                    MEMCARD_E2E_URL=f"http://127.0.0.1:{server.server_port}",
                    MEMCARD_E2E_RO_TOKEN=fixture.ro_token,
                    MEMCARD_E2E_AD_TOKEN=fixture.ad_token,
                    MEMCARD_E2E_WR_TOKEN=fixture.wr_token,
                    MEMCARD_E2E_GAME_ID=str(fixture.game.pk),
                    MEMCARD_E2E_VERSION_ID=str(fixture.ver_a.pk),
                    MEMCARD_E2E_CONFLICT_ID=str(fixture.conflict.pk),
                    MEMCARD_E2E_RO_TOKEN_ID=str(fixture.ro_obj.pk),
                    MEMCARD_E2E_TARGET_PATH=fixture.ver_a.relative_path,
                )
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    code = subprocess.run(
                        ["cargo", "test", "--locked", "--offline", "--test", "live_django_e2e", "--", "--ignored"],
                        cwd=ROOT / "desktop/src-tauri", env=cargo_env, check=False,
                    ).returncode
                    if code == 0:
                        check_two_writers(cargo_env["MEMCARD_E2E_URL"], fixture)
                    return code
                finally:
                    server.shutdown()
                    thread.join()
        finally:
            fixture.tearDown()
            connections.close_all()


if __name__ == "__main__":
    sys.exit(main())
