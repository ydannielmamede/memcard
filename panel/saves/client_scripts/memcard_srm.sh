#!/usr/bin/env bash
set -euo pipefail

USER_DATA_DIR="${SRM_USER_DATA_DIR:-${1:-}}"
if [[ -z "$USER_DATA_DIR" ]]; then
  CONFIG_BASE="${XDG_CONFIG_HOME:-$HOME/.config}"
  CANDIDATES=(
    "$CONFIG_BASE/steam-rom-manager/userData"
    "$HOME/.var/app/com.steamgriddb.steam-rom-manager/config/steam-rom-manager/userData"
    "$HOME/.var/app/com.steamgriddb.steam-rom-manager/.config/steam-rom-manager/userData"
  )
  for candidate in "${CANDIDATES[@]}"; do
    if [[ -f "$candidate/userConfigurations.json" ]]; then
      USER_DATA_DIR="$candidate"
      break
    fi
  done
  if [[ -z "$USER_DATA_DIR" ]]; then
    for candidate in "${CANDIDATES[@]}"; do
      if [[ -d "$candidate" ]]; then
        USER_DATA_DIR="$candidate"
        break
      fi
    done
  fi
fi

if [[ -z "$USER_DATA_DIR" || ! -d "$USER_DATA_DIR" ]]; then
  printf 'Erro: não encontrei os dados do Steam ROM Manager.\n' >&2
  printf 'Abra o SRM uma vez e feche-o, depois execute este script novamente.\n' >&2
  printf 'Ou informe a pasta userData: bash memcard-srm.sh "/caminho/para/userData"\n' >&2
  exit 1
fi

PARSER_JSON="$(cat <<'MEMCARD_PRESET_JSON'
__MEMCARD_PRESET_JSON__
MEMCARD_PRESET_JSON
)"

python3 - "$USER_DATA_DIR/userConfigurations.json" "$PARSER_JSON" <<'PY'
import json
import os
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path

config_path = Path(sys.argv[1])
parser_template = json.loads(sys.argv[2])

if config_path.exists():
    try:
        configs = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise SystemExit(f"Erro: não foi possível ler {config_path}: {exc}")
    if not isinstance(configs, list) or any(not isinstance(item, dict) for item in configs):
        raise SystemExit(f"Erro: formato inesperado em {config_path}; nenhum arquivo foi alterado.")
else:
    configs = []

title = parser_template["configTitle"]
matches = [
    index for index, config in enumerate(configs)
    if config.get("configTitle") == title
]
if len(matches) > 1:
    raise SystemExit(
        f"Erro: há {len(matches)} parsers chamados {title!r}; "
        "remova a duplicata manualmente e tente novamente."
    )

if matches:
    index = matches[0]
    current = configs[index]
    parser_template["parserId"] = current.get("parserId") or parser_template["parserId"]
    if current.get("romDirectory"):
        parser_template["romDirectory"] = current["romDirectory"]
    configs[index] = parser_template
    action = "atualizado"
else:
    configs.append(parser_template)
    action = "adicionado"

backup_path = None
if config_path.exists():
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_path = config_path.with_name(f"{config_path.name}.memcard-backup-{stamp}")
    suffix = 1
    while backup_path.exists():
        backup_path = config_path.with_name(
            f"{config_path.name}.memcard-backup-{stamp}-{suffix}"
        )
        suffix += 1
    shutil.copy2(config_path, backup_path)

config_path.parent.mkdir(parents=True, exist_ok=True)
fd, temp_name = tempfile.mkstemp(prefix=".memcard-srm-", dir=config_path.parent)
try:
    with os.fdopen(fd, "w", encoding="utf-8") as target:
        json.dump(configs, target, indent=4, ensure_ascii=False)
        target.write("\n")
    if config_path.exists():
        os.chmod(temp_name, config_path.stat().st_mode & 0o777)
    os.replace(temp_name, config_path)
except Exception:
    Path(temp_name).unlink(missing_ok=True)
    raise

print(f"Parser MemCard {action}: {config_path}")
if backup_path:
    print(f"Backup criado: {backup_path}")
print("Abra o Steam ROM Manager, escolha a pasta dos jogos no parser e clique em Parse.")
PY
