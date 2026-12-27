use chrono::Utc;
use rusqlite::{params, Connection};

use crate::domain::errors::{AppResult, DomainError};
use crate::domain::models::{
    AUTOMATION_AGENT_AUTO_UPDATE, AUTOMATION_PERIODIC_DISCOVERY, AUTOMATION_SAVE_MONITORING,
};

struct Migration {
    version: i64,
    name: &'static str,
    sql: &'static str,
}

const MIGRATIONS: &[Migration] = &[
    Migration {
        version: 1,
        name: "0001_initial",
        sql: include_str!("0001_initial.sql"),
    },
    Migration {
        version: 2,
        name: "0002_storage_libraries",
        sql: include_str!("0002_storage_libraries.sql"),
    },
    Migration {
        version: 3,
        name: "0003_pending_wrappers",
        sql: include_str!("0003_pending_wrappers.sql"),
    },
    Migration {
        version: 4,
        name: "0004_game_prefixes",
        sql: include_str!("0004_game_prefixes.sql"),
    },
    Migration {
        version: 5,
        name: "0005_game_automation_pipeline",
        sql: include_str!("0005_game_automation_pipeline.sql"),
    },
];

pub fn run_migrations(conn: &Connection) -> AppResult<()> {
    conn.execute_batch(
        "PRAGMA foreign_keys = ON;
         PRAGMA journal_mode = WAL;
         PRAGMA busy_timeout = 5000;
         CREATE TABLE IF NOT EXISTS schema_migrations (
           version INTEGER PRIMARY KEY,
           name TEXT NOT NULL,
           applied_at TEXT NOT NULL
         );",
    )
    .map_err(|e| DomainError::Database(format!("Falha ao preparar migrações SQLite: {e}")))?;

    for migration in MIGRATIONS {
        let already_applied: bool = conn
            .query_row(
                "SELECT EXISTS(SELECT 1 FROM schema_migrations WHERE version = ?1)",
                params![migration.version],
                |row| row.get(0),
            )
            .map_err(|e| {
                DomainError::Database(format!("Falha ao consultar schema_migrations: {e}"))
            })?;
        if already_applied {
            continue;
        }
        let tx = conn.unchecked_transaction().map_err(|e| {
            DomainError::Database(format!("Falha ao iniciar transação de migração: {e}"))
        })?;
        tx.execute_batch(migration.sql).map_err(|e| {
            DomainError::Database(format!("Falha ao aplicar migração {}: {e}", migration.name))
        })?;
        tx.execute(
            "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?1, ?2, ?3)",
            params![migration.version, migration.name, Utc::now().to_rfc3339()],
        )
        .map_err(|e| {
            DomainError::Database(format!(
                "Falha ao registrar migração {}: {e}",
                migration.name
            ))
        })?;
        tx.commit().map_err(|e| {
            DomainError::Database(format!(
                "Falha ao confirmar migração {}: {e}",
                migration.name
            ))
        })?;
    }

    // Garante que as 3 automações opt-in existam sempre desligadas (false) por padrão.
    let now = Utc::now().to_rfc3339();
    for key in [
        AUTOMATION_SAVE_MONITORING,
        AUTOMATION_PERIODIC_DISCOVERY,
        AUTOMATION_AGENT_AUTO_UPDATE,
    ] {
        conn.execute(
            "INSERT OR IGNORE INTO local_automations (key, enabled, updated_at) VALUES (?1, 0, ?2)",
            params![key, now],
        )
        .map_err(|e| DomainError::Database(format!("Falha ao inicializar automação {key}: {e}")))?;
    }

    Ok(())
}
