# Esquema do banco de dados local (SQLite)

Localização no Linux: `$XDG_DATA_HOME/br.memcard.desktop/memcard.db` (padrão `~/.local/share/br.memcard.desktop/memcard.db`). Nunca dentro do AppImage ou do repositório.  
Engine: `rusqlite` ligado ao `sqlite3` do sistema (`3.55.0`).  
Pragmas: `PRAGMA foreign_keys = ON;`, `PRAGMA journal_mode = WAL;`, `PRAGMA busy_timeout = 5000;`.

## Migrações

Tabela de controle: `schema_migrations (version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL)`.

### `0001_initial`

- `app_settings (key TEXT PRIMARY KEY, value_json TEXT NOT NULL, updated_at TEXT NOT NULL)`
- `server_profile (id INTEGER PRIMARY KEY CHECK (id = 1), base_url TEXT NOT NULL, credential_ref TEXT NOT NULL, allow_insecure_local_http INTEGER NOT NULL DEFAULT 0, api_version TEXT, user_name TEXT, user_role TEXT, scopes_json TEXT NOT NULL DEFAULT '[]', status TEXT NOT NULL, last_tested_at TEXT, last_synced_at TEXT, updated_at TEXT NOT NULL)`
- `webdav_profile (id INTEGER PRIMARY KEY CHECK (id = 1), base_url TEXT NOT NULL, username TEXT NOT NULL, credential_ref TEXT NOT NULL, allow_insecure_local_http INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL, last_checked_at TEXT, last_message TEXT, updated_at TEXT NOT NULL)`
- `local_automations (key TEXT PRIMARY KEY, enabled INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL)` — seeded com `save_monitoring = 0`, `periodic_discovery = 0`, `agent_auto_update = 0`.
- `cache_entries (cache_key TEXT PRIMARY KEY, payload_json TEXT NOT NULL, fetched_at TEXT NOT NULL)` — cache offline reconstruível (`overview`, `games`, `game:<id>`, `conflicts`, `storage`, `agents`, `jobs`).
- `operation_records (operation_id TEXT PRIMARY KEY, kind TEXT NOT NULL, status TEXT NOT NULL, progress_pct INTEGER, stage TEXT NOT NULL, message TEXT, error_code TEXT, created_at TEXT NOT NULL, started_at TEXT, finished_at TEXT)` + índice `idx_operation_records_created_at`.
- `authorized_roots (path TEXT PRIMARY KEY, label TEXT NOT NULL, created_at TEXT NOT NULL)` — raízes adicionais explicitamente autorizadas pelo usuário.

## Garantias de segurança

- Zero colunas para tokens ou senhas em texto puro; apenas `credential_ref` opaco para o OS Keyring.
- Cache offline é explicitamente marcado como reconstruível e separado de `app_settings` e `local_automations`.
- Testes cobrem migração de banco vazio, idempotência ao reabrir, rollback em erro e CRUD completo de cada tabela.
