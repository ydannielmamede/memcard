"""Review, resolve and undo a divergence between two dedicated installations."""

import hashlib
import json
import os
import tempfile
from pathlib import Path
from uuid import UUID, uuid4

from .contract import InvalidSet, decide, validate_format
from .linux import _apply, _atomic_write_json, _capture, _identity, _paths, _sync_directory


def _review(client):
    info = client._head()
    head = info["head"]
    if not head or not client.state_file.is_file():
        raise InvalidSet("Sincronize uma vez para conferir a base.")
    state = json.loads(client.state_file.read_text())
    binding = {
        "url": client.endpoint,
        "set": info["set"],
        "device": info["device"],
        "roots": {key: str(path) for key, path in client.roots.items()},
    }
    if state["binding"] != binding:
        raise InvalidSet("O vínculo mudou.")
    local = _capture(client.roots)
    remote = head["manifest"]
    if not local or _paths(local) != _paths(remote):
        raise InvalidSet("Os arquivos das versões diferem. Revise as pastas e os backups.")
    validate_format(client.url.path.split("/")[-2], local)
    receipt = head["receipt"]
    base = state["base"]
    decision = decide(
        base=base["content_id"] if base else None,
        local=_identity(local),
        remote=_identity(remote),
        readable=True,
        same_binding=True,
        playing=False,
    )
    undo_path = client.state_dir / "undo.json"
    undo = json.loads(undo_path.read_text()) if undo_path.is_file() else None
    can_undo = bool(
        decision == "confirm"
        and undo
        and undo["winner"] == base == receipt
        and head["confirmed_here"]
        and undo["binding"] == binding
    )
    stamp = [binding, base, receipt, _identity(local), undo if can_undo else None]
    review = {
        "review": hashlib.sha256(json.dumps(stamp, sort_keys=True).encode()).hexdigest(),
        "local": info["device"],
        "remote": receipt["device"],
        "remote_name": head.get("device_name"),
        "uploaded": head.get("created_at"),
        "confirmed_at": head.get("confirmed_at"),
        "confirmed_here": head["confirmed_here"] and base == receipt and decision == "confirm",
        "pending": bool(state.get("pending")),
        "format": client.url.path.split("/")[-2],
        "revision": receipt["revision"],
        "action": decision,
        "undo": can_undo,
        "local_modified": max((client.roots[k] / p).stat().st_mtime for k, p in _paths(local)),
        "local_bytes": sum(f["size"] for f in local["files"]),
        "remote_bytes": sum(f["size"] for f in remote["files"]),
    }
    return review, info, local, binding, undo


def review_set(client):
    with client._session():
        return _review(client)[0]


def _preserve_choice(client, choice, head, local):
    directory = client.state_dir / "alternatives" / str(uuid4())
    directory.mkdir(mode=0o700, parents=True)
    for key in client.roots:
        (directory / key).mkdir()
    if choice == "local":
        client._download(head, directory)
        losing = head["manifest"]
    else:
        losing = local
        _capture(client.roots, directory)
    saved = _capture({key: directory / key for key in client.roots})
    if _identity(saved) != _identity(losing):
        raise InvalidSet("A versão alternativa mudou. Compare novamente.")
    for parent, _, names in os.walk(directory, topdown=False):
        for name in names:
            with open(os.path.join(parent, name), "rb") as source:
                os.fsync(source.fileno())
        _sync_directory(parent)
    _sync_directory(directory.parent)

    return directory, losing


def choose_set(client, choice, expected):
    """Never select by timestamp. Refuse changes to the local tree or the server head."""
    with client._session():
        review, info, local, binding, undo = _review(client)
        if not expected or review["review"] != expected:
            raise InvalidSet("As versões mudaram. Compare novamente.")
        head = info["head"]
        receipt = head["receipt"]
        if not info["uploads_enabled"]:
            raise InvalidSet("O servidor está em modo de leitura.")
        undo_file = client.state_dir / "undo.json"
        if choice == "undo" and review["undo"]:
            directory = client.state_dir / "alternatives" / str(UUID(undo["folder"]))
            if directory.is_symlink() or directory.parent.is_symlink():
                raise InvalidSet("Diretório de recuperação inválido.")
            restored = _capture({key: directory / key for key in client.roots})
            if _identity(restored) != undo["content"] or _paths(restored) != _paths(local):
                raise InvalidSet("A cópia para desfazer não confere.")
            if _review(client)[0]["review"] != expected:
                raise InvalidSet("A revisão mudou. Confira o histórico.")
            # The verified winner is still the common base. A concurrent upload
            # after this point is handled by the regular three-way comparison.
            _apply(client.roots, client.state_dir, local, restored, directory)
            result = client._compare(reviewed=(receipt, _identity(restored)))
            if result in ("confirm", "publish"):
                undo_file.unlink()
                _sync_directory(client.state_dir)
            return result
        if choice not in ("local", "remote") or review["action"] != "conflict":
            raise InvalidSet("Esta escolha não está disponível para a revisão atual.")

        directory, losing = _preserve_choice(client, choice, head, local)
        with tempfile.TemporaryDirectory(dir=client.state_dir) as tmp:
            stage = Path(tmp)
            if choice == "local":
                selected = _capture(client.roots, stage)
                if _identity(selected) != _identity(local):
                    raise InvalidSet("O progresso local mudou.")
                selected["base"] = receipt["revision"]
            else:
                client._download(head, stage)
            if _review(client)[0]["review"] != expected:
                raise InvalidSet("A revisão mudou. Compare novamente.")
            if choice == "local":
                _prepare_undo(client, binding, directory, losing, selected)
                winner = client._publish(selected, stage, info)
            else:
                _apply(client.roots, client.state_dir, local, head["manifest"], stage)
                winner = receipt
            _atomic_write_json(
                undo_file,
                {
                    "binding": binding,
                    "folder": directory.name,
                    "content": _identity(losing),
                    "winner": winner,
                },
            )
            (client.state_dir / "choice.json").unlink(missing_ok=True)
            if _identity(_capture(client.roots)) != winner["content_id"]:
                return "defer"
            if client._head()["head"]["receipt"] != winner:
                return "defer"
            return client._compare(reviewed=(winner, winner["content_id"]))


def _prepare_undo(client, binding, directory, losing, selected):
    # The receipt may be lost after a successful POST. Only a matching published
    # operation on this device will make its alternative available to the UI.
    _atomic_write_json(
        client.state_dir / "choice.json",
        {
            "binding": binding,
            "folder": directory.name,
            "content": _identity(losing),
            "operation": selected["operation"],
            "selected": _identity(selected),
        },
    )


def _candidate_roots(client, source):
    if not source.is_absolute() or source.is_symlink() or not source.is_dir():
        raise InvalidSet("Selecione uma pasta externa com os saves já extraídos.")
    source = source.resolve(strict=True)
    for active in (client.state_dir, *client.roots.values()):
        if source.is_relative_to(active) or active.is_relative_to(source):
            raise InvalidSet("Use uma cópia separada dos saves e do estado do MemCard.")
    if len(client.roots) == 1:
        return {next(iter(client.roots)): source}
    if {path.name for path in source.iterdir()} != set(client.roots):
        raise InvalidSet("Confira as subpastas da cópia externa. As raízes precisam coincidir.")
    return {name: source / name for name in client.roots}


def import_candidate(client, source, expected=None):
    """Explicit import of a complete, read-only local or mounted WebDAV snapshot."""
    with client._session(), tempfile.TemporaryDirectory(dir=client.state_dir) as tmp:
        review, info, local, binding, _ = _review(client)
        if not review["confirmed_here"] or review["pending"] or not info["uploads_enabled"]:
            raise InvalidSet("Sincronize o conjunto e resolva as pendências antes de importar.")
        roots = _candidate_roots(client, source)
        stage = Path(tmp)
        candidate = _capture(roots, stage if expected is not None else None)
        if _paths(candidate) != _paths(local):
            raise InvalidSet(
                "A cópia precisa conter exatamente os arquivos do conjunto confirmado."
            )
        identity = _identity(candidate)
        if identity == _identity(local):
            raise InvalidSet("Esta cópia já está sincronizada.")
        stamp = [review["review"], str(source.resolve()), identity]
        key = hashlib.sha256(json.dumps(stamp).encode()).hexdigest()
        if expected is None:
            return {
                "review": key,
                "files": len(candidate["files"]),
                "bytes": sum(row["size"] for row in candidate["files"]),
                "changed": sum(
                    a != b for a, b in zip(local["files"], candidate["files"], strict=True)
                ),
            }
        if key != expected:
            raise InvalidSet("A cópia ou o conjunto mudou. Compare novamente.")
        head = info["head"]
        directory, losing = _preserve_choice(client, "remote", head, local)
        if (
            _identity(_capture(roots)) != identity
            or _review(client)[0]["review"] != review["review"]
        ):
            raise InvalidSet("As versões mudaram. Compare novamente.")
        candidate["base"] = head["receipt"]["revision"]
        _prepare_undo(client, binding, directory, losing, candidate)
        receipt = client._publish(candidate, stage, info)
        # Reuse the regular download and recovery journal. The external directory
        # is never a live save root, even while the client is offline.
        result = client._compare(reviewed=(receipt, _identity(local)))
        if result != "apply":
            raise InvalidSet("Importação publicada. Confira a revisão antes de continuar.")
        return result
