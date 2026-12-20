# Status de implementação — Backend Desktop MemCard

Última atualização: `2026-12-19`.

| Fase | Descrição | Status | Observações |
|---|---|---|---|
| Fase 0 | Descoberta e inventários (`docs/backend/*.md`) | Concluída | 14 docs criados; confirmados vs candidatos separados |
| Fase 1 | Fundação Rust/Tauri (`domain`, `ports`, `logging`, `capabilities`) | Concluída | `domain/{errors,models,redaction}`, `ports/*`, `logging.rs`, capabilities mínimas e CSP restritiva |
| Fase 2 | Persistência SQLite (`rusqlite`, migrações, cache offline) | Concluída | `0001_initial.sql` (8 tabelas), migrações idempotentes, `0700`/`0600`, automações `false` por padrão |
| Fase 3 | Integrações locais (FS seguro, Keyring, VDF/SRM, `pc-agent`, RetroArch) | Concluída | `authorized_roots`, `atomic`, `archive`, `keyring_store`, `vdf`, `srm` + preset embutido, `pc_agent`, `retroarch` read-only |
| Fase 4 | Camada de aplicação e comandos Tauri tipados | Concluída | 32 comandos IPC tipados em `src/commands/{app,server,local,srm,webdav}.rs` + `use_cases.rs` |
| Fase 5 | Adaptadores de rede (MemCard API v1 + WebDAV) | Concluída | API v1 somente leitura + `POST /api/scan/`; escrita remota retorna `SERVER_WRITE_API_UNAVAILABLE` honestamente; WebDAV `OPTIONS`/`PROPFIND` |
| Fase 6 | `OperationManager` (progresso, cancelamento, locks) | Concluída | `jobs.rs` + `memcard://operation-progress`, cancelamento cooperativo, `Drop` persistindo `Cancelled`, recuperação de `PoisonError` |
| Fase 7 | Revisão de segurança (`rust-reviewer` / `security-reviewer`) | Concluída | Todos os CRITICAL/HIGH corrigidos + 4 testes de regressão; itens MEDIUM/LOW documentados em `security-review.md` |
| Fase 8 | Ponte IPC tipada no frontend (`tauriClient`, `BackendContext`) | Concluída | `services/tauriClient.ts`, `BackendContext.tsx`, `AutomationCard.tsx`, `DialogHost.tsx`; fallback determinístico preservado fora do Tauri |
| Fase 9 | Build Linux de produção e AppImage | Concluída | Binário release (`21M`, `ldd` limpo) + `MemCard Desktop_0.1.0_amd64.AppImage` (`106.66 MiB`) validado em ambiente XDG isolado offline |

## Limites e pendências documentadas

- **Escrita remota na API v1 do servidor:** `panel/saves/api_v1.py` não expõe endpoints v1 de escrita; mutações remotas retornam `SERVER_WRITE_API_UNAVAILABLE` até que o servidor Django os implemente.
- **Integrações candidatas não implementadas:** SteamGridDB sem chave do usuário, cloud APIs de Epic/GOG/Heroic/Lutris, acesso direto a Switch/JKSV e sync direto Android permanecem como candidatas em `integration-inventory.md`.
- **Backlog técnico MEDIUM/LOW:** ver `docs/backend/security-review.md` (split de `srm.rs` e `memcard_api.rs`, reuso de `reqwest::Client`, DNS IP pinning para opt-in HTTP local, `Zeroizing<String>` na trait `CredentialStore`, instalação futura de `cargo-clippy`/`cargo-audit`/`cargo-deny`).
