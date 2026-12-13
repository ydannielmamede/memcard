#!/usr/bin/env bash
set -euo pipefail

# Backup versionado completo: /srv/saves + banco SQLite consistente + snapshots + capas
# Uso:
#   BACKUP_DEST="remoto:memcard-backup" ./scripts/backup-server.sh
#   SAVES_DIR="/srv/saves" PANEL_DATA_DIR="./data/panel" BACKUP_DEST="/mnt/hd/memcard" ./scripts/backup-server.sh

SAVES_DIR="${SAVES_DIR:-/srv/saves}"
PANEL_DATA_DIR="${PANEL_DATA_DIR:-./data/panel}"
BACKUP_DEST="${BACKUP_DEST:?Defina BACKUP_DEST (ex: gdrive:memcard-backup ou /mnt/hd-externo/memcard)}"
STAMP="$(date +%Y-%m-%d_%H-%M-%S)"

TMP_DIR="$(mktemp -d -t memcard-backup-XXXXXX)"
cleanup() {
  rm -rf "${TMP_DIR}"
}
trap cleanup EXIT

echo "[${STAMP}] 1/3 — Backup de saves: ${SAVES_DIR} -> ${BACKUP_DEST}/current/saves"
rclone sync "${SAVES_DIR}" "${BACKUP_DEST}/current/saves" \
  --backup-dir "${BACKUP_DEST}/archive/${STAMP}/saves" \
  --fast-list \
  --transfers 4

if [[ -d "${PANEL_DATA_DIR}" ]]; then
  DB_FILE="${PANEL_DATA_DIR}/db.sqlite3"
  if [[ -f "${DB_FILE}" ]]; then
    echo "[${STAMP}] 2/3 — Dump consistente do SQLite: ${DB_FILE}"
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
    echo "[${STAMP}] 2/3 — Aviso: ${DB_FILE} não encontrado; pulando dump SQLite."
  fi

  echo "[${STAMP}] 3/3 — Backup de snapshots e capas: ${PANEL_DATA_DIR}/{snapshots,media}"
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

echo "[${STAMP}] Backup completo concluído."
