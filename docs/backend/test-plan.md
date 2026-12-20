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
| Rust (unitários + contrato + integração + segurança) | `cargo fmt && cargo test --offline` (`desktop/src-tauri`) | **PASS** — `0 warnings`, **63/63** testes (`54` unitários/contrato + `9` integração incl. 4 de regressão de segurança), `0.03s` |
| Frontend (TypeScript + Vitest + Vite) | `npm run typecheck && npm test && npm run build` (`desktop`) | **PASS** — `0` erros TS, **15/15** arquivos / **127/127** testes, build Vite `422ms` |
| Release binary Linux | `CARGO_NET_OFFLINE=true NO_STRIP=1 npx tauri build --bundles appimage` + `ldd` | **PASS** — `target/release/memcard-desktop` (`21M`, `0 warnings`, `libsqlite3.so.0`, `libdbus-1.so.3`, `libwebkit2gtk-4.1.so.0`, `libgtk-3.so.0`, `libsoup-3.0.so.0`, `libjavascriptcoregtk-4.1.so.0`, `libcrypto.so.4`, `libssl.so.4` resolvidos; zero ausentes) |
| AppImage Linux | `CARGO_NET_OFFLINE=true NO_STRIP=1 APPIMAGE_EXTRACT_AND_RUN=1 npx tauri bundle --bundles appimage --verbose` | **PASS** — `MemCard Desktop_0.1.0_amd64.AppImage` (`106.66 MiB`), `srm-memcard-preset.json` empacotado em `usr/lib/MemCard Desktop/resources/` |
| Execução offline em ambiente limpo | AppImage com `XDG_DATA_HOME`/`XDG_CONFIG_HOME` em `/tmp/memcard-clean-env` | **PASS** — `br.memcard.desktop/` (`0700`), `logs/` (`0700`), `memcard.db*` (`0600`, 8 tabelas, `schema_migrations` v1, 3 automações em `0`), `logs/memcard-desktop.log` (`0600`, startup limpo, zero panics/segredos) |
| Ferramentas não instaladas localmente | `cargo-clippy`, `cargo-audit`, `cargo-deny` | Não executadas (ausentes no toolchain local) |
