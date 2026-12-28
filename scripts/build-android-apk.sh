#!/usr/bin/env bash
set -euo pipefail

# Compila o APK de release do MemCard Android (testes unitários + lint + assembleRelease).
# Usa SDK local se disponível; caso contrário, compila de forma reproduzível via Dockerfile.android.

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ANDROID_DIR="${ROOT_DIR}/android"
RELEASES_DIR="${ANDROID_DIR}/releases"
PANEL_RELEASES_DIR="${PANEL_RELEASES_DIR:-${ROOT_DIR}/data/panel/releases}"
IMAGE_TAG="${MEMCARD_ANDROID_BUILDER_IMAGE:-memcard-android-builder:local}"

KEYSTORE_ENV="${HOME}/.config/memcard/android-keystore.env"
if [[ -f "${KEYSTORE_ENV}" && -z "${MEMCARD_ANDROID_KEYSTORE_PASS:-}" ]]; then
  # shellcheck disable=SC1090
  source "${KEYSTORE_ENV}"
fi

KEYSTORE_PATH="${MEMCARD_ANDROID_KEYSTORE_PATH:-${HOME}/.config/memcard/android-release.jks}"
KEY_ALIAS="${MEMCARD_ANDROID_KEY_ALIAS:-memcard-release}"

if [[ ! -f "${KEYSTORE_PATH}" ]]; then
  bash "${ROOT_DIR}/scripts/generate-android-keystore.sh"
  if [[ -f "${KEYSTORE_ENV}" && -z "${MEMCARD_ANDROID_KEYSTORE_PASS:-}" ]]; then
    # shellcheck disable=SC1090
    source "${KEYSTORE_ENV}"
  fi
fi

mkdir -p "${RELEASES_DIR}"

has_local_sdk=0
SDK_PATH="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-}}"
if command -v java >/dev/null 2>&1 && [[ -n "${SDK_PATH}" && -d "${SDK_PATH}/platforms/android-35" ]]; then
  has_local_sdk=1
fi

if [[ "${has_local_sdk}" -eq 1 ]]; then
  echo "Compilando com Android SDK local (${SDK_PATH})..."
  GRADLE_CMD="gradle"
  if [[ -x "${ANDROID_DIR}/gradlew" ]]; then
    GRADLE_CMD="./gradlew"
  fi
  (
    cd "${ANDROID_DIR}"
    export MEMCARD_ANDROID_KEYSTORE_PATH="${KEYSTORE_PATH}"
    export MEMCARD_ANDROID_KEY_ALIAS="${KEY_ALIAS}"
    export MEMCARD_ANDROID_KEYSTORE_PASS="${MEMCARD_ANDROID_KEYSTORE_PASS:-}"
    export MEMCARD_ANDROID_KEY_PASS="${MEMCARD_ANDROID_KEY_PASS:-${MEMCARD_ANDROID_KEYSTORE_PASS:-}}"
    "${GRADLE_CMD}" --no-daemon testReleaseUnitTest lintRelease assembleRelease
  )
else
  if ! command -v docker >/dev/null 2>&1; then
    echo "ERRO: JDK 21 / Android SDK 35 ausentes e docker não encontrado."
    exit 1
  fi
  echo "SDK local ausente — compilando via Docker (${IMAGE_TAG})..."
  docker build -t "${IMAGE_TAG}" -f "${ROOT_DIR}/Dockerfile.android" "${ROOT_DIR}"
  KS_DIR="$(dirname "${KEYSTORE_PATH}")"
  KS_NAME="$(basename "${KEYSTORE_PATH}")"
  docker run --rm \
    -v "${ANDROID_DIR}:/workspace/android" \
    -v "memcard-gradle-cache:/root/.gradle" \
    -v "${KS_DIR}:/ks:ro" \
    -e MEMCARD_ANDROID_KEYSTORE_PATH="/ks/${KS_NAME}" \
    -e MEMCARD_ANDROID_KEY_ALIAS="${KEY_ALIAS}" \
    -e MEMCARD_ANDROID_KEYSTORE_PASS="${MEMCARD_ANDROID_KEYSTORE_PASS:-}" \
    -e MEMCARD_ANDROID_KEY_PASS="${MEMCARD_ANDROID_KEY_PASS:-${MEMCARD_ANDROID_KEYSTORE_PASS:-}}" \
    "${IMAGE_TAG}" \
    gradle --no-daemon testReleaseUnitTest lintRelease assembleRelease
fi

BUILT_APK="$(find "${ANDROID_DIR}/app/build/outputs/apk/release" -maxdepth 1 -name '*.apk' | head -n 1 || true)"
if [[ -z "${BUILT_APK}" ]]; then
  echo "ERRO: Nenhum APK encontrado em android/app/build/outputs/apk/release."
  exit 1
fi

VERSION_NAME="$(grep -E 'versionName\s*=' "${ANDROID_DIR}/app/build.gradle.kts" | head -n 1 | sed -E 's/.*"([^"]+)".*/\1/' || echo "1.0.0")"
OUT_APK="${RELEASES_DIR}/memcard-android-${VERSION_NAME}.apk"
cp -f "${BUILT_APK}" "${OUT_APK}"

(
  cd "${RELEASES_DIR}"
  sha256sum "$(basename "${OUT_APK}")" > SHA256SUMS
)

if [[ -d "$(dirname "${PANEL_RELEASES_DIR}")" ]]; then
  mkdir -p "${PANEL_RELEASES_DIR}"
  cp -f "${OUT_APK}" "${RELEASES_DIR}/SHA256SUMS" "${PANEL_RELEASES_DIR}/"
  echo "Copiado para o diretório de releases do Painel Web: ${PANEL_RELEASES_DIR}"
fi

echo "APK gerado: ${OUT_APK}"
echo "Checksums:  ${RELEASES_DIR}/SHA256SUMS"
