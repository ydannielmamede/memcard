from __future__ import annotations

import configparser
import filecmp
import json
import os
import re
import shlex
import shutil
import sqlite3
import subprocess
import tempfile
import time
import uuid
import zipfile
from datetime import datetime, timedelta
from datetime import timezone as dt_timezone
from pathlib import Path

import requests
from django.conf import settings
from django.utils import timezone

from saves.services.redaction import redact_sensitive_text
from saves.services.runtime_settings import get_setting

REMOTE_NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
SUPPORTED_OAUTH_TYPES = {"drive", "onedrive", "dropbox"}
SUPPORTED_S3_PROVIDERS = {
    "AWS": "AWS S3",
    "Cloudflare": "Cloudflare R2",
    "Backblaze": "Backblaze B2 (S3)",
    "Minio": "MinIO",
    "Other": "Outro S3 compatível",
}
S3_ENDPOINT_REQUIRED_PROVIDERS = {"Cloudflare", "Minio", "Other"}
SCHEDULE_LABELS = {
    0: "Manual",
    6: "A cada 6 horas",
    12: "A cada 12 horas",
    24: "Diário (24h)",
    168: "Semanal (7 dias)",
}


def _rclone_conf_path() -> Path:
    return Path(settings.DATA_DIR) / "rclone.conf"


def _rclone_env() -> dict[str, str]:
    env = os.environ.copy()
    conf = _rclone_conf_path()
    if conf.is_file() and not env.get("RCLONE_CONFIG"):
        env["RCLONE_CONFIG"] = str(conf)
    return env


def get_rclone_version() -> str:
    """Retorna a primeira linha de `rclone version` ou string vazia se indisponível."""
    rclone_bin = shutil.which("rclone")
    if not rclone_bin:
        return ""
    try:
        proc = subprocess.run(
            [rclone_bin, "version"],
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    if proc.returncode != 0:
        return ""
    first_line = (proc.stdout or "").strip().splitlines()
    return first_line[0].strip() if first_line else ""


def _validate_remote_name(remote_name: str) -> str:
    name = (remote_name or "").strip().rstrip(":")
    if not name or not REMOTE_NAME_RE.fullmatch(name):
        raise ValueError(
            "Nome do remote inválido (use apenas letras, números, '-', '_' ou '.', máx. 64 caracteres)."
        )
    return name


def _validate_ini_value(value: str, field_label: str, *, required: bool = False) -> str:
    raw = (value or "").strip()
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in raw):
        raise ValueError(f"O campo '{field_label}' contém caracteres de controle inválidos.")
    if required and not raw:
        raise ValueError(f"Informe o campo '{field_label}'.")
    return raw


def _validate_http_url(url: str, field_label: str) -> str:
    cleaned = _validate_ini_value(url, field_label, required=True)
    if not (cleaned.startswith("https://") or cleaned.startswith("http://")):
        raise ValueError(f"O campo '{field_label}' deve começar com http:// ou https://.")
    return cleaned


def _validate_local_dest_path(raw_dest: str) -> Path:
    cleaned = _validate_ini_value(raw_dest, "Caminho local", required=True)
    path = Path(cleaned)
    if not path.is_absolute():
        raise ValueError("O caminho local de backup deve ser absoluto (ex.: /mnt/hd-externo/memcard).")
    if ".." in path.parts:
        raise ValueError("O caminho local de backup não pode conter '..'.")
    return path


def _load_rclone_config() -> configparser.RawConfigParser:
    cp = configparser.RawConfigParser()
    cp.optionxform = str
    conf_path = _rclone_conf_path()
    if conf_path.is_file():
        try:
            cp.read(conf_path, encoding="utf-8")
        except (OSError, configparser.Error):
            pass
    return cp


def _atomic_write_rclone_conf(cp: configparser.RawConfigParser) -> Path:
    conf_path = _rclone_conf_path()
    conf_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".rclone-conf-", dir=conf_path.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            cp.write(fh)
        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, conf_path)
    except OSError:
        tmp_path.unlink(missing_ok=True)
        raise
    return conf_path


def get_panel_rclone_remotes() -> dict[str, dict]:
    """Lê remotes de `DATA_DIR/rclone.conf` sem expor segredos."""
    cp = _load_rclone_config()
    out: dict[str, dict] = {}
    for section in cp.sections():
        rtype = cp.get(section, "type", fallback="").strip()
        provider = cp.get(section, "provider", fallback="").strip()
        endpoint = cp.get(section, "endpoint", fallback="").strip() or cp.get(
            section, "url", fallback=""
        ).strip()
        tok = cp.get(section, "token", fallback="").strip()
        has_token = False
        if tok:
            try:
                parsed = json.loads(tok)
                has_token = isinstance(parsed, dict) and bool(
                    parsed.get("access_token") or parsed.get("refresh_token")
                )
            except ValueError:
                has_token = False

        if rtype == "onedrive":
            has_drive_id = bool(cp.get(section, "drive_id", fallback="").strip())
            configured = has_token and has_drive_id
        elif rtype in SUPPORTED_OAUTH_TYPES:
            configured = has_token
        elif rtype == "s3":
            has_ak = bool(cp.get(section, "access_key_id", fallback="").strip())
            has_sk = bool(cp.get(section, "secret_access_key", fallback="").strip())
            configured = has_ak and has_sk
        elif rtype == "webdav":
            has_url = bool(cp.get(section, "url", fallback="").strip())
            has_user = bool(cp.get(section, "user", fallback="").strip())
            configured = has_url and has_user
        else:
            configured = bool(rtype)

        out[section] = {
            "type": rtype,
            "provider": provider,
            "endpoint": endpoint,
            "has_token": has_token,
            "configured": configured,
        }
    return out


def _fetch_onedrive_drive_info(access_token: str) -> tuple[str, str]:
    token = (access_token or "").strip()
    if not token:
        raise ValueError(
            "Token do OneDrive sem 'access_token'. Gere um novo token ou informe drive_id manualmente."
        )
    try:
        resp = requests.get(
            "https://graph.microsoft.com/v1.0/me/drive",
            headers={"Authorization": f"Bearer {token}"},
            timeout=10,
        )
    except requests.RequestException as exc:
        raise ValueError(
            f"Não foi possível consultar o Microsoft Graph para obter o drive_id do OneDrive: {redact_sensitive_text(exc)}"
        ) from exc
    if resp.status_code != 200:
        raise ValueError(
            f"Não foi possível obter o drive_id do OneDrive (HTTP {resp.status_code}). "
            "Verifique se o token ainda é válido ou informe o drive_id manualmente."
        )
    try:
        payload = resp.json()
    except ValueError as exc:
        raise ValueError("Resposta inválida do Microsoft Graph ao consultar o OneDrive.") from exc
    drive_id = _validate_ini_value(str(payload.get("id") or ""), "drive_id do OneDrive", required=True)
    raw_drive_type = str(payload.get("driveType") or "personal").strip() or "personal"
    drive_type = _validate_ini_value(raw_drive_type, "drive_type do OneDrive", required=True)
    return drive_id, drive_type


def save_rclone_remote_token(
    remote_name: str,
    remote_type: str,
    token_json: str,
    *,
    client_id: str = "",
    client_secret: str = "",
    drive_id: str = "",
    drive_type: str = "",
) -> Path:
    """Valida o JSON de token do `rclone authorize` e grava/atualiza `[remote_name]` em `DATA_DIR/rclone.conf`."""
    name = _validate_remote_name(remote_name)
    rtype = (remote_type or "").strip().lower()
    if rtype not in SUPPORTED_OAUTH_TYPES:
        raise ValueError("Tipo de provedor OAuth não suportado.")

    clean_client_id = _validate_ini_value(client_id, "Client ID")
    clean_client_secret = _validate_ini_value(client_secret, "Client Secret")
    clean_drive_id = _validate_ini_value(drive_id, "Drive ID")
    clean_drive_type = _validate_ini_value(drive_type, "Drive Type")

    raw_tok = (token_json or "").strip()
    if "{" in raw_tok and "}" in raw_tok:
        raw_tok = raw_tok[raw_tok.index("{") : raw_tok.rindex("}") + 1]
    try:
        parsed = json.loads(raw_tok)
    except ValueError as exc:
        raise ValueError(
            "O texto colado não é um JSON de token válido do rclone authorize."
        ) from exc
    if not isinstance(parsed, dict) or not (
        parsed.get("access_token") or parsed.get("refresh_token")
    ):
        raise ValueError("Token JSON incompleto: faltam 'access_token' ou 'refresh_token'.")

    if rtype == "onedrive":
        if not clean_drive_id:
            clean_drive_id, detected_type = _fetch_onedrive_drive_info(
                str(parsed.get("access_token") or "")
            )
            if not clean_drive_type:
                clean_drive_type = detected_type
        elif not clean_drive_type:
            clean_drive_type = "personal"

    compact_token = json.dumps(parsed, separators=(",", ":"), ensure_ascii=False)
    cp = _load_rclone_config()
    if not cp.has_section(name):
        cp.add_section(name)
    cp.set(name, "type", rtype)
    if rtype == "drive":
        cp.set(name, "scope", "drive")
        cp.remove_option(name, "drive_id")
        cp.remove_option(name, "drive_type")
    elif rtype == "onedrive":
        cp.remove_option(name, "scope")
        cp.set(name, "drive_id", clean_drive_id)
        cp.set(name, "drive_type", clean_drive_type)
    else:
        cp.remove_option(name, "scope")
        cp.remove_option(name, "drive_id")
        cp.remove_option(name, "drive_type")
    if clean_client_id:
        cp.set(name, "client_id", clean_client_id)
    else:
        cp.remove_option(name, "client_id")
    if clean_client_secret:
        cp.set(name, "client_secret", clean_client_secret)
    else:
        cp.remove_option(name, "client_secret")
    cp.set(name, "token", compact_token)
    return _atomic_write_rclone_conf(cp)


def save_rclone_s3_remote(
    remote_name: str,
    *,
    provider: str,
    access_key_id: str,
    secret_access_key: str,
    endpoint: str = "",
    region: str = "",
) -> Path:
    """Grava remote S3/R2/B2/MinIO em `DATA_DIR/rclone.conf` com permissão 0600."""
    name = _validate_remote_name(remote_name)
    clean_provider = _validate_ini_value(provider or "AWS", "Provedor S3", required=True)
    if clean_provider not in SUPPORTED_S3_PROVIDERS:
        raise ValueError("Provedor S3 não suportado.")
    ak = _validate_ini_value(access_key_id, "Access Key ID", required=True)
    sk = _validate_ini_value(secret_access_key, "Secret Access Key", required=True)
    clean_region = _validate_ini_value(region, "Região")
    if clean_provider in S3_ENDPOINT_REQUIRED_PROVIDERS or (endpoint or "").strip():
        clean_endpoint = _validate_http_url(endpoint, "Endpoint")
    else:
        clean_endpoint = ""

    cp = _load_rclone_config()
    if cp.has_section(name):
        cp.remove_section(name)
    cp.add_section(name)
    cp.set(name, "type", "s3")
    cp.set(name, "provider", clean_provider)
    cp.set(name, "access_key_id", ak)
    cp.set(name, "secret_access_key", sk)
    if clean_endpoint:
        cp.set(name, "endpoint", clean_endpoint)
    if clean_region:
        cp.set(name, "region", clean_region)
    cp.set(name, "acl", "private")
    if clean_provider in {"Cloudflare", "Backblaze"}:
        cp.set(name, "no_check_bucket", "true")
    return _atomic_write_rclone_conf(cp)


def _obscure_rclone_password(password: str) -> str:
    rclone_bin = shutil.which("rclone")
    if not rclone_bin:
        raise ValueError(
            "rclone não está instalado no servidor para proteger a senha WebDAV."
        )
    proc = subprocess.run(
        [rclone_bin, "obscure", password],
        capture_output=True,
        text=True,
        check=False,
        timeout=10,
    )
    if proc.returncode != 0:
        err = redact_sensitive_text((proc.stderr or proc.stdout or "").strip())
        raise ValueError(f"Falha ao codificar senha WebDAV com rclone: {err or 'erro desconhecido'}")
    obscured = proc.stdout.strip()
    if not obscured:
        raise ValueError("rclone obscure retornou saída vazia.")
    return obscured


def save_rclone_webdav_remote(
    remote_name: str,
    *,
    url: str,
    username: str,
    password: str,
    vendor: str = "other",
) -> Path:
    """Grava remote WebDAV/NAS em `DATA_DIR/rclone.conf` com senha obscurecida pelo rclone."""
    name = _validate_remote_name(remote_name)
    clean_url = _validate_http_url(url, "URL WebDAV")
    clean_user = _validate_ini_value(username, "Usuário WebDAV", required=True)
    clean_pass = _validate_ini_value(password, "Senha WebDAV", required=True)
    clean_vendor = _validate_ini_value(vendor or "other", "Vendor WebDAV") or "other"
    obscured_pass = _obscure_rclone_password(clean_pass)

    cp = _load_rclone_config()
    if cp.has_section(name):
        cp.remove_section(name)
    cp.add_section(name)
    cp.set(name, "type", "webdav")
    cp.set(name, "url", clean_url)
    cp.set(name, "vendor", clean_vendor)
    cp.set(name, "user", clean_user)
    cp.set(name, "pass", obscured_pass)
    return _atomic_write_rclone_conf(cp)


def delete_rclone_remote(remote_name: str) -> bool:
    """Remove uma seção de `DATA_DIR/rclone.conf` de forma atômica."""
    name = _validate_remote_name(remote_name)
    conf_path = _rclone_conf_path()
    if not conf_path.is_file():
        return False
    cp = _load_rclone_config()
    if not cp.has_section(name):
        return False
    cp.remove_section(name)
    _atomic_write_rclone_conf(cp)
    return True


def test_backup_destination(dest: str | None = None) -> dict:
    """Testa conectividade/escrita do destino de backup (local ou remote rclone)."""
    target = (dest if dest is not None else str(get_setting("BACKUP_DEST", "") or "")).strip().rstrip("/")
    safe_target = redact_sensitive_text(target)
    if not target:
        return {
            "ok": False,
            "dest": "",
            "kind": "none",
            "latency_ms": 0,
            "free_bytes": None,
            "total_bytes": None,
            "message": "Defina um destino de backup antes de testar.",
        }

    started = time.monotonic()
    if ":" not in target:
        try:
            local_path = _validate_local_dest_path(target)
            local_path.mkdir(parents=True, exist_ok=True)
            probe = local_path / f".memcard-write-test-{uuid.uuid4().hex}"
            probe.write_text("ok\n", encoding="utf-8")
            probe.unlink(missing_ok=True)
            usage = shutil.disk_usage(local_path)
            latency_ms = int((time.monotonic() - started) * 1000)
            return {
                "ok": True,
                "dest": safe_target,
                "kind": "local",
                "latency_ms": latency_ms,
                "free_bytes": usage.free,
                "total_bytes": usage.total,
                "message": "Pasta local acessível e gravável.",
            }
        except (OSError, ValueError) as exc:
            return {
                "ok": False,
                "dest": safe_target,
                "kind": "local",
                "latency_ms": int((time.monotonic() - started) * 1000),
                "free_bytes": None,
                "total_bytes": None,
                "message": redact_sensitive_text(exc),
            }

    rclone_bin = shutil.which("rclone")
    if not rclone_bin:
        return {
            "ok": False,
            "dest": safe_target,
            "kind": "remote",
            "latency_ms": 0,
            "free_bytes": None,
            "total_bytes": None,
            "message": "rclone não está instalado no container.",
        }

    remote_name, subpath = target.split(":", 1)
    env = _rclone_env()
    proc = subprocess.run(
        [rclone_bin, "lsf", f"{remote_name}:", "--max-depth", "1"],
        capture_output=True,
        text=True,
        env=env,
        check=False,
        timeout=20,
    )
    latency_ms = int((time.monotonic() - started) * 1000)
    if proc.returncode != 0:
        err = redact_sensitive_text((proc.stderr or proc.stdout or "").strip())[-400:]
        return {
            "ok": False,
            "dest": safe_target,
            "kind": "remote",
            "latency_ms": latency_ms,
            "free_bytes": None,
            "total_bytes": None,
            "message": err or f"rclone retornou código {proc.returncode}.",
        }

    if subpath.strip("/"):
        sub_proc = subprocess.run(
            [rclone_bin, "lsf", target, "--max-depth", "1"],
            capture_output=True,
            text=True,
            env=env,
            check=False,
            timeout=20,
        )
        latency_ms = int((time.monotonic() - started) * 1000)
        if sub_proc.returncode == 0:
            return {
                "ok": True,
                "dest": safe_target,
                "kind": "remote",
                "latency_ms": latency_ms,
                "free_bytes": None,
                "total_bytes": None,
                "message": "Conexão validada e pasta de backup encontrada no destino.",
            }
        return {
            "ok": True,
            "dest": safe_target,
            "kind": "remote",
            "latency_ms": latency_ms,
            "free_bytes": None,
            "total_bytes": None,
            "message": "Remote conectado com sucesso; a pasta de backup será criada no 1º envio.",
        }

    return {
        "ok": True,
        "dest": safe_target,
        "kind": "remote",
        "latency_ms": latency_ms,
        "free_bytes": None,
        "total_bytes": None,
        "message": "Conexão com o destino remoto validada.",
    }


def list_remote_backup_archives(dest: str | None = None, *, limit: int = 20) -> dict:
    """Lista `current/` e pastas de timestamp em `archive/` no destino configurado."""
    target = (dest if dest is not None else str(get_setting("BACKUP_DEST", "") or "")).strip().rstrip("/")
    safe_target = redact_sensitive_text(target)
    if not target:
        return {
            "ok": False,
            "dest": "",
            "has_current_saves": False,
            "has_current_db": False,
            "archives": [],
            "message": "Nenhum destino configurado.",
        }

    if ":" not in target:
        try:
            local_path = _validate_local_dest_path(target)
            has_current_saves = (local_path / "current" / "saves").is_dir()
            has_current_db = (local_path / "current" / "panel" / "db.sqlite3").is_file()
            archive_root = local_path / "archive"
            archives: list[str] = []
            if archive_root.is_dir():
                archives = sorted(
                    [entry.name for entry in archive_root.iterdir() if entry.is_dir()],
                    reverse=True,
                )[: max(1, limit)]
            return {
                "ok": True,
                "dest": safe_target,
                "has_current_saves": has_current_saves,
                "has_current_db": has_current_db,
                "archives": archives,
                "message": f"{len(archives)} snapshot(s) encontrado(s) em archive/.",
            }
        except (OSError, ValueError) as exc:
            return {
                "ok": False,
                "dest": safe_target,
                "has_current_saves": False,
                "has_current_db": False,
                "archives": [],
                "message": redact_sensitive_text(exc),
            }

    rclone_bin = shutil.which("rclone")
    if not rclone_bin:
        return {
            "ok": False,
            "dest": safe_target,
            "has_current_saves": False,
            "has_current_db": False,
            "archives": [],
            "message": "rclone não está instalado no container.",
        }

    env = _rclone_env()

    def _lsf(path: str, *, dirs_only: bool = False) -> tuple[bool, list[str], str]:
        args = [rclone_bin, "lsf", path, "--max-depth", "1"]
        if dirs_only:
            args.append("--dirs-only")
        proc = subprocess.run(
            args,
            capture_output=True,
            text=True,
            env=env,
            check=False,
            timeout=20,
        )
        if proc.returncode != 0:
            err = redact_sensitive_text((proc.stderr or proc.stdout or "").strip())[-300:]
            return False, [], err
        items = [line.strip().rstrip("/") for line in proc.stdout.splitlines() if line.strip()]
        return True, items, ""

    ok_saves, saves_items, saves_err = _lsf(f"{target}/current/saves")
    ok_panel, panel_items, _ = _lsf(f"{target}/current/panel")
    ok_arch, arch_items, _ = _lsf(f"{target}/archive", dirs_only=True)
    if not ok_saves and not ok_panel and not ok_arch and saves_err:
        return {
            "ok": False,
            "dest": safe_target,
            "has_current_saves": False,
            "has_current_db": False,
            "archives": [],
            "message": saves_err,
        }
    archives = sorted(arch_items, reverse=True)[: max(1, limit)] if ok_arch else []
    return {
        "ok": True,
        "dest": safe_target,
        "has_current_saves": bool(ok_saves and saves_items),
        "has_current_db": bool(ok_panel and "db.sqlite3" in panel_items),
        "archives": archives,
        "message": f"{len(archives)} snapshot(s) encontrado(s) em archive/.",
    }


def verify_external_backup_now(dest: str | None = None) -> dict:
    """Verifica amostra de save e integridade do SQLite no destino atual sem reenviar arquivos."""
    from saves.services.maintenance import _write_backup_status, read_backup_status

    target = (dest if dest is not None else str(get_setting("BACKUP_DEST", "") or "")).strip().rstrip("/")
    safe_target = redact_sensitive_text(target)
    if not target:
        raise ValueError("Defina o destino de backup antes de verificar a integridade.")

    rclone_bin = shutil.which("rclone")
    if not rclone_bin:
        raise RuntimeError("rclone não está instalado no container.")

    env = _rclone_env()
    saves_dir = Path(settings.SAVES_ROOT)
    db_file = Path(settings.DATA_DIR) / "db.sqlite3"
    result: dict = {
        "verified": False,
        "sample_verified": False,
        "sqlite_integrity": "",
        "dest": safe_target,
        "verified_at": datetime.now(dt_timezone.utc).isoformat(),
    }

    def _copy(remote_src: str, local_dst: Path, label: str) -> None:
        proc = subprocess.run(
            [rclone_bin, "copyto", remote_src, str(local_dst)],
            capture_output=True,
            text=True,
            env=env,
            check=False,
            timeout=120,
        )
        if proc.returncode != 0:
            err = redact_sensitive_text((proc.stderr or proc.stdout or "").strip())[-400:]
            raise RuntimeError(f"Falha em '{label}': {err or f'rclone retornou código {proc.returncode}'}")

    with tempfile.TemporaryDirectory(prefix="memcard-bk-check-") as tmpdir:
        tmp_root = Path(tmpdir)
        sample = (
            next(
                (
                    Path(dirpath) / filename
                    for dirpath, _dirnames, filenames in os.walk(saves_dir)
                    for filename in sorted(filenames)
                    if not filename.startswith(".")
                    and not (Path(dirpath) / filename).is_symlink()
                ),
                None,
            )
            if saves_dir.is_dir()
            else None
        )
        if sample is not None:
            rel_sample = sample.relative_to(saves_dir).as_posix()
            sample_copy = tmp_root / "sample"
            _copy(f"{target}/current/saves/{rel_sample}", sample_copy, "verificação da amostra de saves")
            if not filecmp.cmp(sample, sample_copy, shallow=False):
                raise RuntimeError("A amostra restaurada do backup diverge do arquivo local.")
            result["sample_verified"] = True

        if db_file.is_file():
            restored_db = tmp_root / "db.sqlite3"
            _copy(f"{target}/current/panel/db.sqlite3", restored_db, "verificação do SQLite")
            with sqlite3.connect(str(restored_db)) as conn:
                row = conn.execute("PRAGMA quick_check;").fetchone()
            if not row or row[0] != "ok":
                raise RuntimeError("O SQLite restaurado falhou em PRAGMA quick_check.")
            result["sqlite_integrity"] = "ok"

    if not result["sample_verified"] and not result["sqlite_integrity"]:
        raise RuntimeError("Nenhum save ou banco SQLite encontrado para verificar.")

    result["verified"] = True
    current = read_backup_status()
    if current and str(current.get("status") or "").lower() == "ok" and current.get("dest") == safe_target:
        updated = {**current, **result}
        _write_backup_status(updated)
    return result


def discover_local_backup_mounts() -> list[dict]:
    """Inspeciona diretórios candidatos seguros dentro do servidor/container."""
    candidates = [
        Path("/mnt"),
        Path("/media"),
        Path("/backups"),
        Path(settings.DATA_DIR) / "backups",
    ]
    seen: set[str] = set()
    mounts: list[dict] = []

    def _inspect(path: Path) -> None:
        key = str(path)
        if key in seen or not path.is_dir():
            return
        seen.add(key)
        writable = os.access(path, os.W_OK | os.X_OK)
        try:
            du = shutil.disk_usage(path)
            free_bytes = du.free
            total_bytes = du.total
        except OSError:
            free_bytes = None
            total_bytes = None
        mounts.append(
            {
                "path": key,
                "writable": writable,
                "free_bytes": free_bytes,
                "total_bytes": total_bytes,
            }
        )

    for base in candidates:
        if not base.is_dir():
            continue
        _inspect(base)
        if base in {Path("/mnt"), Path("/media")}:
            try:
                for child in sorted(base.iterdir())[:10]:
                    if child.is_dir() and not child.name.startswith("."):
                        _inspect(child)
            except OSError:
                continue
    return mounts


def compute_next_scheduled_backup(backup_status: dict | None, schedule_hours: int) -> dict:
    """Calcula a próxima execução prevista do agendamento nativo do painel."""
    hours = max(0, int(schedule_hours or 0))
    label = SCHEDULE_LABELS.get(hours, f"A cada {hours}h" if hours > 0 else "Manual")
    if hours == 0:
        return {
            "enabled": False,
            "interval_hours": 0,
            "label": "Manual",
            "next_at": None,
            "due_now": False,
            "countdown_label": "Desativado",
        }

    now = timezone.now()
    if not backup_status:
        return {
            "enabled": True,
            "interval_hours": hours,
            "label": label,
            "next_at": now,
            "due_now": True,
            "countdown_label": "Pendente (próximo ciclo)",
        }

    raw_ts = str(backup_status.get("finished_at") or backup_status.get("started_at") or "").strip()
    try:
        last_ts = datetime.fromisoformat(raw_ts.replace("Z", "+00:00"))
        if last_ts.tzinfo is None:
            last_ts = timezone.make_aware(last_ts)
    except ValueError:
        return {
            "enabled": True,
            "interval_hours": hours,
            "label": label,
            "next_at": now,
            "due_now": True,
            "countdown_label": "Pendente (próximo ciclo)",
        }

    interval_h = (
        hours
        if str(backup_status.get("status") or "").lower() == "ok"
        else max(1, min(hours, 6))
    )
    next_at = last_ts + timedelta(hours=interval_h)
    remaining_s = (next_at - now).total_seconds()
    if remaining_s <= 0:
        countdown = "Pendente (próximo ciclo)"
        due_now = True
    elif remaining_s < 3600:
        mins = max(1, int(remaining_s // 60))
        countdown = f"em {mins} min"
        due_now = False
    else:
        rem_h = remaining_s / 3600.0
        countdown = f"em {rem_h:.1f}h"
        due_now = False

    return {
        "enabled": True,
        "interval_hours": hours,
        "label": label,
        "next_at": next_at,
        "due_now": due_now,
        "countdown_label": countdown,
    }


def build_full_backup_zip_bundle() -> tuple[tempfile.SpooledTemporaryFile, dict]:
    """Cria ZIP completo contendo todos os saves + dump consistente do SQLite + manifest.json."""
    saves_root = Path(settings.SAVES_ROOT)
    db_file = Path(settings.DATA_DIR) / "db.sqlite3"
    spooled = tempfile.SpooledTemporaryFile(max_size=32 * 1024 * 1024)
    saves_count = 0
    total_bytes = 0
    has_db = False

    with zipfile.ZipFile(spooled, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        if saves_root.is_dir():
            for dirpath, dirnames, filenames in os.walk(saves_root):
                dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
                for fname in sorted(filenames):
                    if fname.startswith("."):
                        continue
                    full_path = Path(dirpath) / fname
                    if full_path.is_symlink() or not full_path.is_file():
                        continue
                    rel = full_path.relative_to(saves_root).as_posix()
                    zf.write(full_path, arcname=f"saves/{rel}")
                    saves_count += 1
                    try:
                        total_bytes += full_path.stat().st_size
                    except OSError:
                        pass

        if db_file.is_file():
            with tempfile.TemporaryDirectory(prefix="memcard-fullzip-") as tmpdir:
                tmp_db = Path(tmpdir) / "db.sqlite3"
                src_conn = sqlite3.connect(str(db_file))
                dst_conn = sqlite3.connect(str(tmp_db))
                try:
                    with dst_conn:
                        src_conn.backup(dst_conn)
                finally:
                    dst_conn.close()
                    src_conn.close()
                zf.write(tmp_db, arcname="panel/db.sqlite3")
                has_db = True
                total_bytes += tmp_db.stat().st_size

        manifest = {
            "generated_at": datetime.now(dt_timezone.utc).isoformat(),
            "format": "memcard-full-backup-v1",
            "saves_count": saves_count,
            "has_sqlite_db": has_db,
            "total_uncompressed_bytes": total_bytes,
            "notes": (
                "Extraia 'saves/' para SAVES_DIR e 'panel/db.sqlite3' para DATA_DIR/db.sqlite3 "
                "com os containers parados para restaurar."
            ),
        }
        zf.writestr("manifest.json", json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")

    spooled.seek(0)
    return spooled, {
        "saves_count": saves_count,
        "has_db": has_db,
        "total_bytes": total_bytes,
    }


def build_pc_backup_script(
    *,
    webdav_origin: str,
    webdav_user: str,
    webdav_pass: str,
    local_dir: str,
) -> str:
    """Gera script bash pronto para espelhar os saves do servidor no PC via WebDAV/rclone."""
    clean_dir = _validate_ini_value(local_dir or "~/memcard-backup", "Pasta no PC", required=True)
    clean_origin = _validate_http_url(webdav_origin, "URL WebDAV").rstrip("/") + "/"
    clean_user = _validate_ini_value(webdav_user, "Usuário WebDAV", required=True)
    clean_pass = _validate_ini_value(webdav_pass, "Senha WebDAV", required=True)

    return "\n".join(
        [
            "#!/usr/bin/env bash",
            "set -euo pipefail",
            "",
            f'TARGET_DIR={shlex.quote(clean_dir)}',
            'TARGET_DIR="${TARGET_DIR/#\\~/$HOME}"',
            "",
            'if ! command -v rclone >/dev/null 2>&1; then',
            '  echo "Erro: rclone não encontrado. Instale com seu gerenciador de pacotes ou https://rclone.org/downloads/." >&2',
            '  exit 1',
            'fi',
            "",
            'mkdir -p "$TARGET_DIR"',
            f"rclone config create memcard-backup-src webdav url={shlex.quote(clean_origin)} vendor=other user={shlex.quote(clean_user)} pass={shlex.quote(clean_pass)} >/dev/null",
            'rclone sync memcard-backup-src: "$TARGET_DIR" --progress',
            'echo "Backup concluído em: $TARGET_DIR"',
            "",
        ]
    )
