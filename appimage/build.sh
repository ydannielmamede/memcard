#!/usr/bin/env bash
# Compila o MemCard Desktop (Tauri) e publica o AppImage em appimage/.
# Uso: appimage/build.sh   (ou: make appimage)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT="$ROOT/appimage"
DESKTOP="$ROOT/desktop"
MANIFEST="$DESKTOP/src-tauri/resources/tools-manifest.json"
TOOLS="$DESKTOP/src-tauri/resources/tools"

# Pré-requisitos
missing=()
for cmd in node npm cargo rustc pkg-config python3 sha256sum; do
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

if [[ ! -f "$MANIFEST" ]]; then
  echo "Manifesto ausente: $MANIFEST" >&2
  exit 1
fi

mkdir -p "$TOOLS"
TMP_TOOLS="$(mktemp -d)"
trap 'rm -rf "$TMP_TOOLS"' EXIT

fetch_tool() {
  local name="$1" url="$2" archive_type="$3" member="$4" archive_sha="$5" binary_sha="$6"
  local dest="$TOOLS/$name"

  if [[ -f "$dest" ]] && printf '%s  %s\n' "$binary_sha" "$dest" | sha256sum --check --status; then
    echo "[tools] Reutilizando $name verificado por SHA-256."
  else
    local archive="$TMP_TOOLS/${name}.${archive_type}"
    echo "[tools] Baixando $name de $url..."
    curl --fail --location --retry 3 --silent --show-error "$url" -o "$archive"
    printf '%s  %s\n' "$archive_sha" "$archive" | sha256sum --check --status || {
      echo "Checksum de arquivo inválido para $name" >&2
      exit 1
    }
    local extract_dir="$TMP_TOOLS/extract-$name"
    mkdir -p "$extract_dir"
    case "$archive_type" in
      zip) unzip -q "$archive" "$member" -d "$extract_dir" ;;
      tar.gz) tar -xzf "$archive" --no-same-owner -C "$extract_dir" -- "$member" ;;
      *) echo "Tipo de arquivo não suportado: $archive_type" >&2; exit 1 ;;
    esac
    printf '%s  %s\n' "$binary_sha" "$extract_dir/$member" | sha256sum --check --status || {
      echo "Checksum do binário extraído inválido para $name" >&2
      exit 1
    }
    install -m 0755 "$extract_dir/$member" "$dest"
  fi

  if command -v file >/dev/null; then
    local info
    info="$(file -b "$dest")"
    if [[ "$info" != *"x86-64"* ]]; then
      echo "Arquitetura inesperada para $name: $info" >&2
      exit 1
    fi
  fi

  if command -v ldd >/dev/null && [[ "$name" != "rclone" ]]; then
    if ldd "$dest" 2>/dev/null | grep -q "not found"; then
      echo "Dependências dinâmicas ausentes para $name:" >&2
      ldd "$dest" >&2
      exit 1
    fi
  fi
}

while IFS=$'\t' read -r t_name t_url t_type t_member t_asha t_bsha; do
  fetch_tool "$t_name" "$t_url" "$t_type" "$t_member" "$t_asha" "$t_bsha"
done < <(python3 -c '
import json, sys
data = json.load(open(sys.argv[1], encoding="utf-8"))
for t in data["tools"]:
    print("\t".join([t["name"], t["url"], t["archive_type"], t["archive_member"], t["archive_sha256"], t["binary_sha256"]]))
' "$MANIFEST")

echo "[agents] Sincronizando e verificando scripts canônicos em desktop/src-tauri/resources/..."
python3 "$ROOT/scripts/agents-release.py"
python3 "$ROOT/scripts/agents-release.py" --check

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
