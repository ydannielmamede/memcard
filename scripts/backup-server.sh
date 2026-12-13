#!/usr/bin/env bash
set -euo pipefail

# Backup versionado de /srv/saves (Fase 9)
# Uso: BACKUP_DEST="remoto:memcard-backup" ./scripts/backup-server.sh

SAVES_DIR="${SAVES_DIR:-/srv/saves}"
BACKUP_DEST="${BACKUP_DEST:?Defina BACKUP_DEST (ex: gdrive:memcard-backup ou /mnt/hd-externo/memcard)}"
STAMP="$(date +%Y-%m-%d_%H-%M-%S)"

echo "[${STAMP}] Iniciando backup de ${SAVES_DIR} -> ${BACKUP_DEST}/current"
rclone sync "${SAVES_DIR}" "${BACKUP_DEST}/current" \
  --backup-dir "${BACKUP_DEST}/archive/${STAMP}" \
  --fast-list \
  --transfers 4

echo "[${STAMP}] Backup concluído."
