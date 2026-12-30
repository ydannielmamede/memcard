#!/usr/bin/env bash
# Validates that the built MemCard Desktop AppImage ships verified rclone/ludusavi
# and runs both PC and Switch agents in a clean PATH without host rclone/ludusavi.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC_TOOLS="$ROOT/desktop/src-tauri/resources/tools"
APPIMAGE_FILE="$(find "$ROOT/appimage" -maxdepth 1 -type f -name '*.AppImage' | head -n 1)"

if [[ -z "$APPIMAGE_FILE" ]]; then
  echo "Nenhum AppImage encontrado em $ROOT/appimage/. Rode 'make appimage' primeiro." >&2
  exit 1
fi

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

echo "[clean-env] Verificando SHA-256 exato dos binários-fonte em desktop/src-tauri/resources/tools/..."
python3 - "$ROOT/desktop/src-tauri/resources/tools-manifest.json" "$SRC_TOOLS" <<'PY'
import hashlib, json, sys
from pathlib import Path

manifest = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
tools_dir = Path(sys.argv[2])
for entry in manifest["tools"]:
    path = tools_dir / entry["name"]
    if not path.is_file():
        raise SystemExit(f"Missing source binary: {path}")
    got = hashlib.sha256(path.read_bytes()).hexdigest()
    expected = entry["binary_sha256"]
    if got.lower() != expected.lower():
        raise SystemExit(f"Source checksum mismatch for {entry['name']}: got {got}, expected {expected}")
    print(f"  OK source {entry['name']} ({entry['version']}) sha256={got[:12]}...")
PY

echo "[clean-env] Extraindo $APPIMAGE_FILE..."
(
  cd "$TMP"
  APPIMAGE_EXTRACT_AND_RUN=1 "$APPIMAGE_FILE" --appimage-extract >/dev/null
)

APPDIR="$TMP/squashfs-root"
RES_DIR="$(find "$APPDIR" -type f -name 'tools-manifest.json' -printf '%h\n' | head -n 1)"
if [[ -z "$RES_DIR" ]]; then
  echo "tools-manifest.json não encontrado dentro do AppImage!" >&2
  exit 1
fi

RCLONE_BIN="$RES_DIR/tools/rclone"
LUDUSAVI_BIN="$RES_DIR/tools/ludusavi"
PC_AGENT="$RES_DIR/pc-save-sync.py"
SW_AGENT="$RES_DIR/switch-pc-sync.py"

echo "[clean-env] Conferindo módulos de conjuntos embutidos no instalador..."
python3 - "$ROOT/panel/saves/client_scripts/memcard_sets" "$APPDIR/usr/bin/memcard-desktop" <<'CHECK_AGENTS'
from pathlib import Path
import sys

source, executable = map(Path, sys.argv[1:])
binary = executable.read_bytes()
modules = list(source.glob("*.py"))
if not modules:
    raise SystemExit("Suporte Python aos conjuntos ausente no repositório.")
for module in modules:
    if module.read_bytes() not in binary:
        raise SystemExit(f"Módulo ausente ou desatualizado no instalador: {module.name}")
print(f"  OK {len(modules)} módulos do piloto no instalador.")
CHECK_AGENTS

for required in "$RCLONE_BIN" "$LUDUSAVI_BIN" "$PC_AGENT" "$SW_AGENT"; do
  if [[ ! -f "$required" ]]; then
    echo "Recurso ausente no AppImage: $required" >&2
    exit 1
  fi
done

echo "[clean-env] Conferindo agentes e manifesto com as fontes do painel..."
python3 "$ROOT/scripts/agents-release.py" --check
cmp "$ROOT/panel/saves/client_scripts/agent_manifest.json" "$RES_DIR/agent-manifest.json"
cmp "$ROOT/panel/saves/client_scripts/pc_save_sync.py" "$PC_AGENT"
cmp "$ROOT/panel/saves/client_scripts/switch_pc_sync.py" "$SW_AGENT"

echo "[clean-env] Validando binários embutidos dentro do AppImage..."
python3 - "$RES_DIR/tools-manifest.json" "$RES_DIR/tools" <<'PY'
import hashlib, json, subprocess, sys
from pathlib import Path

manifest = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
tools_dir = Path(sys.argv[2])
for entry in manifest["tools"]:
    path = tools_dir / entry["name"]
    if not path.is_file():
        raise SystemExit(f"Missing bundled binary: {path}")
    got = hashlib.sha256(path.read_bytes()).hexdigest()
    expected = entry["binary_sha256"]
    if got.lower() == expected.lower():
        print(f"  OK bundled {entry['name']} ({entry['version']}) sha256={got[:12]}... (exact)")
    elif entry["name"] == "ludusavi":
        # linuxdeploy adds RUNPATH=$ORIGIN to dynamically linked ELFs during bundling
        info = subprocess.run(["file", "-b", str(path)], capture_output=True, text=True, check=True).stdout
        if "x86-64" not in info:
            raise SystemExit(f"Unexpected arch for {entry['name']}: {info}")
        ldd = subprocess.run(["ldd", str(path)], capture_output=True, text=True, check=True).stdout
        if "not found" in ldd:
            raise SystemExit(f"Missing shared libraries for {entry['name']}:\n{ldd}")
        ver = subprocess.run([str(path), "--version"], capture_output=True, text=True, check=True).stdout.strip()
        if entry["version"] not in ver:
            raise SystemExit(f"Unexpected version for {entry['name']}: {ver}")
        print(f"  OK bundled {entry['name']} ({ver}) ELF x86-64 / ldd OK (linuxdeploy RUNPATH=$ORIGIN)")
    else:
        raise SystemExit(f"Checksum mismatch for {entry['name']}: got {got}, expected {expected}")
PY

# Build an isolated PATH with ONLY python3 and basic POSIX utilities (no host rclone/ludusavi)
CLEAN_BIN="$TMP/clean-bin"
CLEAN_HOME="$TMP/clean-home"
mkdir -p "$CLEAN_BIN" "$CLEAN_HOME"
for util in python3 sh env cat; do
  if command -v "$util" >/dev/null; then
    ln -sf "$(command -v "$util")" "$CLEAN_BIN/$util"
  fi
done

printf '{"remote":"memcard-jksv:","games":[]}\n' > "$CLEAN_HOME/switch-sync.json"

echo "[clean-env] Validando ausência de rclone/ludusavi no PATH limpo..."
if env -i HOME="$CLEAN_HOME" PATH="$CLEAN_BIN" sh -c 'command -v rclone || command -v ludusavi' >/dev/null 2>&1; then
  echo "PATH limpo ainda contém rclone ou ludusavi!" >&2
  exit 1
fi

echo "[clean-env] Executando ferramentas e agentes embutidos no ambiente limpo..."
env -i HOME="$CLEAN_HOME" PATH="$CLEAN_BIN" "$RCLONE_BIN" --version | head -n 1
env -i HOME="$CLEAN_HOME" PATH="$CLEAN_BIN" "$LUDUSAVI_BIN" --version
env -i HOME="$CLEAN_HOME" PATH="$CLEAN_BIN" \
  MEMCARD_RCLONE_BIN="$RCLONE_BIN" \
  MEMCARD_LUDUSAVI_BIN="$LUDUSAVI_BIN" \
  python3 "$PC_AGENT" --status
env -i HOME="$CLEAN_HOME" PATH="$CLEAN_BIN" \
  MEMCARD_RCLONE_BIN="$RCLONE_BIN" \
  python3 "$SW_AGENT" --config "$CLEAN_HOME/switch-sync.json" --status

echo "[clean-env] Verificando resolução bundled-first nos agentes Python..."
env -i HOME="$CLEAN_HOME" PATH="$CLEAN_BIN" \
  MEMCARD_RCLONE_BIN="$RCLONE_BIN" \
  MEMCARD_LUDUSAVI_BIN="$LUDUSAVI_BIN" \
  python3 - "$PC_AGENT" "$SW_AGENT" "$RCLONE_BIN" "$LUDUSAVI_BIN" <<'PY'
import importlib.util, sys
from pathlib import Path

def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod

pc_mod = load("pc_mod", Path(sys.argv[1]))
sw_mod = load("sw_mod", Path(sys.argv[2]))
rclone_bin, ludusavi_bin = sys.argv[3], sys.argv[4]
assert pc_mod.resolve_memcard_tool("rclone", "rclone", "MEMCARD_RCLONE_BIN") == rclone_bin
assert pc_mod.resolve_memcard_tool("ludusavi", "ludusavi", "MEMCARD_LUDUSAVI_BIN") == ludusavi_bin
assert sw_mod.resolve_memcard_rclone_bin("rclone") == rclone_bin
print("  OK agentes resolvem rclone e ludusavi embutidos sem PATH do sistema.")
PY

echo "[clean-env] PASS: AppImage contém ferramentas verificadas e agentes rodam sem rclone/ludusavi no PATH."
