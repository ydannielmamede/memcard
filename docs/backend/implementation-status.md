# Status de implementação — Backend Desktop MemCard

Última atualização: `2026-12-20`.

| Fase | Descrição | Status | Observações |
|---|---|---|---|
| Fase 0 | Descoberta e inventários (`docs/backend/*.md`) | Concluída | 14 docs criados; confirmados vs candidatos separados |
| Fase 1 | Fundação Rust/Tauri (`domain`, `ports`, `logging`, `capabilities`) | Concluída | `domain/{errors,models,redaction}`, `ports/*`, `logging.rs`, capabilities mínimas e CSP restritiva |
| Fase 2 | Persistência SQLite (`rusqlite`, migrações, cache offline) | Concluída | `0001_initial.sql` (8 tabelas), migrações idempotentes, `0700`/`0600`, automações `false` por padrão |
| Fase 3 | Integrações locais (FS seguro, Keyring, VDF/SRM, `pc-agent`, RetroArch) | Concluída | `authorized_roots`, `atomic`, `archive`, `keyring_store`, `vdf`, `srm` + preset embutido, `pc_agent`, `retroarch` read-only |
| Fase 4 | Camada de aplicação e comandos Tauri tipados | Concluída | 56 comandos IPC tipados em `src/commands/{app,server,server_writes,local,srm,webdav}.rs` + `use_cases*.rs` (incl. `pc_agent_force_pull`) |
| Fase 5 | Adaptadores de rede (MemCard API v1 + WebDAV) | Concluída | API v1 completa (leitura + escrita + admin com escopos `write`/`admin` + `GET /api/v1/me/`) + WebDAV `OPTIONS`/`PROPFIND` |
| Fase 6 | `OperationManager` (progresso, cancelamento, locks) | Concluída | `jobs.rs` + `memcard://operation-progress`, cobrindo scan, agente PC, download, upload, restore, resolução de conflito e prune |
| Fase 7 | Revisão de segurança (`rust-reviewer` / `security-reviewer`) | Concluída | Todos os CRITICAL/HIGH corrigidos; CSRF em sessão POST, `401` vs `403 insufficient_scope`/`restore_disabled`, cap 64 MiB upload / 256 MiB download, agente embutido não-symlink e não-gravável |
| Fase 8 | Ponte IPC tipada no frontend (`tauriClient`, `BackendContext`) | Concluída | Todas as telas (`Connect`, `Overview`, `Games`, `GameDetail`, `Conflicts`, `PcSync`, `Storage`, `Integrations`, `Settings`) conectadas ao backend real em Tauri, com fallback determinístico preservado fora do Tauri |
| Fase 9 | Build Linux de produção e AppImage | Concluída | Binário release (`0 warnings`, `42.29s`) + `MemCard Desktop_0.1.0_amd64.AppImage` (`107.03 MiB`) com `pc-save-sync.py` (`v1.2.7`), `agent-manifest.json`, `srm-memcard-preset.json` e `libsqlite3.so.0`, validado em `HOME`/`XDG` isolado |

## Prioridades 1–5 (conexão ponta a ponta) — Status

- **Prioridade 1 (UI real ↔ backend):** Concluída — `Connect`, `Overview`, `Games`, `GameDetail`, `Conflicts`, `Storage`, `Integrations`, `PcSync` e `Settings` exibem dados reais, loading, erro, cache offline e ação `Atualizar`.
- **Prioridade 2 (APIs de escrita v1):** Concluída — `panel/saves/api_v1_writes.py` com escopos `write`/`admin`, CSRF em sessão, integridade de upload, confirmação explícita e auditoria.
- **Prioridade 3 (fluxo híbrido de saves):** Concluída — `pc-save-sync.py` embutido no AppImage (`python3` + Ludusavi + rclone/WebDAV) + download/upload manual direto via API v1 + conflitos reais selecionáveis.
- **Prioridade 4 (local vs servidor):** Concluída — tema, modo compacto e `allowInsecureLocalHttp` isolados no SQLite local; dispositivos, retenção compartilhada, tokens e auditoria gerenciados no servidor.
- **Prioridade 5 (validação ponta a ponta):** Concluída — `tests_pc_sync_notifications.py` + `tests_api_v1_writes.py` (`13/13`), `cargo test --offline` (`74/74`), E2E real Rust ↔ Django (`1/1`, execução anterior), Vitest (`16/16` arquivos, `147/147` testes) e AppImage testado em ambiente limpo.

## Correções da navegação real no AppImage (`2026-12-20`)

1. **Atalhos `.desktop` Steam (64-bit `rungameid`):** corrigido `Exec=xdg-open steam://rungameid/<id64>` usando `((u64::from(appid_u32)) << 32) | 0x0200_0000` em `srm.rs` e `memcard_srm_desktop.py`; `launchId` exposto na prévia.
2. **Fluxo Steam e SRM sem mocks:** `SteamSrmPage.tsx` redesenhado em modo Tauri como assistente real em 4 etapas (01 Detecção, 02 Diff/backup do parser, 03 Parse/Save no SRM + recarregar `shortcuts.vdf`, 04 Prévia/publicação de `.desktop` com `appId → launchId`).
3. **Capas e banners reais + polimento de Jogos:** endpoints `/api/v1/games/<id>/cover/` e `/banner/` no Django, proxy autenticado em Rust com `media-cache/` (`0700`/`0600`) retornando `data:` URLs (`server_get_game_media`), componente `GameCover` e visual aprimorado em `GamesPage`/`GameDetailPage` (banner translúcido, grade/tabela e filtros).
4. **Badge e tela de Conflitos dinâmicos:** `Sidebar.tsx` lê `backend.overview?.openConflicts` (oculta em `0`, nunca estático `"2"`); `ConflictsPage.tsx` ganhou filtros `Abertos`/`Resolvidos`/`Todos` e atualização imediata do badge após resolução.
5. **Tema obrigatório do sistema:** `UiPrefs.tsx` segue continuamente `matchMedia("(prefers-color-scheme: light)")` + `@tauri-apps/api/window` (`theme()`/`onThemeChanged()`) no runtime Tauri, sem override manual; `SettingsPage.tsx` exibe indicador somente leitura.
6. **Sanitização de ambiente do agente PC no AppImage:** `pc_agent.rs` remove `PYTHONHOME`, `PYTHONPATH`, `VIRTUAL_ENV`, `APPIMAGE`, `APPDIR` e variáveis GTK/Qt/Perl, filtra `LD_LIBRARY_PATH`, `XDG_DATA_DIRS` e `PATH` descartando `/.mount_`, `$APPDIR` e `$VIRTUAL_ENV/bin`, e prioriza o `python3` do host (`find_host_python3()`), corrigindo `ModuleNotFoundError: No module named 'encodings'`.
7. **Capas `2:3` SteamGridDB sem distorção e hero banner estilo Steam:** endpoints `POST /api/v1/games/<id>/fetch-cover/` e `/fetch-banner/` no Django + `server_fetch_game_media_sgdb` no Rust; `GameCover` usa `object-fit: contain` em quadros `aspect-ratio: 2 / 3` na lista/grade/detalhe; `GameDetailPage.tsx` posiciona o banner atrás de todo o cabeçalho superior com scrim adaptável aos temas claro/escuro e busca automática/manual do SteamGridDB quando configurado no servidor.
8. **Wrappers explícitos (`Opção B`) + notificações de abertura/fechamento + serviço `--watch` opcional:** `pc-save-sync.py` atualizado para `v1.2.7` com notificações confiáveis via `notify-send` / `gdbus` ao abrir (`MemCard ativo`) e fechar (`Save enviado para o servidor` / `já está atualizado`) o jogo, proteção contra caminhos efêmeros `/tmp/.mount_*` e flag `--no-auto-wrap`. Na aba **PC e sincronização**, novos controles instalam/atualizam `~/.local/bin/memcard-pc-sync`, ativam/removem wrappers (bloqueando com a Steam aberta) e oferecem o serviço `systemd --user` `memcard-pc-watch.service` opcional e desligado por padrão.
9. **Restauração PC datada + carregamento em 1 clique no desktop:** `restore_version_to_active` gera um novo `.zip` com timestamp estritamente mais recente em `pc/<Jogo>/`; novo comando `pc_agent_force_pull` (com `archiveName?` opcional); em `GameDetailPage.tsx`, a confirmação inline de **Restaurar** inclui checkbox marcada por padrão (**Também aplicar este save neste PC agora**) + botão **Carregar neste PC** no cabeçalho; em `PcSyncPage.tsx`, botão **Puxar do servidor** com confirmação inline por jogo.
10. **Correção de cache WebDAV + restauração cross-prefix (`v1.2.8`):** `saves-webdav` configurado com `--dir-cache-time 1s --poll-interval 0` em `docker-compose.yml`; `pc-save-sync.py` atualizado para `v1.2.8` com `--archive <arquivo.zip>` direto e propagação automática entre prefixos (ex.: Wine/Windows ↔ Steam Proton sem clobber em pacotes multi-prefixo); `pc_agent.rs` atualiza automaticamente `~/.local/bin/memcard-pc-sync` quando o recurso embutido é mais recente.

## Limites e pendências documentadas

- **Integrações candidatas não implementadas:** SteamGridDB sem chave do usuário, cloud APIs de Epic/GOG/Heroic/Lutris, acesso direto a Switch/JKSV e sync direto Android permanecem como candidatas em `integration-inventory.md`.
- **Dependências externas opcionais do agente PC:** o script `pc-save-sync.py` está embutido no AppImage e requer `python3` no host; para sincronização automática completa via WebDAV são necessários `ludusavi` e `rclone`.
- **2 falhas pré-existentes no Django (`panel/saves/tests.py`):** `test_gfs_retention_policy_and_per_game_override` (borda de meia-noite UTC) e `test_documentation_guides_and_internal_links` (`scripts/check-docs.py` percorre `desktop/node_modules/`). Não foram introduzidas por estas mudanças.
- **Backlog técnico MEDIUM/LOW:** ver `docs/backend/security-review.md`.
