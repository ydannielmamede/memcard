#!/usr/bin/env bash
set -euo pipefail

SAVES_DIR="${1:-/srv/saves}"
OWNER="${SUDO_USER:-$USER}"

echo "Criando estrutura de pastas em ${SAVES_DIR}..."
sudo mkdir -p "${SAVES_DIR}"/{retroarch,jksv,pc,standalone}
sudo chown -R "${OWNER}:" "${SAVES_DIR}"

echo "Estrutura pronta:"
ls -la "${SAVES_DIR}"
