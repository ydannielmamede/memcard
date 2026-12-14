from __future__ import annotations

import base64
from functools import lru_cache
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote

from django.conf import settings

ENC_PREFIX = "enc:v1:"
_NONCE_LEN = 16
_MAC_LEN = 32


@lru_cache(maxsize=8)
def _derive_keys(master_material: str) -> tuple[bytes, bytes]:
    derived = hashlib.pbkdf2_hmac(
        "sha256",
        master_material.encode("utf-8"),
        b"memcard-secret-at-rest-v1",
        100_000,
        dklen=64,
    )
    return derived[:32], derived[32:]


def _master_key_material() -> str:
    custom = str(getattr(settings, "SETTINGS_ENCRYPTION_KEY", "") or "").strip()
    if custom:
        return custom
    return str(getattr(settings, "SECRET_KEY", "") or "memcard-fallback-key")


def _keystream(enc_key: bytes, nonce: bytes, length: int) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < length:
        block = hmac.new(
            enc_key,
            nonce + struct.pack(">I", counter),
            hashlib.sha256,
        ).digest()
        out.extend(block)
        counter += 1
    return bytes(out[:length])


def is_encrypted_secret(value: str | None) -> bool:
    return isinstance(value, str) and value.startswith(ENC_PREFIX)


def encrypt_secret(plaintext: str) -> str:
    """Criptografa texto sensível em repouso com Encrypt-then-MAC (HMAC-SHA256-CTR + tag)."""
    if not plaintext:
        return ""
    if is_encrypted_secret(plaintext):
        return plaintext
    enc_key, mac_key = _derive_keys(_master_key_material())
    raw = plaintext.encode("utf-8")
    nonce = secrets.token_bytes(_NONCE_LEN)
    stream = _keystream(enc_key, nonce, len(raw))
    ciphertext = bytes(a ^ b for a, b in zip(raw, stream, strict=True))
    tag = hmac.new(mac_key, b"v1" + nonce + ciphertext, hashlib.sha256).digest()
    token = base64.urlsafe_b64encode(nonce + ciphertext + tag).decode("ascii")
    return f"{ENC_PREFIX}{token}"


def decrypt_secret(value: str) -> str:
    """Descriptografa valor `enc:v1:...` ou retorna texto plano legado intacto."""
    if not value:
        return ""
    if not is_encrypted_secret(value):
        return value
    payload_b64 = value[len(ENC_PREFIX) :]
    try:
        blob = base64.urlsafe_b64decode(payload_b64.encode("ascii"))
    except Exception as exc:
        raise ValueError("Payload criptografado inválido.") from exc
    if len(blob) < _NONCE_LEN + _MAC_LEN:
        raise ValueError("Payload criptografado truncado.")
    nonce = blob[:_NONCE_LEN]
    ciphertext = blob[_NONCE_LEN:-_MAC_LEN]
    tag = blob[-_MAC_LEN:]
    enc_key, mac_key = _derive_keys(_master_key_material())
    expected_tag = hmac.new(mac_key, b"v1" + nonce + ciphertext, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected_tag):
        raise ValueError("Falha de integridade ao descriptografar segredo (chave alterada?).")
    stream = _keystream(enc_key, nonce, len(ciphertext))
    plain = bytes(a ^ b for a, b in zip(ciphertext, stream, strict=True))
    return plain.decode("utf-8")


# ---------------------------------------------------------------------------
# RFC 6238 TOTP (2FA) — pure Python stdlib
# ---------------------------------------------------------------------------


def generate_totp_secret() -> str:
    """Gera segredo Base32 de 160 bits compatível com apps TOTP padrão."""
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def _normalize_b32(secret: str) -> bytes:
    cleaned = "".join(ch for ch in (secret or "").upper() if ch.isalnum())
    pad = (-len(cleaned)) % 8
    return base64.b32decode(cleaned + ("=" * pad), casefold=True)


def totp_code(
    secret: str,
    *,
    for_time: int | None = None,
    step: int = 30,
    digits: int = 6,
) -> str:
    now_ts = int(time.time()) if for_time is None else int(for_time)
    counter = now_ts // step
    key = _normalize_b32(secret)
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = (struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF) % (
        10**digits
    )
    return str(code_int).zfill(digits)


def verify_totp_code(
    secret: str,
    code: str,
    *,
    window: int = 1,
    step: int = 30,
    digits: int = 6,
    last_used_step: int | None = None,
    for_time: int | None = None,
) -> int | None:
    """Valida código TOTP (tolerância +-`window` períodos) com proteção anti-replay.

    Retorna o número do time-step validado, ou `None` se inválido/já usado.
    """
    cleaned = "".join(ch for ch in (code or "") if ch.isdigit())
    if len(cleaned) != digits or not secret:
        return None
    now_ts = int(time.time()) if for_time is None else int(for_time)
    base_step = now_ts // step
    for delta in range(-window, window + 1):
        cand_step = base_step + delta
        if last_used_step is not None and cand_step <= last_used_step:
            continue
        expected = totp_code(secret, for_time=cand_step * step, step=step, digits=digits)
        if hmac.compare_digest(cleaned, expected):
            return cand_step
    return None


def build_otpauth_uri(secret: str, username: str, issuer: str = "MemCard") -> str:
    label = quote(f"{issuer}:{username}", safe=":")
    return (
        f"otpauth://totp/{label}"
        f"?secret={quote(secret)}&issuer={quote(issuer)}&digits=6&period=30"
    )


def generate_recovery_codes(count: int = 8) -> list[str]:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    codes: list[str] = []
    for _ in range(count):
        part1 = "".join(secrets.choice(alphabet) for _ in range(4))
        part2 = "".join(secrets.choice(alphabet) for _ in range(4))
        codes.append(f"{part1}-{part2}")
    return codes
