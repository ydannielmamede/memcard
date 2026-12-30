#!/usr/bin/env python3
"""Run the desktop HTTP integration against an isolated, temporary MemCard instance."""
import os
import secrets
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from wsgiref.simple_server import make_server

ROOT = Path(__file__).resolve().parents[1]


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
        from saves.tests_api_v1_writes import ApiV1WritesTests

        db_path = Path(settings.DATABASES["default"]["NAME"])
        if not db_path.resolve().is_relative_to(base):
            raise RuntimeError("Expected an isolated SQLite database")
        call_command("migrate", interactive=False, verbosity=0)
        # Reuse the same synthetic versions, conflict and scopes as the Django API tests.
        fixture = ApiV1WritesTests()
        fixture.setUp()
        try:
            with make_server("127.0.0.1", 0, get_wsgi_application()) as server:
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
                    return subprocess.run(
                        ["cargo", "test", "--locked", "--offline", "--test", "live_django_e2e", "--", "--ignored"],
                        cwd=ROOT / "desktop/src-tauri", env=cargo_env, check=False,
                    ).returncode
                finally:
                    server.shutdown()
                    thread.join()
        finally:
            fixture.tearDown()
            connections.close_all()


if __name__ == "__main__":
    sys.exit(main())
