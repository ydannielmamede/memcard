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

## Resultados verificados (`2026-12-19`)

| Camada | Comando / Verificação | Resultado |
|---|---|---|
| Django API v1 escrita/escopos | `.venv/bin/pytest -q saves/tests_api_v1_writes.py` (`panel`) | **PASS** — **8/8** testes (auth 401, escopos 403, CSRF, `ALLOW_RESTORE=False`, upload corrupto 422, conflito, prune, tokens sem hash + revoke, rate limit 429) |
| Django suíte completa | `.venv/bin/pytest -q` (`panel`) | **163/165** — 2 falhas pré-existentes/não relacionadas: `test_gfs_retention_policy_and_per_game_override` (borda UTC 01:39) e `test_documentation_guides_and_internal_links` (`scripts/check-docs.py` varre `desktop/node_modules/`) |
| Rust (unitários + integração + segurança) | `cargo fmt --check && cargo test --offline` (`desktop/src-tauri`) | **PASS** — **67/67** testes (`54` unitários/contrato + `13` integração incl. mapeamento 401/403/422, download SHA-256, bloqueio de upload não autorizado e execução do agente embutido via `python3`) |
| E2E real Rust ↔ Django | `cargo test --offline --test live_django_e2e -- --ignored --nocapture` contra Django efêmero em `127.0.0.1` | **PASS** — **1/1** fluxo completo (`0.16s`): auth 401, whoami, escopo 403, listagem/detalhe, favorito, retenção, pin, download SHA-256, upload corrupto 422 + válido, conflito detalhe/resolução, prune dry-run, dispositivo, prefs compartilhadas, auditoria e revogação de token → 401 |
| Frontend (TypeScript + Vitest + Vite) | `npm run typecheck && npm test && npm run build` (`desktop`) | **PASS** — `0` erros TS, **16/16** arquivos / **134/134** testes (incl. `LiveTauriFlows.test.tsx`), build Vite `491ms` |
| AppImage Linux + recursos | `NO_STRIP=1 APPIMAGE_EXTRACT_AND_RUN=1 npx tauri bundle --bundles appimage --verbose` | **PASS** — `MemCard Desktop_0.1.0_amd64.AppImage` (`106.92 MiB`), contendo `srm-memcard-preset.json`, `pc-save-sync.py` e `agent-manifest.json` |
| Execução em `HOME`/`XDG` limpo + agente embutido | AppImage com `HOME`/`XDG_DATA_HOME`/`XDG_CONFIG_HOME` em `/tmp/memcard-clean-env` + `python3 pc-save-sync.py --status` | **PASS** — `0700`/`0600`, 8 tabelas migradas, log limpo (`0` panics/segredos) e `MemCard PC Sync v1.2.6 · remote=memcard-pc: · jogos=0` |
| Ferramentas não instaladas localmente | `cargo-clippy`, `cargo-audit`, `cargo-deny` | Não executadas (ausentes no toolchain local) |
