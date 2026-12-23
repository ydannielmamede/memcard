#!/usr/bin/env bash
# Compila o MemCard Desktop (Tauri) e publica o AppImage em appimage/.
# Uso: appimage/build.sh   (ou: make appimage)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT="$ROOT/appimage"
DESKTOP="$ROOT/desktop"

# Pré-requisitos
missing=()
for cmd in node npm cargo rustc pkg-config; do
  command -v "$cmd" >/dev/null || missing+=("$cmd")
done
for lib in webkit2gtk-4.1 gtk+-3.0 libsoup-3.0 sqlite3; do
  pkg-config --exists "$lib" 2>/dev/null || missing+=("pkg-config:$lib")
done
if ((${#missing[@]})); then
  echo "Faltando: ${missing[*]}" >&2
  echo "Arch: sudo pacman -S --needed rustup webkit2gtk-4.1 libayatana-appindicator patchelf squashfs-tools && rustup default stable" >&2
  exit 1
fi

# Baixa ferramentas oficiais com versões e hashes fixos. Cada arquivo é extraído
# em diretório temporário próprio; checksum vem de valores versionados aqui.
TOOLS="$DESKTOP/src-tauri/resources/tools"
mkdir -p "$TOOLS"
TMP_TOOLS="$(mktemp -d)"
trap 'rm -rf "$TMP_TOOLS"' EXIT
fetch_tool() {
  local url="$1" expected="$2" archive="$3" member="$4" output="$5"
  curl --fail --location --silent --show-error "$url" -o "$TMP_TOOLS/$archive"
  printf '%s  %s\n' "$expected" "$TMP_TOOLS/$archive" | sha256sum --check --status || {
    echo "Checksum inválido para $archive" >&2; exit 1;
  }
  mkdir "$TMP_TOOLS/extract-$archive"
  case "$archive" in
    *.zip) unzip -q "$TMP_TOOLS/$archive" "$member" -d "$TMP_TOOLS/extract-$archive" ;;
    *.tar.gz) tar -xzf "$TMP_TOOLS/$archive" -C "$TMP_TOOLS/extract-$archive" "$member" ;;
  esac
  install -m 0755 "$TMP_TOOLS/extract-$archive/$member" "$TOOLS/$output"
}
fetch_tool \
  'https://github.com/rclone/rclone/releases/download/v1.70.3/rclone-v1.70.3-linux-amd64.zip' \
  '7d69057e69385f6514a9684c7eaa424d972096b130284bb34dd967c4ed4f9dad' \
  'rclone.zip' 'rclone-v1.70.3-linux-amd64/rclone' 'rclone'
fetch_tool \
  'https://github.com/mtkennerly/ludusavi/releases/download/v0.31.0/ludusavi-v0.31.0-linux.tar.gz' \
  '7322ff45d41eae7ae064a80d8c9ecccc5b8fb6fc090a603a66369cd4b054068d' \
  'ludusavi.tar.gz' 'ludusavi' 'ludusavi'

cd "$DESKTOP"
[[ -d node_modules ]] || npm ci

# NO_STRIP: evita falha do linuxdeploy com .relr.dyn; EXTRACT_AND_RUN: dispensa FUSE
export NO_STRIP=1 APPIMAGE_EXTRACT_AND_RUN=1
npx tauri build --bundles appimage

BUNDLE_DIR="$DESKTOP/src-tauri/target/release/bundle/appimage"
mkdir -p "$OUT"
rm -f "$OUT"/*.AppImage
cp -v "$BUNDLE_DIR"/*.AppImage "$OUT"/
chmod +x "$OUT"/*.AppImage
( cd "$OUT" && sha256sum ./*.AppImage > SHA256SUMS )
echo "AppImage publicado em $OUT"
