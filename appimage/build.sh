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
