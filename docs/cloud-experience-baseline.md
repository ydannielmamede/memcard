# Baseline: experiência de cloud saves do MemCard (Fase 0)

> Documento de referência da **Fase 0** de [`plan/memcard-cloud-experience.md`](../plan/memcard-cloud-experience.md).
> Todos os watchers permanecem **opt-in / desabilitados por padrão** até que os gates de desempenho sejam cumpridos em hardware representativo.

## 1. Inventário de agentes, clientes e versões

| Componente | Arquivo / Fonte | Versão atual | Canal / Protocolo | Modo padrão |
| --- | --- | --- | --- | --- |
| Agente Windows (Proton) | `panel/saves/client_scripts/pc_save_sync.py` (symlink `scripts/pc-save-sync.py`) | `1.2.12` | Ludusavi + rclone WebDAV (`/pc/`) | Manual / wrapper por jogo (watcher opt-in) |
| Agente Nativos / Recompilados | `panel/saves/client_scripts/switch_pc_sync.py` (symlink `scripts/switch-pc-sync.py`) | `2.5.1` | WebDAV (`/jksv/` legado) ↔ jogos Linux nativos / recompilados (sem Proton) | Manual / wrapper por jogo (watcher opt-in) |
| RetroArch | `desktop/src-tauri/src/infrastructure/local/retroarch.rs` | Scan local RO | Cloud Sync WebDAV nativo (`/retroarch/`) | Manual (sem agente paralelo) |
| Clientes WebDAV genéricos | Android / iOS / emuladores standalone | Externo | WebDAV compatível | Manual |
| Painel MemCard | `panel/` (Django REST API v1 + web) | API v1 | HTTP/HTTPS + WebDAV (`rclone serve webdav`) | Serviço de servidor |
| MemCard Desktop | `desktop/` (Tauri 2 + React) | `0.1.0` | API v1 + WebDAV + agentes locais | App desktop Linux |

**Fora de escopo explícito:** integração oficial com Steam Cloud / Steamworks, PSN, Nintendo Switch Online e acesso a saves protegidos por plataforma de console.

---

## 2. Separação de modos e mapa exato de leitura/escrita

| Modo | Como é acionado | Quando lê arquivos de save | Quando escreve / compacta / envia | Risco durante gameplay |
| --- | --- | --- | --- | --- |
| **Sync manual** | CLI (`--mode sync\|pull\|push`, `--force-pull`, `--force-push`) ou botão na UI | Somente quando o usuário solicita | Somente durante a execução explícita | Baixo (controlado pelo usuário) |
| **Wrapper de jogo** | CLI (`--game "<nome>" --wrap -- %command%`) | **Antes** de iniciar o processo do jogo (pull/check) | **Após** o processo filho encerrar (push) | Nenhum durante gameplay (processo pai apenas aguarda `wait()`) |
| **Watcher contínuo (opt-in)** | `--watch` via `systemd --user` (`memcard-pc-sync-watch.service` / `switch-sync-watch.service`) | Em eventos `inotify` ou varredura de fallback mtime | Após debounce (ou imediatamente se jogo não for detectado) | **Alto no design atual** (ver seção 3) |

---

## 3. Causa raiz isolada dos travamentos históricos

A auditoria estática do código atual e o harness `scripts/benchmark-watcher.py` isolaram os seguintes fatores concretos:

### 3.1 Agente PC (`panel/saves/client_scripts/pc_save_sync.py` v1.2.12)

1. **`IN_MODIFY` na máscara do `inotify` (`LocalDirWatcher.WATCH_MASK`, L3737–3742):**
   - Inclui `IN_MODIFY | IN_CLOSE_WRITE | IN_MOVED_TO | IN_CREATE | IN_DELETE`.
   - `IN_MODIFY` dispara repetidamente a cada chunk escrito pelo jogo durante autosave, gerando rajadas de eventos redundantes.
2. **Fallback mtime agressivo (`_snapshot_mtimes` / `wait_dirty_slugs`, L3780–3812):**
   - Quando `inotify` falha ou não encontra diretórios válidos, executa `Path.rglob("*")` + `stat()` em todas as pastas de saves a cada `timeout_s=2.0s`.
   - Além disso, o `inotify` atual é **não-recursivo** (observa apenas o topo de cada diretório em `save_dirs`).
3. **Debounce síncrono bloqueante sem fila limitada nem coalescing (`--watch`, L4093–4105):**
   - `time.sleep(config.save_debounce_seconds)` (padrão 5s) bloqueia o loop principal e **não** consolida eventos adicionais que cheguem durante o sleep.
   - Em seguida executa `sync_pc_game()` inline na mesma thread (`ludusavi backup` subprocess + SHA-256 + criação de ZIP + `rclone` subprocess).
4. **Ausência total de detecção de jogo em execução (`sync_pc_game`, L3123; `--watch`, L4083):**
   - Existe apenas `_is_steam_running()` (L1128), usado para adiar edição de `localconfig.vdf` — **não** protege gameplay.
   - Para jogos sem wrapper, autosaves durante gameplay acionam `ludusavi backup`, hashing, compactação ZIP e upload `rclone` **com o jogo aberto**.
5. **Subprocessos periódicos e checkpoint não atômico:**
   - `_is_steam_running()` executa `pgrep` a cada 15s e `stat_root_file()` executa `rclone` a cada 60s sem backoff.
   - `_save_state()` (L2405) escreve diretamente com `write_text()`, sem escrita atômica (`mkstemp` + `os.replace`).

### 3.2 Agente Nativos / Recompilados (`panel/saves/client_scripts/switch_pc_sync.py` v2.5.1)

1. **Loop de fallback mtime apertado (`run_watch_loop`, L5274–5277):**
   - Quando `inotify` está indisponível, executa `os.walk` em todos os diretórios de saves a cada `sleep_budget` de `0.25s–1.0s`.
2. **Tempestade de rechecagem durante gameplay (`L5244`):**
   - Quando `sync_game()` retorna `skipped_running`, o watcher reseta `pending_local_slugs[slug] = time.monotonic()` e reentra em `sync_game()` + varredura `/proc` a cada `local_debounce` (2s) durante toda a sessão de jogo.
3. **Descoberta remota durante gameplay (`L5113–5210`):**
   - Polling remoto pode acionar `discover_recomp_games()` e sincronizações completas mesmo com jogo ativo.
4. **Ausência de limites de recursos na unit systemd (`switch_agent.rs:1197–1211`):**
   - Diferente de `memcard-pc-sync-watch.service` (`Nice=19`, `IOSchedulingClass=idle`, `CPUQuota=25%`), `switch-sync-watch.service` não define limites de CPU nem classe de I/O ocioso.

---

## 4. Perfis de processos ativos e política fail-safe

| Origem / Plataforma | Sinais de processo esperado | Comportamento fail-safe quando detecção falhar |
| --- | --- | --- |
| Steam / Proton | `reaper`, `wine*`, `proton`, executáveis dentro de `steamapps/common/` | **Não ler nem compactar imediatamente.** Exigir janela de estabilidade (tamanho + mtime inalterados) ou adiar para sync manual/wrapper |
| Heroic / Lutris / Desktop | Comando filho do wrapper ou executável configurado em `process_names` | Idem: na dúvida, adiar upload até confirmação de encerramento ou ação manual |
| Nativos / Recompilados | `game.process_names` (via `/proc` no Linux, `tasklist` no Windows, `ps` no macOS) | Se `process_names` estiver vazio ou `/proc` inacessível, tratar como **indeterminado** e aplicar janela de estabilidade / adiar |
| Emuladores standalone | `eden`, `ryujinx`, `sudachi`, `citron`, `yuzu` | Nunca tocar em saves enquanto processo estiver ativo; RetroArch usa Cloud Sync próprio |

**Regra invariante:** se a detecção de processo falhar ou retornar estado desconhecido, o watcher **não** pode assumir que o jogo fechou.

---

## 5. Protocolo reproduzível de benchmark

### 5.1 Coleta sintética (isolamento de causa raiz, sem GPU nem saves pessoais)

```bash
python3 scripts/benchmark-watcher.py \
  --mode synthetic \
  --output-json docs/benchmarks/phase0-baseline.json \
  --output-md docs/benchmarks/phase0-baseline.md
```

- Cria um conjunto temporário de saves sintéticos (zero arquivos pessoais).
- Compara baseline (watcher desligado) vs reprodução do comportamento atual de `pc_save_sync.LocalDirWatcher` (`IN_MODIFY`, scan/hash/ZIP durante escritas ativas).
- Registra p50/p95/p99 do loop de frame-pacing sintético, stutters (>2× p50), CPU%, RSS, eventos `inotify`, leituras/compactações feitas durante jogo ativo e CPU ociosa.
- **Limitação explícita:** o modo sintético **não** mede frametime real de GPU; portanto emite sempre `verdict: "INCONCLUSIVE_NO_GPU_FRAMETIME"` para o gate de frametime real e jamais aprova ativação padrão do watcher.

### 5.2 Coleta real de frametime (MangoHud CSV)

Para avaliar os gates reais em hardware representativo (mesmo jogo, mesma cena, mesma duração, mesmos saves):

```bash
# 1. Executar cena de referência com watcher DESLIGADO -> off.csv
# 2. Executar mesma cena com watcher LIGADO -> on.csv
python3 scripts/benchmark-watcher.py \
  --mangohud-off off.csv \
  --mangohud-on on.csv \
  --idle-cpu-pct <medido> \
  --active-game-save-reads <medido> \
  --output-json docs/benchmarks/mangohud-result.json \
  --output-md docs/benchmarks/mangohud-result.md
```

### 5.3 Critérios do gate de desempenho (todos obrigatórios)

- Nenhum travamento perceptível durante gameplay.
- Regressão de frametime **p95 <= +2,0%** em teste repetido.
- Regressão de frametime **p99 <= +3,0%** em teste repetido.
- CPU ociosa média **<= 0,5%** de um core.
- **0** leituras/escritas/compactações de saves enquanto o jogo relacionado estiver ativo.
- Se o ambiente não fornecer medição confiável de GPU/frametime, o veredito é **INCONCLUSIVE** (fase **não** passa).

### 5.4 Artefato baseline coletado

- [`docs/benchmarks/phase0-baseline.md`](benchmarks/phase0-baseline.md)
- [`docs/benchmarks/phase0-baseline.json`](benchmarks/phase0-baseline.json)
