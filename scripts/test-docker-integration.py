#!/usr/bin/env python3
"""Run an isolated Docker integration test for WebDAV, scanner, and panel."""

from __future__ import annotations

import hashlib
import http.cookiejar
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import (
    HTTPBasicAuthHandler,
    HTTPCookieProcessor,
    HTTPPasswordMgrWithDefaultRealm,
    Request,
    build_opener,
)

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_PATH = "retroarch/saves/IntegrationCore/Integration Test.srm"
SAMPLE_INITIAL = b"memcard-docker-integration-version-one\n"
SAMPLE_UPDATED = b"memcard-docker-integration-version-two\n"
SAMPLE_UPDATED_SHA256 = hashlib.sha256(SAMPLE_UPDATED).hexdigest()
PANEL_USERNAME = "integration-admin"
PANEL_PASSWORD = "ci-integration-password"
WEBDAV_USERNAME = "ci-webdav"
WEBDAV_PASSWORD = "ci-webdav-password"
SECRET_KEY = "ci-integration-secret-key-with-enough-length-0123456789"
PROJECT = f"memcard-ci-{os.getpid()}"
TEMP_ROOT: Path | None = None
COMPOSE_ENV: dict[str, str] = {}


class LoginFormParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.csrf_token = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag != "input":
            return
        attributes = dict(attrs)
        if attributes.get("name") == "csrfmiddlewaretoken":
            self.csrf_token = attributes.get("value") or ""


def compose(*args: str, check: bool = True, input_text: str | None = None) -> str:
    command = [
        "docker",
        "compose",
        "--project-name",
        PROJECT,
        "--env-file",
        str(TEMP_ROOT / "compose.env"),
        "-f",
        str(ROOT / "docker-compose.integration.yml"),
        *args,
    ]
    result = subprocess.run(
        command,
        cwd=ROOT,
        input=input_text,
        capture_output=True,
        text=True,
        check=False,
    )
    if check and result.returncode:
        raise RuntimeError(
            f"Command failed ({result.returncode}): {' '.join(command)}\n"
            f"{result.stdout}\n{result.stderr}"
        )
    return result.stdout.strip()


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def prepare_environment() -> None:
    global TEMP_ROOT, COMPOSE_ENV
    TEMP_ROOT = Path(tempfile.mkdtemp(prefix="memcard-docker-integration-"))
    saves = TEMP_ROOT / "saves"
    panel_data = TEMP_ROOT / "panel-data"
    saves.mkdir()
    panel_data.mkdir()
    values = {
        "INTEGRATION_PUID": str(os.getuid()),
        "INTEGRATION_PGID": str(os.getgid()),
        "INTEGRATION_SAVES_DIR": str(saves),
        "INTEGRATION_PANEL_DATA_DIR": str(panel_data),
        "INTEGRATION_WEBDAV_USER": WEBDAV_USERNAME,
        "INTEGRATION_WEBDAV_PASS": WEBDAV_PASSWORD,
        "INTEGRATION_SECRET_KEY": SECRET_KEY,
        "INTEGRATION_WEBDAV_PORT": str(free_port()),
        "INTEGRATION_PANEL_PORT": str(free_port()),
        "INTEGRATION_ALLOW_RESTORE": "False",
        "INTEGRATION_SAVES_MOUNT_MODE": "ro",
    }
    COMPOSE_ENV = values
    (TEMP_ROOT / "compose.env").write_text(
        "".join(f"{key}={value}\n" for key, value in values.items()),
        encoding="utf-8",
    )


def set_compose_values(**values: str) -> None:
    COMPOSE_ENV.update(values)
    (TEMP_ROOT / "compose.env").write_text(
        "".join(f"{key}={value}\n" for key, value in COMPOSE_ENV.items()),
        encoding="utf-8",
    )


def base_url() -> str:
    return f"http://127.0.0.1:{COMPOSE_ENV['INTEGRATION_PANEL_PORT']}"


def webdav_url() -> str:
    return f"http://127.0.0.1:{COMPOSE_ENV['INTEGRATION_WEBDAV_PORT']}"


def request(
    url: str,
    *,
    method: str = "GET",
    data: bytes | None = None,
    headers: dict[str, str] | None = None,
    opener=None,
) -> tuple[int, bytes, dict[str, str]]:
    req = Request(url, data=data, headers=headers or {}, method=method)
    try:
        response = (opener or build_opener()).open(req, timeout=10)
    except HTTPError as exc:
        response = exc
    return response.status, response.read(), dict(response.headers.items())


def create_django_credentials() -> str:
    code = (
        "import os; "
        "from django.contrib.auth import get_user_model; "
        "from saves.services.audit import create_api_token; "
        "User=get_user_model(); "
        "user,_=User.objects.get_or_create(username='integration-admin', "
        "defaults={'email':'integration@example.invalid','is_staff':True,'is_superuser':True}); "
        "user.is_staff=True; user.is_superuser=True; "
        "user.set_password(os.environ['INTEGRATION_PANEL_PASSWORD']); user.save(); "
        "_,token=create_api_token(name='Docker integration', scopes=['readonly'], created_by=user); "
        "print(token)"
    )
    output = compose(
        "exec",
        "-T",
        "-e",
        f"INTEGRATION_PANEL_PASSWORD={PANEL_PASSWORD}",
        "panel",
        "python",
        "manage.py",
        "shell",
        "-c",
        code,
    )
    tokens = [line.strip() for line in output.splitlines() if line.strip().startswith("mc_")]
    if not tokens:
        raise RuntimeError(f"Could not create API token from manage.py shell: {output}")
    return tokens[-1]


def wait_until(description: str, check, timeout: int = 120):
    deadline = time.monotonic() + timeout
    last_error = None
    while time.monotonic() < deadline:
        try:
            result = check()
            if result:
                return result
        except (OSError, RuntimeError, URLError, HTTPError, json.JSONDecodeError) as exc:
            last_error = exc
        time.sleep(2)
    raise RuntimeError(f"Timed out waiting for {description}; last error: {last_error}")


def webdav_request(path: str, method: str, data: bytes | None = None) -> tuple[int, bytes]:
    password_manager = HTTPPasswordMgrWithDefaultRealm()
    password_manager.add_password(
        None,
        webdav_url(),
        WEBDAV_USERNAME,
        WEBDAV_PASSWORD,
    )
    opener = build_opener(HTTPBasicAuthHandler(password_manager))
    status, body, _ = request(
        f"{webdav_url()}/{quote(path, safe='/')}",
        method=method,
        data=data,
        opener=opener,
        headers={"Content-Type": "application/octet-stream"},
    )
    return status, body


def put_save(contents: bytes) -> None:
    for folder in ("retroarch", "retroarch/saves", "retroarch/saves/IntegrationCore"):
        status, _ = webdav_request(folder, "MKCOL")
        if status not in (201, 405):
            raise RuntimeError(f"WebDAV MKCOL {folder} returned HTTP {status}")
    status, body = webdav_request(SAMPLE_PATH, "PUT", contents)
    if status not in (200, 201, 204):
        raise RuntimeError(f"WebDAV PUT returned HTTP {status}: {body!r}")


def fetch_games(token: str) -> dict:
    status, body, _ = request(
        f"{base_url()}/api/v1/games/?q=Integration%20Test",
        headers={"Authorization": f"Bearer {token}"},
    )
    if status != 200:
        raise RuntimeError(f"API games returned HTTP {status}: {body!r}")
    return json.loads(body)


def login_opener() -> object:
    cookie_jar = http.cookiejar.CookieJar()
    opener = build_opener(HTTPCookieProcessor(cookie_jar))
    status, body, _ = request(f"{base_url()}/", opener=opener)
    if status != 200:
        raise RuntimeError(f"Login page returned HTTP {status}")
    parser = LoginFormParser()
    parser.feed(body.decode("utf-8", errors="replace"))
    if not parser.csrf_token:
        raise RuntimeError("Login page did not return a CSRF token")

    encoded = urlencode(
        {
            "username": PANEL_USERNAME,
            "password": PANEL_PASSWORD,
            "csrfmiddlewaretoken": parser.csrf_token,
            "next": "/",
        }
    ).encode()
    status, _, _ = request(
        f"{base_url()}/accounts/login/",
        method="POST",
        data=encoded,
        opener=opener,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Referer": f"{base_url()}/accounts/login/",
        },
    )
    if status not in (200, 302):
        raise RuntimeError(f"Panel login returned HTTP {status}")
    return opener


def version_bytes(version_id: int, opener) -> bytes:
    status, body, _ = request(
        f"{base_url()}/versions/{version_id}/download/",
        opener=opener,
    )
    if status != 200:
        raise RuntimeError(f"Version download returned HTTP {status}: {body!r}")
    return body


def post_restore(version_id: int, opener) -> int:
    status, body, _ = request(f"{base_url()}/", opener=opener)
    if status != 200:
        raise RuntimeError(f"Could not refresh CSRF token before restore: HTTP {status}")
    parser = LoginFormParser()
    parser.feed(body.decode("utf-8", errors="replace"))
    if not parser.csrf_token:
        raise RuntimeError("Could not retrieve CSRF token before restore")
    data = urlencode({"csrfmiddlewaretoken": parser.csrf_token}).encode()
    status, _, _ = request(
        f"{base_url()}/versions/{version_id}/restore/",
        method="POST",
        data=data,
        opener=opener,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Referer": f"{base_url()}/",
        },
    )
    return status


def wait_for_game(token: str) -> dict:
    return wait_until(
        "scanner to index the WebDAV save",
        lambda: next(
            (game for game in fetch_games(token).get("games", []) if game["name"] == "Integration Test"),
            None,
        ),
    )


def scanner_health() -> bool:
    container_id = compose("ps", "-q", "scanner")
    if not container_id:
        return False
    result = subprocess.run(
        ["docker", "inspect", "--format", "{{.State.Health.Status}}", container_id],
        capture_output=True,
        text=True,
        check=False,
    )
    return result.returncode == 0 and result.stdout.strip() == "healthy"


def assert_service_identity(service: str) -> None:
    uid = compose("exec", "-T", service, "id", "-u")
    gid = compose("exec", "-T", service, "id", "-g")
    expected_uid = COMPOSE_ENV["INTEGRATION_PUID"]
    expected_gid = COMPOSE_ENV["INTEGRATION_PGID"]
    if uid != expected_uid or gid != expected_gid:
        raise RuntimeError(
            f"{service} runs as {uid}:{gid}; expected non-root "
            f"{expected_uid}:{expected_gid}"
        )
    if uid == "0":
        raise RuntimeError(f"{service} unexpectedly runs as root")


def assert_readonly_mount(service: str) -> None:
    result = compose(
        "exec",
        "-T",
        service,
        "python",
        "-c",
        "from pathlib import Path; "
        "\ntry:\n Path('/saves/.integration-readonly-probe').write_text('must-not-write'); "
        "print('WRITABLE')"
        "\nexcept OSError:\n print('READONLY')",
    )
    if "WRITABLE" in result:
        raise RuntimeError(f"{service} wrote through its read-only /saves mount")


def assert_no_temporary_files_in_saves(saves_root: Path) -> None:
    forbidden_names = (".restore-", ".snap-", ".tmp", ".lock")
    forbidden_suffixes = {".log", ".tmp", ".lock"}
    leaked = [
        path.relative_to(saves_root).as_posix()
        for path in saves_root.rglob("*")
        if path.is_file()
        and (
            path.suffix.lower() in forbidden_suffixes
            or any(marker in path.name for marker in forbidden_names)
        )
    ]
    if leaked:
        raise RuntimeError(f"Logs or temporary files leaked into saves: {leaked}")


def fail_with_logs(exc: BaseException) -> None:
    print(f"Integration failure: {exc}", file=sys.stderr)
    if TEMP_ROOT is not None:
        result = subprocess.run(
            [
                "docker",
                "compose",
                "--project-name",
                PROJECT,
                "--env-file",
                str(TEMP_ROOT / "compose.env"),
                "-f",
                str(ROOT / "docker-compose.integration.yml"),
                "logs",
                "--no-color",
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        print(result.stdout, file=sys.stderr)
        print(result.stderr, file=sys.stderr)


def run() -> None:
    prepare_environment()
    print(f"Starting isolated integration stack {PROJECT}")
    compose("up", "--detach", "--build", "--wait", "--wait-timeout", "240")
    panel_startup_logs = compose("logs", "--no-color", "panel")
    if "Control server error" in panel_startup_logs:
        raise RuntimeError("Panel Gunicorn control server failed under the configured non-root UID")

    panel_data = Path(COMPOSE_ENV["INTEGRATION_PANEL_DATA_DIR"])
    saves_root = Path(COMPOSE_ENV["INTEGRATION_SAVES_DIR"])
    active_save = saves_root / SAMPLE_PATH
    for service in ("webdav", "panel", "scanner"):
        assert_service_identity(service)
    if not (panel_data / "db.sqlite3").is_file():
        raise RuntimeError("Panel did not apply migrations and create db.sqlite3")
    compose("exec", "-T", "panel", "python", "manage.py", "migrate", "--check")
    heartbeat = panel_data / ".scanner-heartbeat"
    if not heartbeat.is_file():
        raise RuntimeError("Scanner health check passed without creating its heartbeat")
    if not (panel_data / "webdav-access.log").is_file():
        raise RuntimeError("WebDAV did not create its access log in PANEL_DATA_DIR")

    data_probe = panel_data / ".integration-write-probe"
    compose(
        "exec",
        "-T",
        "panel",
        "python",
        "-c",
        "from pathlib import Path; "
        "Path('/app/data/.integration-write-probe').write_text('ok')",
    )
    if not data_probe.is_file():
        raise RuntimeError("Panel could not write to PANEL_DATA_DIR")
    data_probe.unlink()

    token = create_django_credentials()
    put_save(SAMPLE_INITIAL)
    game = wait_for_game(token)
    detail_status, detail_body, _ = request(
        f"{base_url()}/api/v1/games/{game['id']}/",
        headers={"Authorization": f"Bearer {token}"},
    )
    if detail_status != 200:
        raise RuntimeError(f"API game detail returned HTTP {detail_status}: {detail_body!r}")
    versions = json.loads(detail_body)["versions"]
    first_version = next(
        (version for version in versions if version["relative_path"] == SAMPLE_PATH),
        None,
    )
    if not first_version:
        raise RuntimeError("Scanner indexed the game but did not catalog the uploaded save")
    snapshot_root = panel_data / "snapshots"
    if not snapshot_root.is_dir() or not any(path.is_file() for path in snapshot_root.rglob("*")):
        raise RuntimeError("Scanner did not create an immutable snapshot")

    session = login_opener()
    if version_bytes(first_version["id"], session) != SAMPLE_INITIAL:
        raise RuntimeError("Cataloged version download differs from uploaded save bytes")

    assert_readonly_mount("panel")
    assert_readonly_mount("scanner")

    put_save(SAMPLE_UPDATED)
    wait_until(
        "scanner to catalog the updated save",
        lambda: any(
            version["sha256"] == SAMPLE_UPDATED_SHA256
            for version in json.loads(
                request(
                    f"{base_url()}/api/v1/games/{game['id']}/",
                    headers={"Authorization": f"Bearer {token}"},
                )[1]
            )["versions"]
            if version["relative_path"] == SAMPLE_PATH and version["size"] == len(SAMPLE_UPDATED)
        ),
    )
    updated_detail_status, updated_detail_body, _ = request(
        f"{base_url()}/api/v1/games/{game['id']}/",
        headers={"Authorization": f"Bearer {token}"},
    )
    if updated_detail_status != 200:
        raise RuntimeError(
            f"Updated API game detail returned HTTP {updated_detail_status}"
        )
    updated_version = next(
        (
            version
            for version in json.loads(updated_detail_body)["versions"]
            if version["relative_path"] == SAMPLE_PATH
            and version["sha256"] == SAMPLE_UPDATED_SHA256
        ),
        None,
    )
    if updated_version is None:
        raise RuntimeError("Updated save was not retained as a separate version")
    if version_bytes(updated_version["id"], session) != SAMPLE_UPDATED:
        raise RuntimeError("The pre-restore snapshot does not contain the updated save")
    current_contents = active_save.read_bytes()
    if current_contents != SAMPLE_UPDATED:
        raise RuntimeError("The WebDAV update did not reach the active saves directory")
    restore_status = post_restore(first_version["id"], session)
    if restore_status not in (200, 302):
        raise RuntimeError(f"Restore attempt returned unexpected HTTP {restore_status}")
    if active_save.read_bytes() != SAMPLE_UPDATED:
        raise RuntimeError("Restore changed saves while ALLOW_RESTORE=False")
    assert_readonly_mount("panel")
    assert_readonly_mount("scanner")

    job_script = (
        "from saves.models import BackgroundJob; "
        "job=BackgroundJob.objects.create(job_type='scan',status='running',"
        "progress_pct=45,progress_message='integration crash simulation'); "
        "print(job.pk)"
    )
    job_id = compose(
        "exec", "-T", "panel", "python", "manage.py", "shell", "-c", job_script
    ).splitlines()[-1].strip()
    compose("restart", "scanner")
    wait_until("scanner restart health check", scanner_health)
    recovery_logs = compose("logs", "--no-color", "scanner")
    if "job(s) reenfileirado(s) após reinício" not in recovery_logs:
        raise RuntimeError(f"Scanner did not log recovery of running job {job_id}")

    compose("down", "--volumes", "--remove-orphans")
    set_compose_values(
        INTEGRATION_ALLOW_RESTORE="True",
        INTEGRATION_SAVES_MOUNT_MODE="rw",
    )
    compose("up", "--detach", "--wait", "--wait-timeout", "180")
    restored_status = post_restore(first_version["id"], login_opener())
    if restored_status not in (200, 302):
        raise RuntimeError(f"Restore-enabled request returned HTTP {restored_status}")
    if active_save.read_bytes() != SAMPLE_INITIAL:
        raise RuntimeError("ALLOW_RESTORE=True did not restore the cataloged version")
    if version_bytes(updated_version["id"], login_opener()) != SAMPLE_UPDATED:
        raise RuntimeError("Pre-restore snapshot is no longer downloadable after restore")

    final_detail = json.loads(
        request(
            f"{base_url()}/api/v1/games/{game['id']}/",
            headers={"Authorization": f"Bearer {token}"},
        )[1]
    )
    if not any(
        version["relative_path"] == SAMPLE_PATH
        and version["sha256"] == SAMPLE_UPDATED_SHA256
        for version in final_detail["versions"]
    ):
        raise RuntimeError("Pre-restore version was not preserved in the version history")
    if any(path.name.startswith(".restore-") for path in active_save.parent.iterdir()):
        raise RuntimeError("Temporary restore file was left in the active saves directory")
    if not (panel_data / "webdav-access.log").is_file():
        raise RuntimeError("WebDAV access log is no longer in PANEL_DATA_DIR")
    if not heartbeat.is_file():
        raise RuntimeError("Scanner heartbeat is missing after the restore scenario")
    assert_no_temporary_files_in_saves(saves_root)
    if not scanner_health():
        raise RuntimeError("Scanner is unhealthy after the restore scenario")

    print(
        "Docker integration passed: WebDAV PUT, scanner indexing/snapshot, "
        "authenticated API/download, read-only restore protection, restart recovery, "
        "and controlled restore with pre-restore history."
    )


def main() -> int:
    try:
        run()
        return 0
    except BaseException as exc:
        fail_with_logs(exc)
        return 1
    finally:
        if TEMP_ROOT is not None:
            try:
                compose("down", "--volumes", "--remove-orphans", check=False)
            except Exception:
                pass
            shutil.rmtree(TEMP_ROOT, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
