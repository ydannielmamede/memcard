#!/usr/bin/env python3
"""Run the desktop HTTP integration against an isolated, temporary MemCard instance."""
import hashlib
import json
import os
import secrets
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from socketserver import ThreadingMixIn
from uuid import uuid4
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


def check_save_sets(url, game_id):
    import requests
    from django.contrib.auth import get_user_model
    from saves.models import Device, SaveSetRevision
    from saves.services.audit import create_api_token

    owner = get_user_model().objects.create_user("sets-pilot")
    endpoint = f"{url}/api/v1/games/{game_id}/save-sets/demo/one/raw-v1/"
    barrier = threading.Barrier(2, timeout=10)

    def paired(name):
        _, token = create_api_token(
            name=name, created_by=owner, device=Device.objects.create(name=name), scopes=["write"]
        )
        client = requests.Session()
        client.trust_env = False
        client.headers["Authorization"] = f"Bearer {token}"
        return client

    def proposal(base, marker):
        entries = []
        payload = bytearray()
        for root in ("index", "slots"):
            data = root.encode() + marker * 32768
            entries.append({
                "root": root, "path": "slot.dat", "size": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            })
            payload.extend(data)
        return json.dumps({
            "schema": 1, "operation": str(uuid4()), "base": base, "roots": ["index", "slots"],
            "files": entries, "deleted": [],
        }), bytes(payload)

    def send(client, package, race=False):
        if race:
            barrier.wait()
        return client.post(endpoint, data={"manifest": package[0]},
                           files={"payload": ("set.bin", package[1])}, timeout=20)

    with paired("Linux A") as a, paired("Linux B") as b:
        initial = send(a, proposal(None, b"origin"))
        assert initial.status_code == 200, initial.text
        base = initial.json()["receipt"]["revision"]
        packages = [proposal(base, b"progress A"), proposal(base, b"progress B")]
        clients = [a, b]
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(send, clients[i], packages[i], True) for i in range(2)]
            results = [job.result() for job in futures]
        assert sorted(r.status_code for r in results) == [200, 409], [r.text for r in results]
        winner = next(i for i, r in enumerate(results) if r.status_code == 200)
        accepted = results[winner].json()["receipt"]
        for package, response in zip(packages, results):
            receipt = response.json()["receipt"]
            assert receipt["head_at_decision"] == accepted["revision"]
            resource = endpoint + "revisions/" + receipt["revision"] + "/payload/"
            assert b.get(resource, timeout=10).content == package[1]
        next_version = send(clients[1 - winner], proposal(accepted["revision"], b"next"))
        assert next_version.status_code == 200, next_version.text
        for i in range(2):
            replay = send(clients[i], packages[i])
            assert replay.status_code == results[i].status_code and replay.json() == results[i].json()
        assert SaveSetRevision.objects.count() == 4
        assert a.get(endpoint, timeout=10).json()["head"]["receipt"] == next_version.json()["receipt"]
    print("Save sets passed: two roots, one winner, both copies retained, stable receipts after advance.")


def check_linux_round_trip(url, game_id):
    from unittest.mock import patch

    import requests
    from django.contrib.auth import get_user_model
    from saves.client_scripts.memcard_sets.linux import LinuxSaveSet
    from saves.models import Device, SaveSetRevision
    from saves.services.audit import create_api_token

    owner = get_user_model().objects.create_user("linux-pilot")
    endpoint = f"{url}/api/v1/games/{game_id}/save-sets/demo/roundtrip/raw-v1/"

    def install(root, label):
        _, token = create_api_token(
            name=label, created_by=owner, device=Device.objects.create(name=label), scopes=["write"]
        )
        roots = {name: root / label / name for name in ("meta", "slots")}
        for directory in roots.values():
            directory.mkdir(parents=True)
        return LinuxSaveSet(endpoint, token, roots, root / label / "state")

    def save(client, stage):
        for name, directory in client.roots.items():
            (directory / "slot.dat").write_bytes(name.encode() + stage)

    def verify(client, stage):
        for name, directory in client.roots.items():
            assert (directory / "slot.dat").read_bytes() == name.encode() + stage

    with tempfile.TemporaryDirectory() as tmp:
        a = install(Path(tmp), "Pilot A")
        b = install(Path(tmp), "Pilot B")
        initial_count = SaveSetRevision.objects.count()
        assert a.run_session(lambda: save(a, b"first")) == "publish"
        first_receipt = a._head()["head"]["receipt"]

        def play_b():
            verify(b, b"first")
            save(b, b"second")

        assert b.run_session(play_b) == "publish"
        assert a.sync() == "apply"
        verify(a, b"second")
        with (
            patch.object(a, "_download", side_effect=AssertionError("unnecessary download")),
            patch.object(a, "_publish", side_effect=AssertionError("unnecessary upload")),
        ):
            assert a.sync() == "confirm"
            latency = []
            for _ in range(25):
                start = time.monotonic()
                assert a.sync() == "confirm"
                latency.append(1000 * (time.monotonic() - start))
            p95 = statistics.quantiles(latency, n=100, method="inclusive")[94]
            print(f"25 unchanged comparisons over loopback, p95 {p95:.2f} ms, no save payload")
        save(a, b"third")
        original = a._publish

        def lose_receipt(*args):
            original(*args)
            raise requests.Timeout("receipt lost")

        with patch.object(a, "_publish", side_effect=lose_receipt):
            try:
                a.sync()
            except requests.Timeout:
                pass
            else:
                raise AssertionError("expected lost receipt")
        assert b.sync() == "apply"
        verify(b, b"third")
        assert SaveSetRevision.objects.count() == initial_count + 3
        save(b, b"fourth")
        assert b.sync() == "publish"
        with patch.object(a, "_publish", side_effect=AssertionError("lost receipt replayed")):
            assert a.sync() == "apply"
        verify(a, b"fourth")
        assert SaveSetRevision.objects.count() == initial_count + 4
        print("Receipt recovered after a second device advanced. No duplicate revision.")
        save(a, b"offline")
        save(b, b"online")
        assert b.sync() == "publish"
        assert a.sync() == "conflict"
        verify(a, b"offline")
        verify(b, b"online")
        from saves.client_scripts.memcard_sets.resolution import InvalidSet, choose_set, review_set
        stale = review_set(a)
        assert stale["action"] == "conflict"
        save(b, b"advance")
        assert b.sync() == "publish"
        try:
            choose_set(a, "remote", stale["review"])
        except InvalidSet:
            pass
        else:
            raise AssertionError("stale approval accepted")
        verify(a, b"offline")
        assert choose_set(a, "remote", review_set(a)["review"]) == "confirm"
        verify(a, b"advance")
        assert review_set(a)["undo"]
        assert choose_set(a, "undo", review_set(a)["review"]) == "publish"
        assert b.sync() == "apply"
        verify(b, b"offline")
        save(a, b"first choice")
        save(b, b"other choice")
        assert b.sync() == "publish"
        assert choose_set(a, "local", review_set(a)["review"]) == "confirm"
        assert b.sync() == "apply"
        verify(b, b"first choice")
        assert choose_set(a, "undo", review_set(a)["review"]) == "publish"
        assert b.sync() == "apply"
        verify(a, b"other choice")
        verify(b, b"other choice")
        assert not review_set(a)["undo"]
        print("Stale conflict refused and both choices undone on two installations.")
        from saves.client_scripts.memcard_sets.resolution import import_candidate
        external = Path(tmp) / "mounted"
        for name in a.roots:
            (external / name).mkdir(parents=True)
            (external / name / "slot.dat").write_bytes(name.encode() + b"legacy")
        proposed = import_candidate(a, external)
        assert proposed["changed"] == 2
        slot = external / "slots/slot.dat"
        slot.unlink()
        for content in (None, b"unexpected"):
            if content:
                slot.write_bytes(content)
            try:
                import_candidate(a, external, proposed["review"])
            except InvalidSet:
                pass
            else:
                raise AssertionError("stale or incomplete external save was imported")
            verify(a, b"other choice")
        slot.write_bytes(b"slotslegacy")
        with patch.object(a, "_publish", side_effect=lose_receipt):
            try:
                import_candidate(a, external, proposed["review"])
            except requests.Timeout:
                pass
            else:
                raise AssertionError("expected lost import receipt")
        assert a.sync() == "apply"
        assert b.sync() == "apply"
        verify(b, b"legacy")
        assert review_set(a)["undo"]
        assert choose_set(a, "undo", review_set(a)["review"]) == "publish"
        assert b.sync() == "apply"
        verify(b, b"other choice")
        assert slot.read_bytes() == b"slotslegacy"
        print("External import, response loss, recovery and undo passed.")

        # Kill the download after writing a partial staging file. Neither live root may change.
        count = SaveSetRevision.objects.count()
        save(a, b"after-undo")
        assert a.sync() == "publish"

        def interrupted_download(head, stage):
            (stage / "truncated").write_bytes(b"partial")
            raise requests.Timeout("partial download")

        with patch.object(b, "_download", side_effect=interrupted_download):
            try:
                b.sync()
            except requests.Timeout:
                pass
            else:
                raise AssertionError("expected partial download")
        verify(b, b"other choice")
        request = b._request

        def lost_confirmation(method, suffix="", **kwargs):
            response = request(method, suffix, **kwargs)
            if method == "POST" and suffix.endswith("/confirm/"):
                assert response.json()["ok"]
                raise requests.Timeout("confirmation lost")
            return response

        with patch.object(b, "_request", side_effect=lost_confirmation):
            try:
                b.sync()
            except requests.Timeout:
                pass
            else:
                raise AssertionError("expected missing confirmation reply")
        verify(b, b"after-undo")
        b.close()
        with patch.object(b, "_download", side_effect=AssertionError("downloaded again")):
            assert b.sync() == "confirm"
        assert SaveSetRevision.objects.count() == count + 1
        print("Interrupted staging and lost confirmation recovered without another transfer.")

        from django.core.management import call_command
        from django.test import override_settings

        # Recover the first confirmed revision while promotions are paused. The export
        # must be usable independently of the server and cannot replace either live copy.
        backup = Path(tmp) / "recovery"
        backup.mkdir(mode=0o700)
        with override_settings(SAVE_SET_PUBLISH_KEYS=frozenset()):
            exported = Path(call_command("export_save_set", first_receipt["set"],
                                         first_receipt["revision"], str(backup)))
            for name in a.roots:
                assert (exported / name / "slot.dat").read_bytes() == name.encode() + b"first"
            verify(a, b"after-undo")
            verify(b, b"after-undo")
            try:
                import_candidate(a, exported)
            except InvalidSet:
                pass
            else:
                raise AssertionError("paused set accepted import")
            assert SaveSetRevision.objects.count() == count + 1
        candidate = import_candidate(a, exported)
        assert import_candidate(a, exported, candidate["review"]) == "apply"
        assert b.sync() == "apply"
        verify(a, b"first")
        verify(b, b"first")
        assert choose_set(a, "undo", review_set(a)["review"]) == "publish"
        assert b.sync() == "apply"
        verify(a, b"after-undo")
        verify(b, b"after-undo")
        assert SaveSetRevision.objects.count() == count + 3
        print("Paused, exported, restored and reversed across both clients with intact history.")
        a.close()
        b.close()
    print("Linux pilot passed: A to B to A, two roots, lost receipt, offline divergence.")


def check_idle_session(slot, attempt):
    """Observe a real inode while the wrapper waits for a synthetic foreground process."""
    import ctypes
    import select

    libc = ctypes.CDLL(None, use_errno=True)
    fd = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
    if fd < 0:
        raise OSError(ctypes.get_errno(), "inotify_init1")
    try:
        # IN_ACCESS, IN_MODIFY, IN_DELETE_SELF and IN_MOVE_SELF
        if libc.inotify_add_watch(fd, os.fsencode(slot), 0x001 | 0x002 | 0x400 | 0x800) < 0:
            raise OSError(ctypes.get_errno(), "inotify_add_watch")
        with subprocess.Popen([sys.executable, "-c", "import time; time.sleep(0.25)"]) as child:
            for _ in range(3):
                attempt()
            assert child.wait(timeout=5) == 0
        assert not select.select([fd], [], [], 0)[0], "save accessed during controlled session"
    finally:
        os.close(fd)
    print("inotify: no slot accesses during simulated game with three competing sync attempts.")
    return child


def check_bound_agents(url, game_id):
    import json
    from types import SimpleNamespace
    from unittest.mock import patch

    from django.contrib.auth import get_user_model
    from saves.client_scripts import pc_save_sync as pc
    from saves.client_scripts import switch_pc_sync as sw
    from saves.client_scripts.memcard_sets import agent
    from saves.models import Device, SaveSetRevision
    from saves.services.audit import create_api_token

    owner = get_user_model().objects.create_user("bound-agents")

    def key(label):
        return create_api_token(
            name=label, created_by=owner, device=Device.objects.create(name=label), scopes=["write"]
        )[1]

    import io
    import sqlite3
    from contextlib import closing, redirect_stdout

    with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {
        "XDG_DATA_HOME": tmp, "XDG_CONFIG_HOME": tmp, "HOME": tmp,
    }):
        root = Path(tmp)
        home = root / "br.memcard.desktop"
        home.mkdir()
        with closing(sqlite3.connect(home / "memcard.db")) as connection:
            connection.execute("CREATE TABLE server_profile (id INTEGER, base_url, status, credential_ref)")
            connection.execute("INSERT INTO server_profile VALUES (1, ?, 'connected', 'memcard-server-token')", (url,))
            connection.commit()
        assert agent._profile() == url
        for name in ("a", "b"):
            (root / name).mkdir()
        a = pc.PcGameEntry("Pilot", save_dirs=[str(root / "a")], wrapped=True)
        b = sw.GameMapping("Pilot", "Pilot", root / "b")
        ca = pc.PcSyncConfig(state_dir=root / "pc", games=[a], notify_on_problem=False)
        cb = sw.SyncConfig("dummy:", root / "switch", "PC - ", (b,))
        ka, kb = key("Agent A"), key("Agent B")
        args = dict(config=ca, backend=object(), ludusavi=object(), state={})
        other = dict(config=cb, backend=object(), state={}, ignore_running=True)
        first = SaveSetRevision.objects.count()

        def play(*_args, **_kwargs):
            assert pc.sync_pc_game(a, **args).action == "error"
            (root / "a/slot").write_bytes(b"A1")
            return SimpleNamespace(returncode=0)

        with patch.object(agent, "_key", return_value=ka):
            cfg_path = root / "config.json"
            cfg_path.write_text(json.dumps(ca.to_dict()))
            cli = ["--config", str(cfg_path), "--game=Pilot"]
            link = [*cli, "--bind-set", str(game_id), "--set-player", "demo", "--set-profile", "bound"]
            with patch.object(pc, "_heroic_install", return_value={"status": "cloud_active"}):
                assert pc.main([*link, "--bind-root", str(root / "a")]) == 2
            assert pc.main([*link, "--bind-root", str(root / "b")]) == 2
            assert pc.main([*link, "--bind-root", str(root / "a")]) == 0
            with patch.object(agent.LinuxSaveSet, "_publish", side_effect=agent.OfflineError()):
                assert pc.run_wrapped_game(a, ["game"], **args, runner=play) == 0
            journal = ca.state_dir / "pc-pending.sqlite3"
            queue = pc.BoundedWatcherQueue(journal=journal)
            pending, = queue.pop_ready(0)
            cfg_path = root / "config.json"
            cfg_path.write_text(json.dumps(ca.to_dict()))
            assert pc._pc_pending_game(pending, ca, cfg_path)
            a.auto_sync_disabled = True
            cfg_path.write_text(json.dumps(ca.to_dict()))
            assert pc._pc_pending_game(pending, ca, cfg_path) is None
            a.auto_sync_disabled = False
            cfg_path.write_text(json.dumps(ca.to_dict()))
            from django.test import override_settings

            with override_settings(SAVE_SET_PUBLISH_KEYS=frozenset()):
                assert pc.sync_pc_game(a, **args).action == "error"
                assert SaveSetRevision.objects.count() == first
                assert (root / "a/slot").read_bytes() == b"A1"
                queue.close()
                queue = pc.BoundedWatcherQueue(journal=journal)
                assert queue.pop_ready(0) == [pending]
            assert pc.sync_pc_game(a, **args).action == "pushed"
            queue.complete(pending)
            assert queue.snapshot_len() == 0
            queue.close()
        with patch.object(agent, "_key", return_value=kb):
            agent.bind(cb, b, game_id, "demo", "bound", "raw-v1")
            assert sw.sync_game(b, **other).action == "pulled"
            assert (root / "b/slot").read_bytes() == b"A1"
            (root / "b/slot").write_bytes(b"B2")
            assert sw.sync_game(b, **other).action == "pushed"
            assert pc.sync_pc_game(a, **args).action == "conflict"
        with patch.object(agent, "_key", return_value=ka):
            assert pc.sync_pc_game(a, **args).action == "pulled"
            assert (root / "a/slot").read_bytes() == b"B2"
            if sys.platform.startswith("linux"):
                def attempt():
                    assert pc.sync_pc_game(a, **args).action == "error"

                def idle(*_args, **_kwargs):
                    return check_idle_session(root / "a/slot", attempt)

                assert pc.run_wrapped_game(a, ["game"], **args, runner=idle) == 0
            assert pc.sync_pc_game(a, **args, force_push=True).action == "conflict"
            cfg_path.write_text(json.dumps(ca.to_dict()))
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                assert pc.main([*cli, "--review-set"]) == 0
            details = json.loads(buffer.getvalue())
            with patch.object(pc, "_heroic_install", return_value={"status": "cloud_active"}):
                assert pc.main([*cli, "--review-set"]) == 2
            assert details["action"] == "confirm" and details["remote_name"] == "Agent B"
            # Review two roots in the UI, then change the order or omit one before binding.
            dirs = [str(root / name) for name in ("zeta", "alpha")]
            for directory in dirs:
                Path(directory).mkdir()
            multi = pc.PcGameEntry("Multi", save_dirs=dirs, wrapped=True)
            ca.games.append(multi)
            cfg_path.write_text(json.dumps(ca.to_dict()))
            cli = ["--config", str(cfg_path), "--game=Multi", "--bind-set", str(game_id), "--set-profile=multi"]
            assert pc.main([*cli, "--bind-root", dirs[0]]) == 2
            assert pc.main([*cli, "--bind-root", dirs[1], "--bind-root", dirs[0]]) == 2
            assert pc.main([*cli, "--bind-root", dirs[0], "--bind-root", dirs[1]]) == 0
            record = json.loads((ca.state_dir / "save-sets" / multi.slug / "binding.json").read_text())
            assert record["roots"] == {"main": dirs[0], "extra1": dirs[1]}
        assert SaveSetRevision.objects.count() == first + 2
        if "--measure-sessions" in sys.argv:
            # Only the in-process wrapper and protocol are timed. Secret Service, Python
            # startup, discovery, process startup and launcher latency are excluded.
            launch = []

            def ready(*_args, **_kwargs):
                launch.append(1000 * (time.monotonic() - start))
                return SimpleNamespace(returncode=0)

            with (
                patch.object(agent, "_key", return_value=ka),
                patch.object(agent.LinuxSaveSet, "_download", side_effect=AssertionError("unchanged download")) as get,
                patch.object(agent.LinuxSaveSet, "_publish", side_effect=AssertionError("unchanged upload")) as put,
            ):
                for _ in range(25):
                    start = time.monotonic()
                    assert pc.run_wrapped_game(a, ["game"], **args, runner=ready) == 0
                get.assert_not_called()
                put.assert_not_called()
            assert len(launch) == 25
            p95 = statistics.quantiles(launch, n=100, method="inclusive")[94]
            print(f"Wrapper to runner, 25 unchanged starts over loopback, p95 {p95:.2f} ms")

            for size in (64 * 1024, 1024 * 1024, 8 * 1024 * 1024):
                elapsed = []
                for _ in range(3):
                    payload = os.urandom(size)
                    (root / "a/slot").write_bytes(payload)
                    start = time.monotonic()
                    with patch.object(agent, "_key", return_value=ka):
                        assert pc.sync_pc_game(a, **args).action == "pushed"
                    with patch.object(agent, "_key", return_value=kb):
                        assert sw.sync_game(b, **other).action == "pulled"
                    elapsed.append(1000 * (time.monotonic() - start))
                    assert (root / "b/slot").read_bytes() == payload
                print(f"PC to B, {size} bytes over loopback, median {statistics.median(elapsed):.2f} ms, "
                      f"range {min(elapsed):.2f}–{max(elapsed):.2f} ms")
            assert SaveSetRevision.objects.count() == first + 11
        assert all(ka.encode() not in f.read_bytes() and kb.encode() not in f.read_bytes()
                   for f in root.rglob("*") if f.is_file())
        print("PC → agente Switch → PC, fila offline, pausa de publicação, retomada, modo manual e vínculo por aparelho OK")


def check_android_agent(url, game_id, environment):
    """Run the Kotlin HTTP client against this loopback-only, disposable database."""
    from contextlib import closing

    from django.contrib.auth import get_user_model
    from saves.client_scripts.memcard_sets.linux import LinuxSaveSet
    from saves.models import Device, SaveSetRevision
    from saves.services.audit import create_api_token

    owner = get_user_model().objects.create_user("android-pilot")
    def key(label):
        return create_api_token(
            name=label, created_by=owner, device=Device.objects.create(name=label), scopes=["write"]
        )[1]

    endpoint = f"{url}/api/v1/games/{game_id}/save-sets/demo/android/raw-v1/"
    count = SaveSetRevision.objects.count()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "local"
        root.mkdir()
        slot = root / "slot.sav"
        slot.write_text("from-linux")
        with closing(LinuxSaveSet(endpoint, key("Linux partner"), {"main": root}, Path(tmp) / "db")) as client:
            assert client.sync() == "publish"
            test_input = json.dumps({"url": url, "key": key("Android partner"), "game": game_id})
            subprocess.run([
                "docker", "run", "-i", "--rm", "--network", "host",
                "-v", f"{ROOT / 'android'}:/src:ro",
                "-v", "memcard-gradle-cache:/root/.gradle",
                "memcard-android-builder:local", "bash", "-ec",
                "read -r MEMCARD_ANDROID_TEST; export MEMCARD_ANDROID_TEST; "
                "cp -R /src/{app,build.gradle.kts,gradle,gradle.properties,settings.gradle.kts} .; "
                "gradle --offline --no-daemon testReleaseUnitTest lintRelease || "
                "{ grep -h -A6 '<failure' app/build/test-results/testReleaseUnitTest/TEST*.xml; exit 1; }; "
                "grep -h '<testsuite ' app/build/test-results/testReleaseUnitTest/TEST*.xml",
            ], input=test_input + "\n", text=True, env=environment, check=True, timeout=600)
            assert client.sync() == "apply"
            assert slot.read_text() == "from-android"
            assert client._head()["head"]["device_name"] == "Android partner"
            assert SaveSetRevision.objects.count() == count + 2
    print("Linux → Kotlin → Linux verified against live Django, two revisions.")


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
        # All clients and scopes in this test share one loopback IP in the same minute.
        settings.API_V1_WRITE_RATE_LIMIT_MAX = 180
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
                    code = 0 if '--sets-only' in sys.argv else subprocess.run(
                        ["cargo", "test", "--locked", "--offline", "--test", "live_django_e2e", "--", "--ignored"],
                        cwd=ROOT / "desktop/src-tauri", env=cargo_env, check=False,
                    ).returncode
                    if code == 0:
                        check_two_writers(cargo_env["MEMCARD_E2E_URL"], fixture)
                        check_save_sets(cargo_env["MEMCARD_E2E_URL"], fixture.game.pk)
                        check_linux_round_trip(cargo_env["MEMCARD_E2E_URL"], fixture.game.pk)
                        check_bound_agents(cargo_env["MEMCARD_E2E_URL"], fixture.game.pk)
                        if "--android" in sys.argv:
                            check_android_agent(cargo_env["MEMCARD_E2E_URL"], fixture.game.pk, cargo_env)
                    return code
                finally:
                    server.shutdown()
                    thread.join()
        finally:
            fixture.tearDown()
            connections.close_all()


if __name__ == "__main__":
    sys.exit(main())
