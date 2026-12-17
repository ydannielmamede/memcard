"""Assisted Linux launcher installer for standalone PC games."""


def render_pc_desktop_assistant() -> str:
    return r'''#!/usr/bin/env bash
set -euo pipefail

CONFIG="${HOME}/.config/memcard-pc-sync/config.json"
SYNC_BIN="${HOME}/.local/bin/memcard-pc-sync"
APPS_DIR="${HOME}/.local/share/applications"
LAUNCHERS_DIR="${HOME}/.local/bin/memcard-games"

fail() {
  printf 'Erro: %s\n' "$*" >&2
  exit 1
}

choose_file() {
  if command -v zenity >/dev/null 2>&1 && [[ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]]; then
    zenity --file-selection --title="Selecione o executável do jogo" 2>/dev/null
  else
    local answer
    read -r -e -p "Caminho completo do executável do jogo: " answer
    printf '%s\n' "$answer"
  fi
}

choose_game() {
  local -a options=("$@")
  if command -v zenity >/dev/null 2>&1 && [[ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]]; then
    zenity --list --title="MemCard — selecione o jogo" \
      --text="Escolha o nome Ludusavi do jogo que receberá o atalho." \
      --column="Jogo" --height=500 --width=600 "${options[@]}" 2>/dev/null
    return
  fi
  printf 'Jogos configurados no MemCard:\n' >&2
  select answer in "${options[@]}"; do
    if [[ -n "${answer:-}" ]]; then
      printf '%s\n' "$answer"
      return 0
    fi
  done
}

prompt_value() {
  local title="$1" prompt="$2" default="$3" answer
  if command -v zenity >/dev/null 2>&1 && [[ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]]; then
    zenity --entry --title="$title" --text="$prompt" --entry-text="$default" 2>/dev/null
  else
    read -r -e -p "$prompt [$default]: " answer
    printf '%s\n' "${answer:-$default}"
  fi
}

confirm_overwrite() {
  local path="$1"
  if command -v zenity >/dev/null 2>&1 && [[ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]]; then
    zenity --question --title="MemCard — confirmar" \
      --text="O arquivo já existe:\n$path\n\nSubstituir?" 2>/dev/null
  else
    local answer
    read -r -p "O arquivo $path existe. Substituir? [s/N] " answer
    [[ "$answer" == "s" || "$answer" == "S" ]]
  fi
}

[[ -f "$CONFIG" ]] || fail "Configuração do agente não encontrada em $CONFIG. Instale o agente PC na aba Conectar primeiro."
[[ -x "$SYNC_BIN" ]] || SYNC_BIN="$(command -v memcard-pc-sync || true)"
[[ -n "$SYNC_BIN" && -x "$SYNC_BIN" ]] || fail "memcard-pc-sync não encontrado. Instale o agente PC na aba Conectar primeiro."
command -v python3 >/dev/null 2>&1 || fail "Python 3 é necessário para ler a configuração do agente."

mapfile -d '' -t GAMES < <(python3 - "$CONFIG" <<'PY'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as source:
    config = json.load(source)
for game in config.get("games", []):
    if game.get("enabled", True) and game.get("name"):
        sys.stdout.buffer.write(game["name"].encode("utf-8") + b"\0")
PY
)
(( ${#GAMES[@]} > 0 )) || fail "Nenhum jogo está configurado. Execute ~/.local/bin/memcard-pc-sync --scan e tente novamente."

GAME_NAME="$(choose_game "${GAMES[@]}")" || exit 0
[[ -n "$GAME_NAME" ]] || exit 0
GAME_EXE="$(choose_file)" || exit 0
[[ -n "$GAME_EXE" && -f "$GAME_EXE" ]] || fail "O arquivo selecionado não existe."
GAME_EXE="$(realpath "$GAME_EXE")"

IS_WINE=0
case "$GAME_EXE" in
  *.exe|*.EXE) IS_WINE=1 ;;
esac
GAME_ARGS_TEXT="$(prompt_value "MemCard — argumentos" "Argumentos extras (opcional)" "")" || exit 0
ARGS_FILE="$(mktemp)"
if ! python3 - "$GAME_ARGS_TEXT" "$ARGS_FILE" <<'PY'
import shlex
import sys

try:
    arguments = shlex.split(sys.argv[1])
except ValueError as exc:
    raise SystemExit(f"Argumentos inválidos: {exc}")
with open(sys.argv[2], "wb") as target:
    for argument in arguments:
        target.write(argument.encode("utf-8") + b"\0")
PY
then
  rm -f "$ARGS_FILE"
  fail "Não consegui interpretar os argumentos extras."
fi
mapfile -d '' -t GAME_ARGS < "$ARGS_FILE"
rm -f "$ARGS_FILE"
WINE_PREFIX=""
if (( IS_WINE )); then
  WINE_PREFIX="$(prompt_value "MemCard — prefixo Wine" "Pasta do prefixo Wine/Proton" "${WINEPREFIX:-$HOME/.wine}")" || exit 0
  WINE_PREFIX="${WINE_PREFIX/#\~/$HOME}"
  [[ -d "$WINE_PREFIX" ]] || fail "O prefixo Wine não existe: $WINE_PREFIX"
  command -v wine >/dev/null 2>&1 || fail "Wine não encontrado no PATH."
else
  [[ -x "$GAME_EXE" ]] || fail "O arquivo não é executável. Marque-o como executável e rode o assistente novamente."
fi

SLUG="$(python3 - "$GAME_NAME" <<'PY'
import re
import sys
slug = re.sub(r"[^a-z0-9]+", "-", sys.argv[1].casefold()).strip("-")
print(slug or "game")
PY
)"
mkdir -p "$APPS_DIR" "$LAUNCHERS_DIR"
DESKTOP_FILE="$APPS_DIR/memcard-${SLUG}.desktop"
LAUNCHER_FILE="$LAUNCHERS_DIR/${SLUG}.sh"
if [[ -e "$DESKTOP_FILE" || -e "$LAUNCHER_FILE" ]]; then
  confirm_overwrite "$DESKTOP_FILE" || exit 0
  stamp="$(date +%Y%m%d-%H%M%S)"
  [[ ! -e "$DESKTOP_FILE" ]] || cp -a "$DESKTOP_FILE" "${DESKTOP_FILE}.backup-${stamp}"
  [[ ! -e "$LAUNCHER_FILE" ]] || cp -a "$LAUNCHER_FILE" "${LAUNCHER_FILE}.backup-${stamp}"
fi

{
  printf '#!/usr/bin/env bash\nset -euo pipefail\n'
  printf 'SYNC_BIN=%q\n' "$SYNC_BIN"
  printf 'GAME_NAME=%q\n' "$GAME_NAME"
  printf 'GAME_EXE=%q\n' "$GAME_EXE"
  if (( IS_WINE )); then
    printf 'WINE_PREFIX=%q\n' "$WINE_PREFIX"
  fi
  printf 'GAME_ARGS=('
  for arg in "${GAME_ARGS[@]}"; do printf ' %q' "$arg"; done
  printf ' )\n'
  printf 'cd -- %q\n' "$(dirname "$GAME_EXE")"
  if (( IS_WINE )); then
    printf 'exec "$SYNC_BIN" --game "$GAME_NAME" --wrap -- env WINEPREFIX="$WINE_PREFIX" wine "$GAME_EXE" "${GAME_ARGS[@]}"\n'
  else
    printf 'exec "$SYNC_BIN" --game "$GAME_NAME" --wrap -- "$GAME_EXE" "${GAME_ARGS[@]}"\n'
  fi
} > "$LAUNCHER_FILE"
chmod 755 "$LAUNCHER_FILE"

python3 - "$CONFIG" "$GAME_NAME" <<'PY'
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

config_path = Path(sys.argv[1])
game_name = sys.argv[2]
with config_path.open(encoding="utf-8") as source:
    config = json.load(source)
matches = [
    game for game in config.get("games", [])
    if str(game.get("name", "")).casefold() == game_name.casefold()
]
if len(matches) != 1:
    raise SystemExit(f"Esperado um jogo '{game_name}' na configuração; encontrados {len(matches)}.")
backup = config_path.with_name(config_path.name + ".before-desktop")
if not backup.exists():
    shutil.copy2(config_path, backup)
matches[0]["wrapped"] = True
matches[0]["launcher"] = "desktop"
matches[0]["config_path"] = ""
fd, temp_name = tempfile.mkstemp(prefix=".memcard-config-", dir=config_path.parent)
try:
    with os.fdopen(fd, "w", encoding="utf-8") as target:
        json.dump(config, target, indent=2, ensure_ascii=False)
        target.write("\n")
    os.chmod(temp_name, config_path.stat().st_mode & 0o777)
    os.replace(temp_name, config_path)
except Exception:
    Path(temp_name).unlink(missing_ok=True)
    raise
PY

desktop_escape() {
  local value="$1"
  value="${value//\\/\\\\}"
  value="${value//\"/\\\"}"
  value="${value//\$/\\\$}"
  value="${value//\`/\\\`}"
  value="${value//%/%%}"
  printf '"%s"' "$value"
}

desktop_key_escape() {
  local value="$1"
  value="${value//\\/\\\\}"
  value="${value//$'\n'/\\n}"
  value="${value//$'\r'/\\r}"
  value="${value//$'\t'/\\t}"
  printf '%s' "$value"
}

{
  printf '[Desktop Entry]\nVersion=1.0\nType=Application\n'
  printf 'Name=%s (MemCard)\n' "$(desktop_key_escape "$GAME_NAME")"
  printf 'Comment=Iniciar o jogo com sincronização MemCard\n'
  printf 'Exec=/usr/bin/env bash %s\n' "$(desktop_escape "$LAUNCHER_FILE")"
  printf 'Path=%s\n' "$(desktop_key_escape "$(dirname "$GAME_EXE")")"
  printf 'Terminal=false\nCategories=Game;\nStartupNotify=true\n'
} > "$DESKTOP_FILE"
chmod 644 "$DESKTOP_FILE"

if command -v desktop-file-validate >/dev/null 2>&1; then
  desktop-file-validate "$DESKTOP_FILE" || fail "O .desktop gerado falhou na validação."
fi
if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database "$APPS_DIR" >/dev/null 2>&1 || true
fi
if command -v systemctl >/dev/null 2>&1; then
  if ! systemctl --user restart memcard-pc-sync-watch.service >/dev/null 2>&1; then
    printf 'Aviso: não foi possível reiniciar memcard-pc-sync-watch.service; reinicie o serviço manualmente.\n' >&2
  fi
fi

printf '\nAtalho criado: %s\n' "$DESKTOP_FILE"
printf 'Lançador MemCard: %s\n' "$LAUNCHER_FILE"
printf 'Abra "%s (MemCard)" pelo menu de aplicativos. Não inicie o executável diretamente.\n' "$GAME_NAME"
'''
