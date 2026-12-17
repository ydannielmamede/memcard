#!/usr/bin/env bash
set -euo pipefail

# Disaster Recovery do MemCard — restauração completa a partir de BACKUP_DEST
#
# Uso:
#   BACKUP_DEST="remoto:memcard-backup" ./scripts/restore-server.sh --dry-run
#   BACKUP_DEST="/mnt/hd/memcard" SAVES_DIR="/srv/saves" PANEL_DATA_DIR="./data/panel" ./scripts/restore-server.sh --yes
#   BACKUP_DEST="/mnt/hd/memcard" ./scripts/restore-server.sh --archive 2026-12-14_03-00-00 --yes

SAVES_DIR="${SAVES_DIR:-/srv/saves}"
PANEL_DATA_DIR="${PANEL_DATA_DIR:-./data/panel}"
BACKUP_DEST="${BACKUP_DEST:?Defina BACKUP_DEST (ex: gdrive:memcard-backup ou /mnt/hd-externo/memcard)}"
ARCHIVE_STAMP=""
DRY_RUN=0
ASSUME_YES=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --archive)
      ARCHIVE_STAMP="${2:?Informe o timestamp do archive (ex.: 2026-12-14_03-00-00)}"
      shift 2
      ;;
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    --yes|-y)
      ASSUME_YES=1
      shift
      ;;
    --help|-h)
      cat <<'EOF'
Uso: BACKUP_DEST=<origem> ./scripts/restore-server.sh [--archive <timestamp>] [--dry-run] [--yes]

Variáveis:
  BACKUP_DEST     Origem do backup (remote rclone ou diretório local)
  SAVES_DIR       Diretório de saves de destino (padrão: /srv/saves)
  PANEL_DATA_DIR  Diretório de dados do painel (padrão: ./data/panel)
EOF
      exit 0
      ;;
    *)
      echo "Opção desconhecida: $1" >&2
      exit 1
      ;;
  esac
done

SRC_BASE="${BACKUP_DEST}/current"
if [[ -n "${ARCHIVE_STAMP}" ]]; then
  SRC_BASE="${BACKUP_DEST}/archive/${ARCHIVE_STAMP}"
fi

echo "=== MemCard Disaster Recovery ==="
echo "Origem : ${SRC_BASE}"
echo "Saves  : ${SAVES_DIR}"
echo "Painel : ${PANEL_DATA_DIR}"
if [[ ${DRY_RUN} -eq 1 ]]; then
  echo "Modo   : DRY-RUN (nenhum arquivo será modificado)"
fi

if [[ ${DRY_RUN} -eq 0 && ${ASSUME_YES} -eq 0 ]]; then
  echo ""
  echo "AVISO: Pare os containers ('docker compose stop panel scanner webdav') antes de restaurar."
  read -r -p "Confirmar restauração agora? [s/N] " reply
  if [[ ! "${reply}" =~ ^[sSyY]$ ]]; then
    echo "Restauração cancelada."
    exit 0
  fi
fi

RCLONE_FLAGS=(--fast-list --transfers 4)
if [[ ${DRY_RUN} -eq 1 ]]; then
  RCLONE_FLAGS+=(--dry-run)
fi

if [[ ${DRY_RUN} -eq 0 ]]; then
  mkdir -p "${SAVES_DIR}" "${PANEL_DATA_DIR}"
fi

STAMP="$(date +%Y-%m-%d_%H-%M-%S)"
if [[ ${DRY_RUN} -eq 0 && -f "${PANEL_DATA_DIR}/db.sqlite3" ]]; then
  cp -a "${PANEL_DATA_DIR}/db.sqlite3" "${PANEL_DATA_DIR}/db.sqlite3.pre-restore-${STAMP}.bak"
  echo "[OK] Cópia de segurança do SQLite atual salva em db.sqlite3.pre-restore-${STAMP}.bak"
fi

echo "1/3 — Restaurando saves (${SRC_BASE}/saves -> ${SAVES_DIR})..."
rclone copy "${SRC_BASE}/saves" "${SAVES_DIR}" "${RCLONE_FLAGS[@]}"

echo "2/3 — Restaurando banco SQLite (${SRC_BASE}/panel/db.sqlite3 -> ${PANEL_DATA_DIR}/db.sqlite3)..."
rclone copyto "${SRC_BASE}/panel/db.sqlite3" "${PANEL_DATA_DIR}/db.sqlite3" "${RCLONE_FLAGS[@]}" || true

echo "3/3 — Restaurando snapshots e capas (${SRC_BASE}/panel/{snapshots,media})..."
for sub in snapshots media; do
  rclone copy "${SRC_BASE}/panel/${sub}" "${PANEL_DATA_DIR}/${sub}" "${RCLONE_FLAGS[@]}" || true
done

echo "=== Restauração concluída! Suba a stack com: docker compose up -d ==="
