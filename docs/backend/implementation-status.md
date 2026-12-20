# Status de implementação — Backend Desktop MemCard

Última atualização: `2026-12-19`.

| Fase | Descrição | Status | Observações |
|---|---|---|---|
| Fase 0 | Descoberta e inventários (`docs/backend/*.md`) | Concluída | 14 docs criados; confirmados vs candidatos separados |
| Fase 1 | Fundação Rust/Tauri (`domain`, `ports`, `logging`, `capabilities`) | Concluída | `domain/{errors,models,redaction}`, `ports/*`, `logging.rs`, capabilities mínimas e CSP restritiva |
| Fase 2 | Persistência SQLite (`rusqlite`, migrações, cache offline) | Concluída | `0001_initial.sql` (8 tabelas), migrações idempotentes, `0700`/`0600`, automações `false` por padrão |
| Fase 3 | Integrações locais (FS seguro, Keyring, VDF/SRM, `pc-agent`, RetroArch) | Concluída | `authorized_roots`, `atomic`, `archive`, `keyring_store`, `vdf`, `srm` + preset embutido, `pc_agent`, `retroarch` read-only |
| Fase 4 | Camada de aplicação e comandos Tauri tipados | Concluída | 32 comandos IPC tipados em `src/commands/{app,server,local,srm,webdav}.rs` + `use_cases.rs` |
| Fase 5 | Adaptadores de rede (MemCard API v1 + WebDAV) | Concluída | API v1 completa (leitura + escrita + admin com escopos `write`/`admin` + `GET /api/v1/me/`) + WebDAV `OPTIONS`/`PROPFIND` |
| Fase 6 | `OperationManager` (progresso, cancelamento, locks) | Concluída | `jobs.rs` + `memcard://operation-progress`, cobrindo scan, agente PC, download, upload, restore, resolução de conflito e prune |
| Fase 7 | Revisão de segurança (`rust-reviewer` / `security-reviewer`) | Concluída | Todos os CRITICAL/HIGH corrigidos; CSRF em sessão POST, `401` vs `403 insufficient_scope`/`restore_disabled`, cap 64 MiB upload / 256 MiB download, agente embutido não-symlink e não-gravável |
| Fase 8 | Ponte IPC tipada no frontend (`tauriClient`, `BackendContext`) | Concluída | Todas as telas (`Connect`, `Overview`, `Games`, `GameDetail`, `Conflicts`, `PcSync`, `Storage`, `Integrations`, `Settings`) conectadas ao backend real em Tauri, com fallback determinístico preservado fora do Tauri |
| Fase 9 | Build Linux de produção e AppImage | Concluída | Binário release (`0 warnings`, `38.18s`) + `MemCard Desktop_0.1.0_amd64.AppImage` (`106.92 MiB`) com `pc-save-sync.py`, `agent-manifest.json` e `srm-memcard-preset.json`, validado em `HOME`/`XDG` isolado |

## Prioridades 1–5 (conexão ponta a ponta) — Status

- **Prioridade 1 (UI real ↔ backend):** Concluída — `Connect`, `Overview`, `Games`, `GameDetail`, `Conflicts`, `Storage`, `Integrations`, `PcSync` e `Settings` exibem dados reais, loading, erro, cache offline e ação `Atualizar`.
- **Prioridade 2 (APIs de escrita v1):** Concluída — `panel/saves/api_v1_writes.py` com escopos `write`/`admin`, CSRF em sessão, integridade de upload, confirmação explícita e auditoria.
- **Prioridade 3 (fluxo híbrido de saves):** Concluída — `pc-save-sync.py` embutido no AppImage (`python3` + Ludusavi + rclone/WebDAV) + download/upload manual direto via API v1 + conflitos reais selecionáveis.
- **Prioridade 4 (local vs servidor):** Concluída — tema, modo compacto e `allowInsecureLocalHttp` isolados no SQLite local; dispositivos, retenção compartilhada, tokens e auditoria gerenciados no servidor.
- **Prioridade 5 (validação ponta a ponta):** Concluída — `tests_api_v1_writes.py` (`8/8`), `cargo test --offline` (`67/67`), E2E real Rust ↔ Django (`1/1`), Vitest (`16/16` arquivos, `134/134` testes) e AppImage testado em ambiente limpo.

## Limites e pendências documentadas

- **Integrações candidatas não implementadas:** SteamGridDB sem chave do usuário, cloud APIs de Epic/GOG/Heroic/Lutris, acesso direto a Switch/JKSV e sync direto Android permanecem como candidatas em `integration-inventory.md`.
- **Dependências externas opcionais do agente PC:** o script `pc-save-sync.py` está embutido no AppImage e requer `python3` no host; para sincronização automática completa via WebDAV são necessários `ludusavi` e `rclone`.
- **2 falhas pré-existentes no Django (`panel/saves/tests.py`):** `test_gfs_retention_policy_and_per_game_override` (borda de meia-noite UTC) e `test_documentation_guides_and_internal_links` (`scripts/check-docs.py` percorre `desktop/node_modules/`). Não foram introduzidas por estas mudanças.
- **Backlog técnico MEDIUM/LOW:** ver `docs/backend/security-review.md`.
