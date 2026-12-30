"""Opt-in Linux pilot for dedicated raw save directories. No legacy fallback."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import shutil
import stat
import tempfile
from contextlib import ExitStack, contextmanager
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import requests

from ..services.save_set import (
    MAX_BYTES,
    MAX_FILES,
    InvalidSet,
    content_id,
    decide,
    local_path,
    parse_manifest,
    resolve_roots,
)
from .pc_save_sync import _atomic_write_json, acquire_game_lock

BLOCK = 128 * 1024


def _fail_scan(error):
    raise error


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
        finally:
            tmp_path.unlink(missing_ok=True)


def _apply(roots, state_dir, before, after, incoming):
    """Never remove an unlisted slot. Preserve a recovery marker across abrupt exits."""
    if not _paths(before) <= _paths(after):
        raise InvalidSet("Exclusão requer recuperação assistida.")
    targets = {(r, p): local_path(roots, r, p) for r, p in _paths(after)}
    if any(dest.exists() and not dest.is_file() for dest in targets.values()):
        raise InvalidSet("Um destino de save está ocupado.")
    backup = state_dir / "backups" / str(uuid4())
    backup.mkdir(parents=True, mode=0o700)
    observed = _capture(roots, backup)
    if _identity(observed) != _identity(before):
        raise InvalidSet("Save local mudou antes da restauração.")
    marker = state_dir / "restore.json"
    _atomic_write_json(marker, {"backup": str(backup), "before": before, "after": after})
    changed = []
    try:
        for (root, path), target in sorted(targets.items()):
            _replace(incoming / root / path, target)
            changed.append((root, path))
        if _identity(_capture(roots)) != content_id(after):
            raise InvalidSet("Conjunto local não confere após restauração.")
    except Exception:
        for root, path in reversed(changed):
            target = local_path(roots, root, path)
            original = backup / root / path
            if original.exists():
                _replace(original, target)
            else:
                target.unlink()
        if _identity(_capture(roots)) == _identity(before):
            marker.unlink()
        raise
    marker.unlink()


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
            or not url.path.endswith("/raw-v1/")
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
        self.http = requests.Session()
        self.http.trust_env = False
        self.http.headers.update(Authorization=f"Bearer {token}")

    def _request(self, method, suffix="", **kwargs):
        response = self.http.request(
            method, self.endpoint + suffix, timeout=(5, 30), allow_redirects=False, **kwargs
        )
        if response.status_code != 200:
            response.close()
            if response.status_code == 409:
                raise InvalidSet("Publicação em conflito. Confira o histórico antes de continuar.")
            raise InvalidSet(f"Operação indisponível (HTTP {response.status_code}).")
        return response

    def _head(self):
        info = self._request("GET").json()
        if info["schema"] != 1:
            raise InvalidSet("Versão incompatível.")
        head = info["head"]
        if head:
            receipt = head["receipt"]
            parsed = parse_manifest(json.dumps(head["manifest"]))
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
        # requests' files= API buffers the entire upload. Stream a seekable body instead.
        with tempfile.TemporaryFile() as body:
            body.write(
                f'--{boundary}\r\nContent-Disposition: form-data; name="manifest"\r\n\r\n'.encode()
            )
            body.write(json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")).encode())
            body.write(
                f'\r\n--{boundary}\r\nContent-Disposition: form-data; name="payload"; filename="set.bin"\r\n\r\n'.encode()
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
            stream=True,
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
            stack.enter_context(acquire_game_lock(self.state_dir, "save-set", timeout_s=0))
            for root in sorted(self.roots.values()):
                fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                stack.callback(os.close, fd)
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if (self.state_dir / "restore.json").exists():
                raise InvalidSet("Restauração interrompida. Confira restore.json e o backup.")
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

    def _compare(self):
        with tempfile.TemporaryDirectory(dir=self.state_dir) as tmp:
            return self._sync_locked(Path(tmp))

    def _sync_locked(self, stage):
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
        local = _capture(self.roots)
        local_id = _identity(local)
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
                self._download(head, stage)
                current = self._head()
                if not current["head"] or current["head"]["receipt"] != receipt:
                    return "defer"
                _apply(self.roots, self.state_dir, local, head["manifest"], stage)
        if action == "publish" and _identity(_capture(self.roots)) != receipt["content_id"]:
            raise InvalidSet("Alteração local antes da confirmação.")
        if action == "confirm" and head["confirmed_here"] and base == receipt:
            return "confirm"
        _atomic_write_json(self.state_file, {"binding": binding, "base": receipt})
        revision = receipt["revision"]
        ack = self._request(
            "POST", f"revisions/{revision}/confirm/", json={"content_id": receipt["content_id"]}
        ).json()
        if not ack["ok"] or ack["revision"] != revision or ack["device"] != info["device"]:
            raise InvalidSet("Confirmação de aparelho inválida.")
        latest = self._head()["head"]
        return action if latest and latest["receipt"] == receipt else "defer"
