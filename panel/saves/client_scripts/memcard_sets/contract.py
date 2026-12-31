"""Portable save-set v1 contract. No filesystem writes or Django dependencies."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from uuid import UUID

FORMATS = frozenset({"raw-v1", "retroarch-sram-v1", "jksv-v1"})
MAX_BYTES = 64 * 1024 * 1024
MAX_FILES = 512
MAX_MANIFEST = 256 * 1024
_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
_RESERVED = re.compile(r"(con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])", re.I)


class InvalidSet(ValueError):
    pass


def decide(
    *,
    base: str | None,
    local: str | None,
    remote: str | None,
    readable: bool,
    same_binding: bool,
    playing: bool,
) -> str:
    """Compare verified content IDs. Only an explicit tombstone means deleted."""
    if not readable or not same_binding or playing:
        return "defer"
    if local is None or remote is None:
        if base is not None or "deleted" in (local, remote):
            return "defer"
        if local == remote:
            return "wait"
    if local == remote:
        return "confirm"
    if base == "deleted":
        return "conflict"
    if local == base:
        return "apply"
    if remote == base:
        return "publish"
    return "conflict"


def _identifier(value: str) -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise InvalidSet("Identificador inválido.")
    return value


def _uuid(value: str) -> str:
    try:
        if isinstance(value, str) and str(UUID(value)) == value and UUID(value).int:
            return value
    except ValueError:
        pass
    raise InvalidSet("Identificador de revisão ou operação inválido.")


def _path(value: str) -> str:
    if (
        not isinstance(value, str)
        or not value
        or len(value) > 1024
        or value.count("/") >= 32
        or unicodedata.normalize("NFC", value) != value
    ):
        raise InvalidSet("Caminho relativo inválido.")
    for part in value.split("/"):
        if (
            not part
            or part.endswith((" ", "."))
            or _RESERVED.fullmatch(part.split(".")[0].strip())
            or any(c in '\\:*?"<>|' or unicodedata.category(c).startswith("C") for c in part)
            or len(part.encode()) > 255
        ):
            raise InvalidSet("Componente de caminho incompatível.")
    return value


def _digest(data: dict) -> str:
    encoded = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode()).hexdigest()


@dataclass(frozen=True)
class Binding:
    account: int
    game: int
    player: str
    profile: str
    format: str

    def __post_init__(self):
        if any(type(key) is not int or key <= 0 for key in (self.account, self.game)):
            raise InvalidSet("Conta ou jogo inválido.")
        _identifier(self.player)
        _identifier(self.profile)
        if not isinstance(self.format, str) or self.format not in FORMATS:
            raise InvalidSet("Formato de save não suportado.")

    @property
    def key(self) -> str:
        return _digest(vars(self))


def resolve_roots(roots: dict[str, Path]) -> dict[str, Path]:
    """Base directories are selected locally. Never put physical paths on the wire."""
    resolved = {}
    for name, path in roots.items():
        _identifier(name)
        directory = path.resolve(strict=True)
        if not directory.is_dir() or any(
            directory.is_relative_to(other) or other.is_relative_to(directory)
            for other in resolved.values()
        ):
            raise InvalidSet("Raízes inválidas ou sobrepostas.")
        resolved[name] = directory
    return resolved


def local_path(roots: dict[str, Path], root: str, path: str) -> Path:
    if root not in roots:
        raise InvalidSet("Raiz sem vínculo local.")
    dest = roots[root]
    for part in PurePosixPath(_path(path)).parts:
        dest = dest / part
        if dest.is_symlink():
            raise InvalidSet("Link simbólico no caminho do save.")
    return dest


def _unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise InvalidSet("Campo repetido no manifesto.")
        result[key] = value
    return result


def parse_manifest(raw: str) -> dict:
    if not isinstance(raw, str) or len(raw.encode()) > MAX_MANIFEST:
        raise InvalidSet("Manifesto ausente ou grande demais.")
    try:
        data = json.loads(raw, object_pairs_hook=_unique_keys)
    except (ValueError, RecursionError) as exc:
        raise InvalidSet("JSON inválido ou ambíguo.") from exc
    fields = {"schema", "operation", "base", "roots", "files", "deleted"}
    if (
        not isinstance(data, dict)
        or set(data) != fields
        or type(data["schema"]) is not int
        or data["schema"] != 1
    ):
        raise InvalidSet("Versão ou campos inválidos.")
    _uuid(data["operation"])
    if data["base"] is not None:
        _uuid(data["base"])
    roots, files, deleted = data["roots"], data["files"], data["deleted"]
    if not isinstance(roots, list) or not 1 <= len(roots) <= 16:
        raise InvalidSet("Informe de uma a dezesseis raízes.")
    if len({_identifier(root) for root in roots}) != len(roots):
        raise InvalidSet("Raiz repetida.")
    if (
        not isinstance(files, list)
        or not isinstance(deleted, list)
        or not 1 <= len(files) + len(deleted) <= MAX_FILES
        or (deleted and not data["base"])
    ):
        raise InvalidSet("Lista de arquivos ou exclusões inválida.")

    total = 0
    leaves = set()
    spellings = {}
    sizes = {}
    for entries, keys in ((files, {"root", "path", "size", "sha256"}), (deleted, {"root", "path"})):
        for entry in entries:
            if not isinstance(entry, dict) or set(entry) != keys or entry["root"] not in roots:
                raise InvalidSet("Entrada ou raiz desconhecida.")
            path = _path(entry["path"])
            prefix = entry["root"]
            for part in path.split("/"):
                prefix += "/" + part
                folded = unicodedata.normalize("NFC", prefix.casefold())
                if spellings.setdefault(folded, prefix) != prefix:
                    raise InvalidSet("Colisão de nomes em sistemas sem distinção de caixa.")
            if prefix in leaves:
                raise InvalidSet("Caminho repetido.")
            leaves.add(prefix)
            if entries is files:
                size, digest = entry["size"], entry["sha256"]
                if (
                    type(size) is not int
                    or size < 0
                    or not isinstance(digest, str)
                    or not re.fullmatch("[0-9a-f]{64}", digest)
                    or sizes.setdefault(digest, size) != size
                ):
                    raise InvalidSet("Tamanho ou SHA-256 inválido.")
                total += size
        entries.sort(key=lambda e: (e["root"], e["path"]))
    if total > MAX_BYTES:
        raise InvalidSet("Conjunto maior que 64 MiB.")
    if any(str(parent) in leaves for leaf in leaves for parent in PurePosixPath(leaf).parents):
        raise InvalidSet("Colisão entre arquivo e diretório.")
    roots.sort()
    return data


def validate_format(format_id: str, manifest: dict) -> None:
    if format_id == "retroarch-sram-v1":
        for entry in manifest["files"] + manifest["deleted"]:
            path = PurePosixPath(entry["path"].lower())
            if (
                "states" in path.parts
                or ".state" in path.name
                or path.suffix not in {".srm", ".sav", ".rtc"}
            ):
                raise InvalidSet("Use uma pasta exclusiva de SRAM, sem estados de emulação.")


def validate_successor(base: dict | None, proposed: dict) -> None:
    """Absence alone is never authorization to remove an existing file."""
    if base is not None and proposed["roots"] != base["roots"]:
        raise InvalidSet("Mudança de raízes requer novo vínculo.")

    def paths(entries):
        return {(entry["root"], entry["path"]) for entry in entries}

    before = paths(base["files"]) if base else set()
    if before - paths(proposed["files"]) != paths(proposed["deleted"]):
        raise InvalidSet("Exclusões não correspondem à revisão de origem.")


def content_id(manifest: dict) -> str:
    if not manifest["files"]:
        return "deleted"
    return _digest({"roots": manifest["roots"], "files": manifest["files"]})
