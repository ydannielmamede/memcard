#!/usr/bin/env bash
set -euo pipefail

# Gerencia credenciais individuais por dispositivo para o rclone serve webdav (--htpasswd).
# Uso:
#   ./scripts/manage-webdav-users.sh add pc
#   ./scripts/manage-webdav-users.sh add rg35xx
#   ./scripts/manage-webdav-users.sh list
#   ./scripts/manage-webdav-users.sh remove rg35xx

HTPASSWD_FILE="${WEBDAV_HTPASSWD_FILE:-./data/panel/webdav.htpasswd}"
ACTION="${1:-}"
USERNAME="${2:-}"

if [[ -z "${ACTION}" ]]; then
  echo "Uso: $0 {add <usuario>|remove <usuario>|list}" >&2
  exit 1
fi

mkdir -p "$(dirname "${HTPASSWD_FILE}")"

case "${ACTION}" in
  add)
    if [[ -z "${USERNAME}" ]]; then
      echo "Informe o nome do usuário/dispositivo (ex: pc, rg35xx, android, iphone, switch)." >&2
      exit 1
    fi
    if ! command -v htpasswd >/dev/null 2>&1; then
      echo "Erro: comando 'htpasswd' não encontrado. Instale apache2-utils (Debian/Ubuntu) ou apache (Arch)." >&2
      exit 1
    fi
    if [[ -f "${HTPASSWD_FILE}" ]]; then
      htpasswd -B "${HTPASSWD_FILE}" "${USERNAME}"
    else
      htpasswd -cB "${HTPASSWD_FILE}" "${USERNAME}"
    fi
    echo "Usuário '${USERNAME}' salvo em ${HTPASSWD_FILE}."
    echo "Reinicie o container WebDAV: docker compose restart webdav"
    ;;
  remove)
    if [[ -z "${USERNAME}" ]]; then
      echo "Informe o usuário a remover." >&2
      exit 1
    fi
    if [[ ! -f "${HTPASSWD_FILE}" ]]; then
      echo "Arquivo ${HTPASSWD_FILE} não encontrado." >&2
      exit 1
    fi
    htpasswd -D "${HTPASSWD_FILE}" "${USERNAME}"
    echo "Usuário '${USERNAME}' removido de ${HTPASSWD_FILE}."
    ;;
  list)
    if [[ ! -f "${HTPASSWD_FILE}" ]]; then
      echo "Nenhum arquivo ${HTPASSWD_FILE} encontrado (WebDAV usando WEBDAV_USER/WEBDAV_PASS único)."
      exit 0
    fi
    cut -d: -f1 "${HTPASSWD_FILE}"
    ;;
  *)
    echo "Ação inválida: ${ACTION}. Use add, remove ou list." >&2
    exit 1
    ;;
esac
