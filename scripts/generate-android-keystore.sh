#!/usr/bin/env bash
set -euo pipefail

# Gera uma única vez o keystore persistente de release do MemCard Android fora do Git,
# garantindo que auto-updates nunca falhem com INSTALL_FAILED_UPDATE_INCOMPATIBLE.

KEYSTORE_DIR="${HOME}/.config/memcard"
KEYSTORE_PATH="${MEMCARD_ANDROID_KEYSTORE_PATH:-${KEYSTORE_DIR}/android-release.jks}"
ENV_FILE="${KEYSTORE_DIR}/android-keystore.env"
KEY_ALIAS="${MEMCARD_ANDROID_KEY_ALIAS:-memcard-release}"

mkdir -p "${KEYSTORE_DIR}"
chmod 700 "${KEYSTORE_DIR}"

if [[ -f "${KEYSTORE_PATH}" ]]; then
  echo "Keystore já existe em: ${KEYSTORE_PATH}"
  exit 0
fi

STORE_PASS="${MEMCARD_ANDROID_KEYSTORE_PASS:-$(head -c 32 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 28)}"
KEY_PASS="${MEMCARD_ANDROID_KEY_PASS:-${STORE_PASS}}"

if command -v keytool >/dev/null 2>&1; then
  keytool -genkeypair -v \
    -keystore "${KEYSTORE_PATH}" \
    -alias "${KEY_ALIAS}" \
    -keyalg RSA \
    -keysize 4096 \
    -validity 10950 \
    -storepass "${STORE_PASS}" \
    -keypass "${KEY_PASS}" \
    -dname "CN=MemCard Android, OU=MemCard, O=MemCard, L=Local, S=Local, C=BR"
elif command -v docker >/dev/null 2>&1; then
  docker run --rm \
    -u "$(id -u):$(id -g)" \
    -v "${KEYSTORE_DIR}:/ks" \
    eclipse-temurin:21-jdk-jammy \
    keytool -genkeypair -v \
      -keystore "/ks/$(basename "${KEYSTORE_PATH}")" \
      -alias "${KEY_ALIAS}" \
      -keyalg RSA \
      -keysize 4096 \
      -validity 10950 \
      -storepass "${STORE_PASS}" \
      -keypass "${KEY_PASS}" \
      -dname "CN=MemCard Android, OU=MemCard, O=MemCard, L=Local, S=Local, C=BR"
else
  echo "ERRO: nem keytool (JDK 21) nem docker encontrados para gerar o keystore."
  exit 1
fi

chmod 600 "${KEYSTORE_PATH}"

if [[ -z "${MEMCARD_ANDROID_KEYSTORE_PASS:-}" ]]; then
  cat > "${ENV_FILE}" <<EOF
MEMCARD_ANDROID_KEYSTORE_PATH="${KEYSTORE_PATH}"
MEMCARD_ANDROID_KEYSTORE_PASS="${STORE_PASS}"
MEMCARD_ANDROID_KEY_ALIAS="${KEY_ALIAS}"
MEMCARD_ANDROID_KEY_PASS="${KEY_PASS}"
EOF
  chmod 600 "${ENV_FILE}"
  echo "Credenciais salvas em: ${ENV_FILE} (chmod 600, fora do Git)."
fi

echo "Keystore persistente gerado em: ${KEYSTORE_PATH}"
