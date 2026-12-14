from __future__ import annotations

import base64
import hashlib
import hmac
import os
from pathlib import Path
import re
import secrets
import tempfile

from django.conf import settings

try:
    import bcrypt as _bcrypt
except ImportError:
    _bcrypt = None

WEBDAV_USERNAME_RE = re.compile(r"^[A-Za-z0-9._-]{2,64}$")
_APR1_ITOA64 = "./0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"


def get_htpasswd_path(path: Path | None = None) -> Path:
    if path is not None:
        return Path(path)
    return Path(
        getattr(
            settings,
            "WEBDAV_HTPASSWD_FILE",
            Path(settings.DATA_DIR) / "webdav.htpasswd",
        )
    )


def validate_webdav_username(username: str) -> str:
    clean = (username or "").strip()
    if not WEBDAV_USERNAME_RE.match(clean):
        raise ValueError(
            "Usuário WebDAV inválido: use 2 a 64 caracteres (letras, números, '.', '_' ou '-')."
        )
    return clean


def _apr1_to64(value: int, count: int) -> str:
    out = []
    for _ in range(count):
        out.append(_APR1_ITOA64[value & 0x3F])
        value >>= 6
    return "".join(out)


def hash_apr1_md5(password: str, salt: str | None = None) -> str:
    """Apache MD5-crypt (`$apr1$...`), suportado nativamente pelo `rclone serve webdav --htpasswd`."""
    pw = password.encode("utf-8")
    if salt is None:
        salt = "".join(secrets.choice(_APR1_ITOA64) for _ in range(8))
    salt = salt[:8]
    salt_b = salt.encode("ascii")

    ctx = hashlib.md5(pw + b"$apr1$" + salt_b)
    alt = hashlib.md5(pw + salt_b + pw).digest()
    for i in range(len(pw), 0, -16):
        ctx.update(alt[: min(16, i)])
    i = len(pw)
    while i:
        ctx.update(b"\x00" if (i & 1) else pw[:1])
        i >>= 1
    final = ctx.digest()

    for r in range(1000):
        c1 = hashlib.md5()
        c1.update(pw if (r & 1) else final)
        if r % 3:
            c1.update(salt_b)
        if r % 7:
            c1.update(pw)
        c1.update(final if (r & 1) else pw)
        final = c1.digest()

    rearranged = (
        _apr1_to64((final[0] << 16) | (final[6] << 8) | final[12], 4)
        + _apr1_to64((final[1] << 16) | (final[7] << 8) | final[13], 4)
        + _apr1_to64((final[2] << 16) | (final[8] << 8) | final[14], 4)
        + _apr1_to64((final[3] << 16) | (final[9] << 8) | final[15], 4)
        + _apr1_to64((final[4] << 16) | (final[10] << 8) | final[5], 4)
        + _apr1_to64(final[11], 2)
    )
    return f"$apr1${salt}${rearranged}"


def hash_htpasswd_password(password: str) -> str:
    """Gera hash compatível com `rclone serve webdav --htpasswd` (bcrypt quando disponível, ou $apr1$)."""
    if not password or len(password) < 4:
        raise ValueError("A senha WebDAV deve ter pelo menos 4 caracteres.")
    if _bcrypt is not None:
        raw = password.encode("utf-8")
        return _bcrypt.hashpw(raw, _bcrypt.gensalt(rounds=12)).decode("ascii")
    return hash_apr1_md5(password)


def verify_htpasswd_password(password: str, encoded: str) -> bool:
    if not password or not encoded:
        return False
    if encoded.startswith(("$2a$", "$2b$", "$2y$")):
        if _bcrypt is None:
            return False
        norm = encoded
        if norm.startswith("$2y$"):
            norm = "$2b$" + norm[4:]
        try:
            return bool(_bcrypt.checkpw(password.encode("utf-8"), norm.encode("ascii")))
        except ValueError:
            return False
    if encoded.startswith("$apr1$"):
        parts = encoded.split("$")
        if len(parts) != 4:
            return False
        expected = hash_apr1_md5(password, salt=parts[2])
        return hmac.compare_digest(expected, encoded)
    if encoded.startswith("{SHA}"):
        digest = base64.b64encode(hashlib.sha1(password.encode("utf-8")).digest()).decode("ascii")
        return hmac.compare_digest(f"{{SHA}}{digest}", encoded)
    return False


def _read_entries(htpasswd_path: Path) -> dict[str, str]:
    entries: dict[str, str] = {}
    if not htpasswd_path.is_file():
        return entries
    for raw_line in htpasswd_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        user, hashed = line.split(":", 1)
        user = user.strip()
        hashed = hashed.strip()
        if user and hashed:
            entries[user] = hashed
    return entries


def _write_entries_atomic(htpasswd_path: Path, entries: dict[str, str]) -> None:
    htpasswd_path.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"{user}:{entries[user]}\n" for user in sorted(entries.keys(), key=str.lower)]
    content = "".join(lines)
    fd, tmp_name = tempfile.mkstemp(prefix=".htpasswd-", dir=htpasswd_path.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
        os.chmod(tmp_path, 0o640)
        os.replace(tmp_path, htpasswd_path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def _scheme_label(hashed: str) -> str:
    if hashed.startswith(("$2a$", "$2b$", "$2y$")):
        return "bcrypt"
    if hashed.startswith("$apr1$"):
        return "apr1-md5"
    if hashed.startswith("{SHA}"):
        return "sha1"
    return "outro"


def list_htpasswd_users(path: Path | None = None) -> list[dict[str, str]]:
    htpath = get_htpasswd_path(path)
    entries = _read_entries(htpath)
    return [
        {"username": u, "scheme": _scheme_label(h)}
        for u, h in sorted(entries.items(), key=lambda kv: kv[0].lower())
    ]


def htpasswd_file_active(path: Path | None = None) -> bool:
    htpath = get_htpasswd_path(path)
    return htpath.is_file() and bool(_read_entries(htpath))


def upsert_htpasswd_user(
    username: str,
    password: str,
    *,
    seed_default: bool = True,
    path: Path | None = None,
) -> dict[str, str | bool]:
    """Cria ou atualiza a senha de um usuário em `webdav.htpasswd`.

    Na criação do primeiro arquivo `webdav.htpasswd`, se `seed_default=True` e `WEBDAV_USER`/`WEBDAV_PASS`
    estiverem configurados no `.env`, preserva também o usuário padrão para não desconectar aparelhos antigos.
    """
    clean_user = validate_webdav_username(username)
    hashed = hash_htpasswd_password(password)
    htpath = get_htpasswd_path(path)
    entries = _read_entries(htpath)
    was_new_file = not entries
    existed = clean_user in entries

    seeded_default = False
    if was_new_file and seed_default:
        default_user = str(getattr(settings, "WEBDAV_USER", "") or "").strip()
        default_pass = str(getattr(settings, "WEBDAV_PASS", "") or "")
        if (
            default_user
            and default_pass
            and default_user != clean_user
            and WEBDAV_USERNAME_RE.match(default_user)
        ):
            try:
                entries[default_user] = hash_htpasswd_password(default_pass)
                seeded_default = True
            except ValueError:
                pass

    entries[clean_user] = hashed
    _write_entries_atomic(htpath, entries)
    return {
        "username": clean_user,
        "created": not existed,
        "scheme": _scheme_label(hashed),
        "seeded_default": seeded_default,
        "path": str(htpath),
    }


def delete_htpasswd_user(username: str, *, path: Path | None = None) -> bool:
    clean_user = (username or "").strip()
    htpath = get_htpasswd_path(path)
    entries = _read_entries(htpath)
    if clean_user not in entries:
        return False
    del entries[clean_user]
    if entries:
        _write_entries_atomic(htpath, entries)
    else:
        htpath.unlink(missing_ok=True)
    return True
