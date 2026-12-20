# Revisão de segurança — Backend Desktop MemCard

Status: **Revisado (CRITICAL/HIGH remediados)** — revisões independentes concluídas via `rust-reviewer` e `security-reviewer` em `2026-12-19`, com todas as falhas CRITICAL e HIGH corrigidas e cobertas por testes de regressão.

## Linha de base verificada

- Zero blocos `unsafe` e zero `#[allow(...)]` em `desktop/src-tauri/src/`.
- Zero SQL injection (queries parametrizadas via `rusqlite`).
- Zero invocação de shell (subprocesses restritos a allowlist fixa do `memcard-pc-sync`: `--status`, `--scan`, `--mode sync`, argumentos separados).
- Zero segredos hardcoded (chave `SGDB_API_KEY` do script legado `panel/saves/client_scripts/memcard_srm_desktop.py` não foi portada).
- TLS/HTTPS obrigatório por padrão para servidor MemCard e WebDAV, sem desabilitar validação de certificado e com bloqueio de downgrade/redirect externo.
- Capabilities Tauri mínimas em `desktop/src-tauri/capabilities/default.json` (`core:default`, `core:event:allow-listen`, `core:event:allow-unlisten`; sem `shell`, sem `fs` irrestrito).
- CSP restritiva em `desktop/src-tauri/tauri.conf.json` (`default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self' data:; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'`).
- Diretórios e arquivos sensíveis com permissões estritas verificadas em execução limpa: `br.memcard.desktop/` (`0700`), `logs/` (`0700`), `memcard.db*` (`0600`) e `logs/memcard-desktop.log` (`0600`).

## Achados CRITICAL e HIGH remediados

1. **Caminhos IPC não restritos (CRITICAL/HIGH):** `ensure_allowed_path` passou a validar `authorized_roots` e diretórios descobertos em `conflict_download_copy`, `retroarch_scan_local`, `srm_detect`, `srm_preview_parser_diff`, `srm_apply_parser`, `srm_preview_desktop_launchers` e `srm_apply_desktop_launchers` (com limite de 10 em `extra_steam_roots`).
2. **Cópia isolada e oráculo SHA-256 (HIGH):** `path_safety.rs` ganhou `MAX_COPY_BYTES = 256 MiB`, rejeição de symlinks na origem via `symlink_metadata`, validação de formato de `expected_sha256` (64 hex) e remoção de `actual_sha256` das mensagens de erro de mismatch.
3. **Symlinks, permissões e leituras sem teto (HIGH):** `atomic.rs` e `srm.rs` passaram a usar `OpenOptionsExt::mode` na criação de temporários, rejeitar symlinks no destino / `userConfigurations.json`, propagar erros de permissão de backup, usar leitura limitada (`file.take(MAX_SRM_CONFIG_BYTES + 1)`), restringir `entry.icon` explícito a `icon_dirs`; `retroarch.rs` recebeu `MAX_HASH_FILE_BYTES = 64 MiB`.
4. **Falhas silenciadas ao excluir credenciais e limpeza de cache (CRITICAL):** `server_disconnect` e `webdav_disconnect` agora propagam erros de `credentials.delete`, e `clear_cache()` foi adicionado ao `AppRepository`/`SqliteRepository` e invocado na desconexão; rollback do keyring em falha de escrita no SQLite (`server_connect` e `webdav_save_and_test`).
5. **I/O síncrono em `async fn` (HIGH):** chamadas síncronas de keyring (`sync-secret-service` / D-Bus), SQLite e log foram movidas para `tokio::task::spawn_blocking` em `use_cases.rs`.
6. **Subprocesso `pc_agent` (HIGH):** `tokio::fs::symlink_metadata` rejeita symlinks e arquivos graváveis por grupo/outros (`& 0o022 != 0`); adicionada janela de timeout de `3s` em `stdout_task`/`stderr_task` após `child.wait()`.
7. **Política de URL e override de TLS por IPC (HIGH/MEDIUM):** `url_policy.rs` rejeita `query`/`fragment` em URLs base e inclui IPv6 ULA (`fc00::/7`) em `is_local_or_private_host`; `use_cases.rs` exige a configuração persistida `settings.allow_insecure_local_http`.
8. **Operações, mutex e erros (HIGH):** `ErrorCode::as_str()` passou a retornar `SCREAMING_SNAKE_CASE` em `OperationGuard::fail`; `Drop` de `OperationGuard` persiste `Cancelled` e emite evento; recuperação de `PoisonError` em `jobs.rs` e `logging.rs`; falha explícita quando `trigger_scan` retorna `accepted == false`; deserialização estrita de `scopes_json`.
9. **Redação e integridade de logs (HIGH/MEDIUM):** `redaction.rs` expandido (`bearer\t`, `bearer%20`, `basic\t`, `basic%20`, `authorization:`, `x-api-key`, `api_key`, `cookie:`, `set-cookie:`, `password:`, `secret:`, `token:`, `token%3d`), `CredentialStoreStatusDto.message` redigido em `keyring_store.rs` e `\r`/`\n` removidos de `operation_id` em `logging.rs`.
10. **Testes de regressão:** 4 novos testes de segurança adicionados em `desktop/src-tauri/tests/backend_integration.rs` (e posteriormente mais 4 testes cobrindo mapeamento `401`/`403`/`422`, SHA-256 em download, restrição de upload e agente embutido — totalizando `67/67` testes Rust passando + `8/8` testes Django API v1 + `1/1` E2E real Rust ↔ Django).
11. **Controles adicionados nas APIs de escrita e agente embutido (Prioridades 1–5):**
    - Escopos `write` e `admin` separados em `ApiToken.VALID_SCOPES`, retornando `403 insufficient_scope` (distinto de `401 unauthorized`).
    - POST autenticado por cookie de sessão exige verificação CSRF explícita (`CsrfViewMiddleware.process_view`) e bloqueia usuários `readonly`. Query string `?token=` nunca é aceita em escrita.
    - `ALLOW_RESTORE=False` bloqueia upload e restore no servidor (`403 restore_disabled`), e `allow_restore` é *fail-closed* (`false`) ao carregar perfil offline do SQLite.
    - Upload multipart limitado a `64 MiB` (Rust + Django), validado por `ensure_allowed_path`, rejeição de symlink e Save Sanity Check (`422 corrupt_save` salvo `force_corrupt`).
    - Download de versão limitado a `256 MiB`, com verificação de `X-MemCard-SHA256` e gravação isolada sem sobrescrita em `~/Downloads/MemCard/<slug>/`.
    - Execução do agente embutido `resources/pc-save-sync.py` verifica não-symlink e permissão não gravável por grupo/outros (`& 0o022 == 0`) antes de chamar `python3` com allowlist estrita.
    - `GET /api/v1/tokens/` nunca expõe `token_hash` ou token bruto; `GET/POST /api/v1/settings/shared/` aceita apenas chaves não-secretas da whitelist.

## Itens MEDIUM/LOW adiados (backlog técnico documentado)

- **Modularização de arquivos acima do teto suave de 800 linhas:** `desktop/src-tauri/src/infrastructure/local/srm.rs` (`1166` linhas) e `desktop/src-tauri/src/infrastructure/network/memcard_api.rs` (`1279` linhas) funcionam e estão testados, mas podem ser divididos em submódulos em manutenção futura.
- **Reuso de `reqwest::Client`:** clientes HTTP podem compartilhar pool de conexões entre chamadas.
- **DNS IP pinning para opt-in HTTP local:** `is_local_or_private_host` valida literais IP, `localhost`, `*.local` e `*.home.arpa`; resolução + fixação de IP A/AAAA no cliente fica recomendada para hardening adicional contra DNS rebinding.
- **`Zeroizing<String>` na trait `CredentialStore`:** aplicar zeroização explícita de segredos em todas as bordas da trait em refatoração futura.
- **Ferramentas ausentes no toolchain local:** `cargo-clippy`, `cargo-audit` e `cargo-deny` não estão instalados neste ambiente e não foram executados.
- **Pré-existente no frontend:** conversão de 5 tabelas CSS-grid em `<table>` nativo e configuração de ESLint permanecem como melhorias futuras.
