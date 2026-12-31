"""Opt-in Linux pilot for dedicated raw save directories. No legacy fallback."""

from __future__ import annotations

import fcntl
import hashlib
import http.client
import json
import os
import shutil
import stat
import tempfile
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from .contract import (
    MAX_BYTES,
    MAX_FILES,
    InvalidSet,
    content_id,
    decide,
    local_path,
    parse_manifest,
    resolve_roots,
    validate_format,
)

BLOCK = 128 * 1024


def _sync_directory(path):
    fd = os.open(path, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _atomic_write_json(path, payload):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        staging = Path(tmp.name)
        try:
            tmp.write(json.dumps(payload).encode())
            tmp.flush()
            os.fsync(tmp.fileno())
            os.replace(staging, path)
            _sync_directory(path.parent)
        finally:
            staging.unlink(missing_ok=True)


@contextmanager
def _state_lock(path):
    with (path / "session.lock").open("a+b") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise TimeoutError("Já existe uma sessão nesta pasta.") from exc
        yield


def _space(roots, state_dir, before, after):
    # Each filesystem must have room for its own staging and backup files.
    required = {}

    def reserve(directory, size):
        dev = directory.stat().st_dev
        amount = required.get(dev, 0) + size
        if shutil.disk_usage(directory).free < amount:
            raise InvalidSet("Espaço insuficiente. Nenhum save foi substituído.")
        required[dev] = amount

    reserve(state_dir, sum(f["size"] for f in (before or {}).get("files", [])) + 65536)
    for item in after["files"]:
        reserve(roots[item["root"]], item["size"] + 4096)


class OfflineError(ConnectionError):
    """A transient transport failure. Never treat an HTTP denial as an empty cloud."""


class _Reply:
    def __init__(self, response):
        self.raw = response

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.raw.close()

    def json(self):
        with self.raw:
            data = self.raw.read(1024 * 1024 + 1)
        if len(data) > 1024 * 1024:
            raise InvalidSet("Resposta acima do limite.")
        return json.loads(data)


def _fail_scan(error):
    raise error


def _local_devices():
    """Use an unchanged-file shortcut only on known local, fine-grained filesystems."""
    try:
        devices = set()
        for line in Path("/proc/self/mountinfo").read_text().splitlines():
            meta, fs = line.split(" - ", 1)
            if fs.split()[0] in {"ext4", "xfs", "btrfs", "tmpfs"}:
                major, minor = meta.split()[2].split(":")
                devices.add(os.makedev(int(major), int(minor)))
        return devices
    except (OSError, ValueError, IndexError):
        return set()


def _fingerprint(roots):
    """Advisory fast path for an already acknowledged, unchanged revision only."""
    devices = _local_devices()
    entries = []
    try:
        boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        for root, directory in roots.items():
            if directory.is_symlink() or not directory.is_dir():
                return None
            for parent, dirs, names in os.walk(directory, onerror=_fail_scan):
                if any((Path(parent) / name).is_symlink() for name in dirs):
                    return None
                for name in names:
                    source = Path(parent) / name
                    st = source.lstat()
                    if (
                        st.st_dev not in devices
                        or not stat.S_ISREG(st.st_mode)
                        or st.st_nlink != 1
                        or st.st_ctime_ns % 1_000_000 == 0
                        or st.st_ctime_ns >= time.time_ns() - 10_000_000
                        or not os.access(source, os.R_OK)
                        or len(entries) >= MAX_FILES
                    ):
                        return None
                    entries.append(
                        [
                            root,
                            source.relative_to(directory).as_posix(),
                            st.st_dev,
                            st.st_ino,
                            st.st_ctime_ns,
                            st.st_mtime_ns,
                            st.st_size,
                        ]
                    )
        if entries and boot:
            return hashlib.sha256(json.dumps([boot, sorted(entries)]).encode()).hexdigest()
    except (OSError, ValueError):
        pass
    return None


def _capture(roots, destination=None):
    """Read every managed file. Fail closed on inaccessible or unstable input."""
    entries = []
    total = 0
    for root, directory in roots.items():
        if not directory.is_dir() or directory.is_symlink():
            raise InvalidSet("Raiz indisponível.")
        for parent, dirs, names in os.walk(directory, onerror=_fail_scan):
            if any((Path(parent) / name).is_symlink() for name in dirs):
                raise InvalidSet("Link simbólico na pasta de save.")
            for name in names:
                source = Path(parent) / name
                rel = source.relative_to(directory).as_posix()
                before = source.lstat()
                if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
                    raise InvalidSet("Arquivo especial ou compartilhado.")
                total += before.st_size
                if total > MAX_BYTES or len(entries) >= MAX_FILES:
                    raise InvalidSet("Limite do piloto excedido.")
                digest = hashlib.sha256()
                with ExitStack() as stack:
                    src = stack.enter_context(source.open("rb"))
                    if destination:
                        path = destination / root / rel
                        path.parent.mkdir(parents=True, exist_ok=True)
                        dest = stack.enter_context(path.open("xb"))
                    for chunk in iter(lambda: src.read(BLOCK), b""):
                        digest.update(chunk)
                        if src.tell() > before.st_size:
                            raise InvalidSet("Save em gravação.")
                        if destination:
                            dest.write(chunk)
                    if destination:
                        dest.flush()
                        os.fsync(dest.fileno())
                    after = source.lstat()
                    if (
                        src.tell() != before.st_size
                        or before.st_ctime_ns != after.st_ctime_ns
                        or not os.path.samestat(before, after)
                        or not os.path.samestat(before, os.fstat(src.fileno()))
                    ):
                        raise InvalidSet("Save alterado durante a leitura.")
                entries.append(
                    {
                        "root": root,
                        "path": rel,
                        "size": before.st_size,
                        "sha256": digest.hexdigest(),
                    }
                )
    if not entries:
        return None
    snapshot = parse_manifest(
        json.dumps(
            {
                "schema": 1,
                "operation": str(uuid4()),
                "base": None,
                "roots": list(roots),
                "files": entries,
                "deleted": [],
            }
        )
    )
    return snapshot


def _identity(snapshot):
    return content_id(snapshot) if snapshot else None


def _paths(snapshot):
    return {(f["root"], f["path"]) for f in snapshot["files"]} if snapshot else set()


def _replace(source, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as tmp:
        tmp_path = Path(tmp.name)
        try:
            with source.open("rb") as src:
                shutil.copyfileobj(src, tmp, BLOCK)
            tmp.flush()
            os.fsync(tmp.fileno())
            os.replace(tmp_path, target)
            _sync_directory(target.parent)
        finally:
            tmp_path.unlink(missing_ok=True)


def _recover(roots, state_dir):
    """Finish a complete swap or restore the verified prior tree under the session locks."""
    marker = state_dir / "restore.json"
    if not marker.exists():
        return
    record = json.loads(marker.read_text())
    if record.get("roots") != {k: str(v) for k, v in roots.items()}:
        raise InvalidSet("Confira as pastas originais antes de recuperar.")
    before = parse_manifest(json.dumps(record["before"])) if record["before"] else None
    after = parse_manifest(json.dumps(record["after"]))
    if not _paths(before) <= _paths(after) or set(after["roots"]) != set(roots):
        raise InvalidSet("Manifesto de recuperação incompatível.")
    current = _capture(roots)
    if _identity(current) not in (_identity(before), _identity(after)):
        backup = Path(record["backup"])
        if backup.resolve().parent != (state_dir / "backups").resolve() or backup.is_symlink():
            raise InvalidSet("Pasta de backup inválida.")
        saved = _capture({key: backup / key for key in roots})
        if _identity(saved) != _identity(before):
            raise InvalidSet("O backup não confere. Restauração suspensa.")

        def index(snapshot):
            return {(f["root"], f["path"]): f for f in snapshot["files"]} if snapshot else {}

        old, new, actual = map(index, (before, after, current))
        if not old.keys() <= actual.keys() or any(
            entry not in (old.get(key), new.get(key)) for key, entry in actual.items()
        ):
            raise InvalidSet("Mudança externa durante a restauração. Confira o backup.")
        for (root, path), entry in actual.items():
            original = old.get((root, path))
            if entry == original:
                continue
            target = local_path(roots, root, path)
            if original:
                _replace(backup / root / path, target)
            else:
                target.unlink()
                _sync_directory(target.parent)
        if _identity(_capture(roots)) != _identity(before):
            raise InvalidSet("Falha ao conferir o conjunto recuperado.")
    marker.unlink()
    _sync_directory(state_dir)


def _apply(roots, state_dir, before, after, incoming):
    """Never remove an unlisted slot. Preserve a recovery marker across abrupt exits."""
    if not _paths(before) <= _paths(after):
        raise InvalidSet("Exclusão requer recuperação assistida.")
    _space(roots, state_dir, before, after)
    targets = {(r, p): local_path(roots, r, p) for r, p in _paths(after)}
    if any(dest.exists() and not dest.is_file() for dest in targets.values()):
        raise InvalidSet("Um destino de save está ocupado.")
    backup = state_dir / "backups" / str(uuid4())
    backup.mkdir(parents=True, mode=0o700)
    for key in roots:
        (backup / key).mkdir()
    observed = _capture(roots, backup)
    if _identity(observed) != _identity(before):
        raise InvalidSet("Save local mudou antes da restauração.")
    marker = state_dir / "restore.json"
    for directory, _, _ in os.walk(backup, topdown=False):
        _sync_directory(directory)
    _sync_directory(backup.parent)
    _atomic_write_json(
        marker,
        {
            "backup": str(backup),
            "before": before,
            "after": after,
            "roots": {k: str(v) for k, v in roots.items()},
        },
    )
    try:
        for (root, path), target in sorted(targets.items()):
            _replace(incoming / root / path, target)
        if _identity(_capture(roots)) != content_id(after):
            raise InvalidSet("Conjunto local não confere após restauração.")
    except Exception:
        _recover(roots, state_dir)
        raise
    marker.unlink()
    _sync_directory(state_dir)


class LinuxSaveSet:
    """One account, endpoint and dedicated state directory per installation."""

    def __init__(self, endpoint: str, token: str, roots: dict[str, Path], state_dir: Path):
        url = urlsplit(endpoint)
        if (
            url.scheme != "https"
            and not (url.scheme == "http" and url.hostname in ("127.0.0.1", "::1"))
            or not url.hostname
            or url.username
            or url.fragment
            or url.query
            or not url.path.endswith(("/raw-v1/", "/retroarch-sram-v1/", "/jksv-v1/"))
            or not token
        ):
            raise InvalidSet("Endpoint do piloto inválido.")
        self.endpoint = endpoint
        self.roots = resolve_roots(roots)
        self.state_dir = state_dir.resolve()
        if not roots or any(
            self.state_dir.is_relative_to(path) or path.is_relative_to(self.state_dir)
            for path in self.roots.values()
        ):
            raise InvalidSet("Use raízes de save separadas da pasta de estado.")
        self.state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.state_file = self.state_dir / "state.json"
        self.token = token
        self.url = url
        self.expected = None
        self.http = None

    def close(self):
        if self.http is not None:
            self.http.close()
            self.http = None

    def _request(self, method, suffix="", *, headers=None, data=None, body=None):
        if self.http is None:
            transport = (
                http.client.HTTPSConnection
                if self.url.scheme == "https"
                else http.client.HTTPConnection
            )
            self.http = transport(self.url.hostname, self.url.port, timeout=10)
        header = {"Authorization": "Bearer " + self.token, **(headers or {})}
        if body is not None:
            data = json.dumps(body).encode()
            header["Content-Type"] = "application/json"
        elif data is not None:
            header["Content-Length"] = str(os.fstat(data.fileno()).st_size)
        try:
            self.http.request(method, self.url.path + suffix, body=data, headers=header)
            response = self.http.getresponse()
        except (OSError, http.client.HTTPException) as exc:
            self.close()
            raise OfflineError("Servidor indisponível.") from exc
        if response.status != 200:
            response.close()
            self.close()
            if response.status == 409:
                raise InvalidSet("Publicação em conflito. Confira o histórico antes de continuar.")
            if response.status in (408, 429, 502, 503, 504):
                raise OfflineError("Servidor temporariamente indisponível.")
            raise InvalidSet(f"Operação indisponível (HTTP {response.status}).")
        return _Reply(response)

    def _head(self):
        suffix = ""
        if self.state_file.exists():
            pending = json.loads(self.state_file.read_text()).get("pending")
            if pending:
                suffix = "?operation=" + str(UUID(pending["operation"]))
        info = self._request("GET", suffix).json()
        if self.expected and self.expected != (info["set"], info["device"]):
            raise InvalidSet("Conta ou aparelho divergente. Confira o pareamento.")
        if info["schema"] != 1:
            raise InvalidSet("Versão incompatível.")
        head = info["head"]
        if head:
            receipt = head["receipt"]
            parsed = parse_manifest(json.dumps(head["manifest"]))
            validate_format(self.url.path.split("/")[-2], parsed)
            if (
                not receipt["accepted"]
                or receipt["set"] != info["set"]
                or receipt["operation"] != parsed["operation"]
                or receipt["revision"] != str(UUID(receipt["revision"]))
                or receipt["head_at_decision"] != receipt["revision"]
                or receipt["content_id"] != content_id(parsed)
                or parsed["roots"] != sorted(self.roots)
            ):
                raise InvalidSet("Revisão remota incompatível.")
            head["manifest"] = parsed
        return info

    def _publish(self, snapshot, stage, info):
        boundary = uuid4().hex
        # Spool multipart content without loading the full save into RAM.
        with tempfile.TemporaryFile() as body:
            body.write(
                f'--{boundary}\r\nContent-Disposition: form-data; name="manifest"\r\n\r\n'.encode()
            )
            body.write(json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")).encode())
            body.write(
                f"\r\n--{boundary}\r\nContent-Disposition: form-data; "
                'name="payload"; filename="set.bin"\r\n\r\n'.encode()
            )
            for root, path in sorted(_paths(snapshot)):
                with (stage / root / path).open("rb") as src:
                    shutil.copyfileobj(src, body, BLOCK)
            body.write(f"\r\n--{boundary}--\r\n".encode())
            body.seek(0)
            receipt = self._request(
                "POST",
                data=body,
                headers={
                    "Content-Type": f"multipart/form-data; boundary={boundary}",
                },
            ).json()["receipt"]
        if (
            not receipt["accepted"]
            or receipt["operation"] != snapshot["operation"]
            or receipt["set"] != info["set"]
            or receipt["device"] != info["device"]
            or receipt["content_id"] != content_id(snapshot)
            or receipt["revision"] != str(UUID(receipt["revision"]))
            or receipt["revision"] != receipt["head_at_decision"]
        ):
            raise InvalidSet("Recibo inválido.")
        return receipt

    def _download(self, head, stage):
        revision = head["receipt"]["revision"]
        with self._request(
            "GET",
            f"revisions/{revision}/payload/",
            headers={"Accept-Encoding": "identity"},
        ) as response:
            for entry in head["manifest"]["files"]:
                dest = stage / entry["root"] / entry["path"]
                dest.parent.mkdir(parents=True, exist_ok=True)
                remaining = entry["size"]
                digest = hashlib.sha256()
                with dest.open("xb") as out:
                    while remaining:
                        data = response.raw.read(min(remaining, BLOCK))
                        if not data:
                            raise InvalidSet("Transferência incompleta.")
                        remaining -= len(data)
                        digest.update(data)
                        out.write(data)
                if digest.hexdigest() != entry["sha256"]:
                    raise InvalidSet("Conteúdo remoto diferente do manifesto.")
            if response.raw.read(1):
                raise InvalidSet("Dados inesperados após o último arquivo.")

    @contextmanager
    def _session(self):
        with ExitStack() as stack:
            stack.enter_context(_state_lock(self.state_dir))
            for root in sorted(self.roots.values()):
                fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                stack.callback(os.close, fd)
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            _recover(self.roots, self.state_dir)
            yield

    def sync(self):
        with self._session():
            return self._compare()

    def run_session(self, play):
        """The launcher must wait for the actual game process, including its children."""
        with self._session():
            before = self._compare()
            if before in ("conflict", "defer"):
                return before
            play()
            return self._compare()

    def _compare(self, reviewed=None):
        with tempfile.TemporaryDirectory(dir=self.state_dir) as tmp:
            return self._sync_locked(Path(tmp), reviewed)

    def _sync_locked(self, stage, reviewed=None):
        info = self._head()
        binding = {
            "url": self.endpoint,
            "set": info["set"],
            "device": info["device"],
            "roots": {name: str(path) for name, path in self.roots.items()},
        }
        if self.state_file.exists():
            state = json.loads(self.state_file.read_text())
            if state["binding"] != binding:
                raise InvalidSet("Vínculo alterado. Revise o perfil antes de continuar.")
        else:
            state = {"binding": binding, "base": None}
            _atomic_write_json(self.state_file, state)
        base = state["base"]
        head = info["head"]
        journal = self.state_dir / "choice.json"
        if journal.is_file() and head:
            choice = json.loads(journal.read_text())
            receipt = head["receipt"]
            if (
                choice["binding"] == binding
                and receipt["device"] == info["device"]
                and choice["operation"] == receipt["operation"]
                and choice["selected"] == receipt["content_id"]
            ):
                _atomic_write_json(
                    self.state_dir / "undo.json",
                    {
                        "winner": receipt,
                        "binding": binding,
                        "content": choice["content"],
                        "folder": choice["folder"],
                    },
                )
                journal.unlink()
                _sync_directory(self.state_dir)
        if reviewed and (not head or head["receipt"] != reviewed[0]):
            return "defer"
        confirmed = not reviewed and head and head["confirmed_here"] and head["receipt"] == base
        fingerprint = _fingerprint(self.roots) if confirmed else None
        if fingerprint and fingerprint == state.get("fingerprint") and not state.get("pending"):
            return "confirm"
        local = _capture(self.roots)
        local_id = _identity(local)
        if local:
            validate_format(self.url.path.split("/")[-2], local)
        pending = state.get("pending")
        recovered = info.get("operation_receipt")
        if pending and recovered and not reviewed:
            if (
                recovered["device"] != info["device"]
                or recovered["set"] != info["set"]
                or recovered["operation"] != pending["operation"]
                or recovered["content_id"] != pending["content"]
                or recovered["revision"] != str(UUID(recovered["revision"]))
            ):
                raise InvalidSet("Recibo da operação pendente incompatível.")
            if recovered["accepted"] and recovered["head_at_decision"] == recovered["revision"]:
                # The server committed our snapshot before the reply was lost. This is
                # the common ancestor even if both players have since made new progress.
                base = recovered
                _atomic_write_json(self.state_file, {"binding": binding, "base": base})
        if reviewed and local_id != reviewed[1]:
            return "defer"
        remote_id = head["receipt"]["content_id"] if head else None
        action = decide(
            base=base["content_id"] if base else None,
            local=local_id,
            remote=remote_id,
            readable=True,
            same_binding=True,
            playing=False,
        )
        if action in ("wait", "defer", "conflict"):
            return action
        if action == "publish":
            if not info["uploads_enabled"] or (
                head and not _paths(head["manifest"]) <= _paths(local)
            ):
                return "defer"
            snapshot = _capture(self.roots, stage)
            if _identity(snapshot) != local_id:
                raise InvalidSet("Save mudou durante a captura.")
            pending = state.get("pending")
            snapshot["base"] = head["receipt"]["revision"] if head else None
            if pending and pending["content"] == local_id and pending["base"] == snapshot["base"]:
                snapshot["operation"] = pending["operation"]
            state["pending"] = {
                "content": local_id,
                "base": snapshot["base"],
                "operation": snapshot["operation"],
            }
            _atomic_write_json(self.state_file, state)
            receipt = self._publish(snapshot, stage, info)
        else:
            receipt = head["receipt"]
            if action == "apply":
                if remote_id == "deleted" or not _paths(local) <= _paths(head["manifest"]):
                    return "conflict"
                _space(self.roots, self.state_dir, local, head["manifest"])
                self._download(head, stage)
                current = self._head()
                if not current["head"] or current["head"]["receipt"] != receipt:
                    return "defer"
                _apply(self.roots, self.state_dir, local, head["manifest"], stage)
        if action == "publish" and _identity(_capture(self.roots)) != receipt["content_id"]:
            raise InvalidSet("Alteração local antes da confirmação.")
        if action == "confirm" and confirmed:
            if fingerprint and fingerprint == _fingerprint(self.roots):
                _atomic_write_json(
                    self.state_file,
                    {
                        "binding": binding,
                        "base": receipt,
                        "fingerprint": fingerprint,
                    },
                )
            return "confirm"
        _atomic_write_json(self.state_file, {"binding": binding, "base": receipt})
        revision = receipt["revision"]
        ack = self._request(
            "POST", f"revisions/{revision}/confirm/", body={"content_id": receipt["content_id"]}
        ).json()
        if not ack["ok"] or ack["revision"] != revision or ack["device"] != info["device"]:
            raise InvalidSet("Confirmação de aparelho inválida.")
        latest = self._head()["head"]
        if not latest or latest["receipt"] != receipt or not latest["confirmed_here"]:
            return "defer"
        return action
