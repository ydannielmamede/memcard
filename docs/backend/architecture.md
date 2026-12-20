# Arquitetura do Backend Desktop — MemCard

Arquitetura modular, **local-first**, em camadas (Clean/Hexagonal) dentro de `desktop/src-tauri/src/`:

```text
React / TypeScript (src/services/tauriClient.ts + BackendContext.tsx)
       │ invoke(command, typed_args) / listen("memcard://operation-progress")
       ▼
commands/          ← fronteira IPC Tauri (valida args, delega use cases, serializa erros)
       │
       ▼
application/       ← AppState, OperationManager (cancel/locks/eventos), use_cases
       │
       ├── domain/ ← entidades, DTOs/modelos, DomainError, redação de segredos
       └── ports/  ← traits CredentialStore, AppRepository, MemCardServerPort
       │
       ▼
infrastructure/    ← adapters isolados:
  ├── db/          ← SQLite (rusqlite) + migrações versionadas + WAL
  ├── credentials/ ← Linux Secret Service (keyring) + InMemory (testes)
  ├── filesystem/  ← path_safety, escrita atômica, SHA-256, ZIP seguro
  ├── local/       ← VDF binário Steam, SRM, agente pc-save-sync, RetroArch
  ├── network/     ← url_policy (TLS/SSRF), memcard_api (REST v1), webdav (PROPFIND/OPTIONS)
  └── logging.rs   ← log local rotativo com redação em XDG data dir
```

## Regras arquiteturais aplicadas

1. O renderer React **não** acessa SQLite, arquivos arbitrários, subprocessos ou segredos diretamente.
2. `capabilities/default.json` mantém privilégios mínimos (sem `shell`, sem `fs` amplo).
3. Segredos nunca entram em SQLite, logs, argumentos de processo ou respostas de erro.
4. Operações potencialmente longas usam `OperationManager` com `operationId`, `CancellationToken`, locks por recurso (evitando corridas destrutivas concorrentes) e eventos `memcard://operation-progress`.
5. Fora do runtime Tauri (Vitest/Playwright/navegador), `tauriClient.ts` faz fallback determinístico para mocks locais sem quebrar nenhuma das 26 telas ou 121 testes do frontend.
