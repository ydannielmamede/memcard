# Plano de testes — Backend Desktop MemCard

## Camadas de teste

1. **Testes unitários Rust (`src-tauri/src/`)**:
   - `domain/errors.rs` e `domain/redaction.rs` (conversão DTO, redação de Bearer/Basic/mc_*/senhas).
   - `infrastructure/filesystem/` (path traversal `../`, bytes nulos, fuga via symlink, atomic write + backup, SHA-256, zip-slip, limite de entradas e bytes descompactados).
   - `infrastructure/credentials/` (contrato `CredentialStore`, `InMemoryCredentialStore`, comportamento sem fallback plaintext).
   - `infrastructure/network/url_policy.rs` (HTTPS obrigatório, exceção local explícita, bloqueio de downgrade/redirect externo).
   - `infrastructure/local/vdf.rs` (parser binário `shortcuts.vdf`, truncado, profundidade excessiva, tipos VDF).
2. **Testes de integração Rust**:
   - `infrastructure/db/`: migração de banco vazio, idempotência, foreign keys, CRUD completo, automações `false` por padrão, zero segredos.
   - `infrastructure/local/`: SRM aberto recusado, diff/backup/apply preservando outros parsers e `romDirectory`, `.desktop` preservando arquivos de terceiros, validação magic-byte de ícones, `pc_agent` com caminhos inválidos/sem permissão, `retroarch` read-only hashing.
   - `infrastructure/network/`: servidor mock local (`tokio::net::TcpListener`) cobrindo todos os endpoints REST v1, `POST /api/scan/`, `401`, API incompatível, `429 Retry-After`, timeout, limite de tamanho, WebDAV `OPTIONS`/`PROPFIND`, zero vazamento de segredos.
   - `tests/backend_integration.rs`: fluxos end-to-end de use cases, cache offline, cancelamento cooperativo e lock de concorrência.
3. **Testes frontend (`desktop/src/services/__tests__/`)**:
   - `tauriClient.test.ts` e `BackendContext.test.tsx` (mocks de `invoke`, mapeamento de códigos de erro para diálogos Figma, automações persistidas, fallback seguro fora do Tauri).
4. **Validação Linux / AppImage**:
   - Build de produção e execução isolada com `XDG_DATA_HOME`/`XDG_CONFIG_HOME` em `/tmp/memcard-clean-env` verificando criação do banco, migrações, log e startup sem internet.

## Resultados verificados (`2026-12-20`)

| Camada | Comando / Verificação | Resultado |
|---|---|---|
| Django API v1 escrita/escopos/mídia | `.venv/bin/pytest -q saves/tests_api_v1_writes.py` (`panel`) | **PASS** — **10/10** testes (auth 401, escopos 403, CSRF, `ALLOW_RESTORE=False`, upload corrupto 422, conflito, prune, tokens sem hash + revoke, rate limit 429, capas/banners autenticados `cover`/`banner` e busca SteamGridDB `fetch-cover`/`fetch-banner`) |
| Django suíte completa | `.venv/bin/pytest -q` (`panel`, execução anterior) | **163/165** — 2 falhas pré-existentes/não relacionadas: `test_gfs_retention_policy_and_per_game_override` (borda UTC 01:39) e `test_documentation_guides_and_internal_links` (`scripts/check-docs.py` varre `desktop/node_modules/`) |
| Rust (unitários + integração + segurança) | `cargo fmt && cargo test --offline` (`desktop/src-tauri`) | **PASS** — **72/72** testes (`57` unitários/contrato incl. `filter_colon_env_strips_appimage_mount_and_venv`, `sanitize_child_env_clears_poisoned_python_env` e `steam_rungameid_64_computes_non_steam_shortcut_id` + `15` integração incl. `game_media_caches_data_url_and_clears_on_disconnect`, `sgdb_fetch_clears_stale_media_cache`, mapeamento 401/403/422, download SHA-256, bloqueio de upload não autorizado e execução do agente embutido via `python3`); `0` warnings |
| E2E real Rust ↔ Django | `cargo test --offline --test live_django_e2e -- --ignored --nocapture` contra Django efêmero em `127.0.0.1` | **PASS** — **1/1** fluxo completo (`0.16s`, execução anterior; teste compila sem alterações na rodada atual) |
| Frontend (TypeScript + Vitest + Vite) | `npm run typecheck && npm test && npm run build` (`desktop`) | **PASS** — `0` erros TS, **16/16** arquivos / **141/141** testes (incl. `LiveTauriFlows.test.tsx`: assistente SRM 4 etapas sem mocks com `launchId` 64-bit, capas `2:3` `object-fit: contain`, hero banner estilo Steam, auto-busca SteamGridDB, badge dinâmico de conflitos e tema obrigatório do sistema), build Vite `629ms` |
| AppImage Linux + recursos | `CARGO_NET_OFFLINE=true NO_STRIP=1 APPIMAGE_EXTRACT_AND_RUN=1 npx tauri bundle --bundles appimage --verbose` | **PASS** — `MemCard Desktop_0.1.0_amd64.AppImage` (`106.99 MiB`), contendo `srm-memcard-preset.json`, `pc-save-sync.py`, `agent-manifest.json` e `libsqlite3.so.0` |
| Execução em `HOME`/`XDG` limpo + agente embutido | `AppRun` extraído em `/tmp/memcard-clean-env` + `python3 pc-save-sync.py --status` | **PASS** — recursos verificados e `MemCard PC Sync v1.2.6 · remote=memcard-pc: · jogos=0` |
| Ferramentas não instaladas localmente | `cargo-clippy`, `cargo-audit`, `cargo-deny` | Não executadas (ausentes no toolchain local) |
