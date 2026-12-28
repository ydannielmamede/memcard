#!/usr/bin/env bash
set -euo pipefail

# Instala JDK 21 (se ausente via verificação) e Android Command-Line Tools (SDK 35)
# em ~/.local/share/memcard-android-sdk, sem exigir Android Studio.

SDK_DIR="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-$HOME/.local/share/memcard-android-sdk}}"
CMDLINE_TOOLS_VERSION="${CMDLINE_TOOLS_VERSION:-11076708}"

if ! command -v java >/dev/null 2>&1; then
  echo "AVISO: JDK 21 não encontrado no PATH."
  echo "Instale o OpenJDK 21 (ex.: pacman -S jdk21-openjdk / apt install openjdk-21-jdk)"
  echo "ou use o build containerizado via Docker (make android-apk)."
  exit 1
fi

mkdir -p "${SDK_DIR}/cmdline-tools"
TMP_ZIP="$(mktemp --suffix=.zip)"
trap 'rm -f "${TMP_ZIP}"' EXIT

echo "Baixando Android Command-Line Tools (${CMDLINE_TOOLS_VERSION})..."
curl -fsSL "https://dl.google.com/android/repository/commandlinetools-linux-${CMDLINE_TOOLS_VERSION}_latest.zip" -o "${TMP_ZIP}"
rm -rf "${SDK_DIR}/cmdline-tools/latest"
unzip -q "${TMP_ZIP}" -d "${SDK_DIR}/cmdline-tools"
mv "${SDK_DIR}/cmdline-tools/cmdline-tools" "${SDK_DIR}/cmdline-tools/latest"

export ANDROID_HOME="${SDK_DIR}"
export ANDROID_SDK_ROOT="${SDK_DIR}"
export PATH="${SDK_DIR}/cmdline-tools/latest/bin:${SDK_DIR}/platform-tools:${PATH}"

yes | sdkmanager --licenses > /dev/null
sdkmanager "platform-tools" "platforms;android-35" "build-tools;35.0.0"

echo "Android SDK pronto em: ${SDK_DIR}"
echo "Exporte: export ANDROID_HOME=\"${SDK_DIR}\" && export PATH=\"\$ANDROID_HOME/platform-tools:\$PATH\""
