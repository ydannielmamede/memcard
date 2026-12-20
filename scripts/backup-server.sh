#!/usr/bin/env bash
set -euo pipefail

# Backup versionado completo: /srv/saves + banco SQLite consistente + snapshots + capas
# Com retenção automática das pastas archive/<timestamp> e recibo JSON para o painel web.
#
# Uso:
#   BACKUP_DEST="remoto:memcard-backup" ./scripts/backup-server.sh
#   ARCHIVE_KEEP_DAYS=30 SAVES_DIR="/srv/saves" PANEL_DATA_DIR="./data/panel" BACKUP_DEST="/mnt/hd/memcard" ./scripts/backup-server.sh

# Carrega SAVES_DIR / PANEL_DATA_DIR do .env do repo quando não forem passados no ambiente
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ENV="${SCRIPT_DIR}/../.env"
if [[ -f "${REPO_ENV}" ]]; then
  if [[ -z "${SAVES_DIR:-}" ]]; then
    _env_saves="$(grep -E '^SAVES_DIR=' "${REPO_ENV}" | tail -n 1 | cut -d= -f2- | tr -d "\"'\r" || true)"
    [[ -n "${_env_saves}" ]] && SAVES_DIR="${_env_saves}"
  fi
  if [[ -z "${PANEL_DATA_DIR:-}" ]]; then
    _env_panel="$(grep -E '^PANEL_DATA_DIR=' "${REPO_ENV}" | tail -n 1 | cut -d= -f2- | tr -d "\"'\r" || true)"
    [[ -n "${_env_panel}" ]] && PANEL_DATA_DIR="${_env_panel}"
  fi
fi

SAVES_DIR="${SAVES_DIR:-/srv/saves}"
PANEL_DATA_DIR="${PANEL_DATA_DIR:-./data/panel}"
BACKUP_DEST="${BACKUP_DEST:?Defina BACKUP_DEST (ex: gdrive:memcard-backup ou /mnt/hd-externo/memcard)}"
ARCHIVE_KEEP_DAYS="${ARCHIVE_KEEP_DAYS:-30}"
STAMP="$(date +%Y-%m-%d_%H-%M-%S)"
STARTED_ISO="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
STARTED_EPOCH="$(date +%s)"
STATUS_FILE="${PANEL_DATA_DIR}/backup-status.json"

TMP_DIR="$(mktemp -d -t memcard-backup-XXXXXX)"

write_status() {
  local state="$1"
  local msg="$2"
  local finished_iso
  finished_iso="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  if [[ -d "${PANEL_DATA_DIR}" ]]; then
    python3 - "${STATUS_FILE}" "${state}" "${BACKUP_DEST}" "${STARTED_ISO}" "${finished_iso}" "${STAMP}" "${msg}" "${STARTED_EPOCH}" <<'PY'
import datetime, json, os, re, sys, tempfile
out, state, dest, started, finished, stamp, msg, started_epoch = sys.argv[1:9]
def redact(value):
    value = re.sub(r"(?i)(https?://)[^/@\s]+@", r"\1[REDACTED]@", value)
    value = re.sub(
        r"(?i)([?&](?:access[_-]?token|refresh[_-]?token|api[_-]?key|"
        r"client[_-]?secret|secret[_-]?access[_-]?key|secret[_-]?key|"
        r"access[_-]?key(?:[_-]?id)?|password|passwd|secret|token)=)[^&#\s]*",
        r"\1[REDACTED]",
        value,
    )
    value = re.sub(r"(?i)(https?://api\.telegram\.org/bot)[^/\s]+", r"\1[REDACTED]", value)
    value = re.sub(r"(?i)(/api/webhooks/)[^/\s]+/[^/\s]+", r"\1[REDACTED]", value)
    value = re.sub(r"(?i)(\bbearer\s+)[A-Za-z0-9._~+/-]+=*", r"\1[REDACTED]", value)
    value = re.sub(
        r"(?i)\b(password|passwd|(?:access|refresh)[_-]?token|token|"
        r"client[_-]?secret|secret[_-]?access[_-]?key|secret[_-]?key|"
        r"access[_-]?key(?:[_-]?id)?|api[_-]?key|webdav_pass|"
        r"settings_encryption_key|secret_key)(\s*[=:]\s*)[^\s,;]+",
        r"\1\2[REDACTED]",
        value,
    )
    return value

dest = redact(dest)
msg = redact(msg)
payload = {
    "status": state,
    "dest": dest,
    "started_at": started,
    "finished_at": finished,
    "duration_seconds": max(0, int(datetime.datetime.now(datetime.timezone.utc).timestamp()) - int(started_epoch)),
    "archive_stamp": stamp,
    "detail": msg,
}
fd, tmp = tempfile.mkstemp(prefix=".backup-status-", dir=os.path.dirname(out))
try:
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    os.replace(tmp, out)
except Exception:
    os.unlink(tmp)
    raise
PY
  fi
}

cleanup() {
  local rc=$?
  rm -rf "${TMP_DIR}"
  if [[ $rc -ne 0 ]]; then
    write_status "error" "Backup interrompido com código de saída ${rc}"
  fi
}
trap cleanup EXIT

echo "[${STAMP}] 1/4 — Backup de saves: ${SAVES_DIR} -> ${BACKUP_DEST}/current/saves"
rclone sync "${SAVES_DIR}" "${BACKUP_DEST}/current/saves" \
  --backup-dir "${BACKUP_DEST}/archive/${STAMP}/saves" \
  --fast-list \
  --transfers 4

if [[ -d "${PANEL_DATA_DIR}" ]]; then
  DB_FILE="${PANEL_DATA_DIR}/db.sqlite3"
  if [[ -f "${DB_FILE}" ]]; then
    echo "[${STAMP}] 2/4 — Dump consistente do SQLite: ${DB_FILE}"
    TMP_DB="${TMP_DIR}/db.sqlite3"
    if command -v sqlite3 >/dev/null 2>&1; then
      sqlite3 "${DB_FILE}" ".backup '${TMP_DB}'"
    else
      python3 - "${DB_FILE}" "${TMP_DB}" <<'PY'
import sqlite3, sys
src = sqlite3.connect(sys.argv[1])
dst = sqlite3.connect(sys.argv[2])
with dst:
    src.backup(dst)
dst.close()
src.close()
PY
    fi
    rclone copyto "${TMP_DB}" "${BACKUP_DEST}/current/panel/db.sqlite3" \
      --backup-dir "${BACKUP_DEST}/archive/${STAMP}/panel"
  else
    echo "[${STAMP}] 2/4 — Aviso: ${DB_FILE} não encontrado; pulando dump SQLite."
  fi

  echo "[${STAMP}] 3/4 — Backup de snapshots e capas: ${PANEL_DATA_DIR}/{snapshots,media}"
  for sub in snapshots media; do
    if [[ -d "${PANEL_DATA_DIR}/${sub}" ]]; then
      rclone sync "${PANEL_DATA_DIR}/${sub}" "${BACKUP_DEST}/current/panel/${sub}" \
        --backup-dir "${BACKUP_DEST}/archive/${STAMP}/panel/${sub}" \
        --exclude ".snap-*" \
        --fast-list \
        --transfers 4
    fi
  done
else
  echo "[${STAMP}] Aviso: PANEL_DATA_DIR (${PANEL_DATA_DIR}) não encontrado; apenas saves foram enviados."
fi

if [[ "${ARCHIVE_KEEP_DAYS}" =~ ^[0-9]+$ ]] && [[ "${ARCHIVE_KEEP_DAYS}" -gt 0 ]]; then
  echo "[${STAMP}] 4/4 — Aplicando retenção de archive/ (> ${ARCHIVE_KEEP_DAYS} dias)"
  rclone delete "${BACKUP_DEST}/archive" --min-age "${ARCHIVE_KEEP_DAYS}d" || true
  rclone rmdirs "${BACKUP_DEST}/archive" --leave-root || true
else
  echo "[${STAMP}] 4/4 — Retenção de archive/ desativada (ARCHIVE_KEEP_DAYS=${ARCHIVE_KEEP_DAYS})."
fi

write_status "ok" "Backup concluído com sucesso (archive=${STAMP})"
echo "[${STAMP}] Backup completo concluído."
