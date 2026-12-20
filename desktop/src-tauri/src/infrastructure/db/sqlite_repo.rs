use std::fs;
use std::path::{Path, PathBuf};
use std::sync::Mutex;

use chrono::Utc;
use rusqlite::{params, Connection, OptionalExtension};

use crate::domain::errors::{AppResult, DomainError};
use crate::domain::models::{
    AppSettingsDto, ConnectionStatus, LocalAutomationDto, OperationRecordDto, OperationStatus,
    ServerProfileDto, WebDavProfileDto, AUTOMATION_AGENT_AUTO_UPDATE,
    AUTOMATION_PERIODIC_DISCOVERY, AUTOMATION_SAVE_MONITORING,
};
use crate::ports::repository::AppRepository;

use super::migrations::run_migrations;

const SETTINGS_KEY: &str = "app_settings";

pub struct SqliteRepository {
    db_path: PathBuf,
    conn: Mutex<Connection>,
}

impl SqliteRepository {
    pub fn open(db_path: &Path) -> AppResult<Self> {
        if let Some(parent) = db_path.parent() {
            fs::create_dir_all(parent).map_err(|e| {
                DomainError::Database(format!("Não foi possível criar pasta de dados: {e}"))
            })?;
            #[cfg(unix)]
            {
                use std::os::unix::fs::PermissionsExt;
                let _ = fs::set_permissions(parent, fs::Permissions::from_mode(0o700));
            }
        }
        let conn = Connection::open(db_path)
            .map_err(|e| DomainError::Database(format!("Falha ao abrir SQLite: {e}")))?;
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let _ = fs::set_permissions(db_path, fs::Permissions::from_mode(0o600));
        }
        run_migrations(&conn)?;
        Ok(Self {
            db_path: db_path.to_path_buf(),
            conn: Mutex::new(conn),
        })
    }

    #[cfg(test)]
    pub fn open_in_memory() -> AppResult<Self> {
        let conn = Connection::open_in_memory()
            .map_err(|e| DomainError::Database(format!("Falha ao abrir SQLite em memória: {e}")))?;
        run_migrations(&conn)?;
        Ok(Self {
            db_path: PathBuf::from(":memory:"),
            conn: Mutex::new(conn),
        })
    }

    pub fn db_path(&self) -> &Path {
        &self.db_path
    }

    fn lock(&self) -> AppResult<std::sync::MutexGuard<'_, Connection>> {
        self.conn
            .lock()
            .map_err(|_| DomainError::Database("Lock do banco SQLite corrompido.".to_string()))
    }
}

fn automation_label(key: &str) -> &'static str {
    match key {
        AUTOMATION_SAVE_MONITORING => "Monitoramento de saves",
        AUTOMATION_PERIODIC_DISCOVERY => "Descoberta periódica",
        AUTOMATION_AGENT_AUTO_UPDATE => "Atualização automática do agente",
        _ => "Automação local",
    }
}

fn parse_connection_status(raw: &str) -> ConnectionStatus {
    match raw {
        "connecting" => ConnectionStatus::Connecting,
        "connected" => ConnectionStatus::Connected,
        "expired" => ConnectionStatus::Expired,
        "revoked" => ConnectionStatus::Revoked,
        "error" => ConnectionStatus::Error,
        _ => ConnectionStatus::Disconnected,
    }
}

fn connection_status_str(status: &ConnectionStatus) -> &'static str {
    match status {
        ConnectionStatus::Disconnected => "disconnected",
        ConnectionStatus::Connecting => "connecting",
        ConnectionStatus::Connected => "connected",
        ConnectionStatus::Expired => "expired",
        ConnectionStatus::Revoked => "revoked",
        ConnectionStatus::Error => "error",
    }
}

fn parse_operation_status(raw: &str) -> OperationStatus {
    match raw {
        "running" => OperationStatus::Running,
        "completed" => OperationStatus::Completed,
        "failed" => OperationStatus::Failed,
        "cancelled" => OperationStatus::Cancelled,
        _ => OperationStatus::Queued,
    }
}

fn operation_status_str(status: &OperationStatus) -> &'static str {
    match status {
        OperationStatus::Queued => "queued",
        OperationStatus::Running => "running",
        OperationStatus::Completed => "completed",
        OperationStatus::Failed => "failed",
        OperationStatus::Cancelled => "cancelled",
    }
}

impl AppRepository for SqliteRepository {
    fn get_settings(&self) -> AppResult<AppSettingsDto> {
        let conn = self.lock()?;
        let raw: Option<String> = conn
            .query_row(
                "SELECT value_json FROM app_settings WHERE key = ?1",
                params![SETTINGS_KEY],
                |row| row.get(0),
            )
            .optional()
            .map_err(|e| DomainError::Database(format!("Falha ao ler preferências: {e}")))?;
        match raw {
            Some(json) => serde_json::from_str(&json).map_err(|e| {
                DomainError::Database(format!("Preferências inválidas no banco: {e}"))
            }),
            None => Ok(AppSettingsDto::default()),
        }
    }

    fn save_settings(&self, settings: &AppSettingsDto) -> AppResult<()> {
        let conn = self.lock()?;
        let json = serde_json::to_string(settings)
            .map_err(|e| DomainError::Database(format!("Falha ao serializar preferências: {e}")))?;
        conn.execute(
            "INSERT INTO app_settings (key, value_json, updated_at) VALUES (?1, ?2, ?3)
             ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at",
            params![SETTINGS_KEY, json, Utc::now().to_rfc3339()],
        )
        .map_err(|e| DomainError::Database(format!("Falha ao salvar preferências: {e}")))?;
        Ok(())
    }

    fn get_server_profile(&self) -> AppResult<Option<ServerProfileDto>> {
        let conn = self.lock()?;
        let row = conn
            .query_row(
                "SELECT base_url, credential_ref, allow_insecure_local_http, api_version,
                        user_name, user_role, scopes_json, status, last_tested_at, last_synced_at
                 FROM server_profile WHERE id = 1",
                [],
                |r| {
                    let scopes_json: String = r.get(6)?;
                    let scopes: Vec<String> = serde_json::from_str(&scopes_json).map_err(|e| {
                        rusqlite::Error::FromSqlConversionFailure(
                            6,
                            rusqlite::types::Type::Text,
                            Box::new(e),
                        )
                    })?;
                    let status_str: String = r.get(7)?;
                    Ok(ServerProfileDto {
                        base_url: r.get(0)?,
                        credential_ref: r.get(1)?,
                        allow_insecure_local_http: r.get::<_, i64>(2)? != 0,
                        api_version: r.get(3)?,
                        user_name: r.get(4)?,
                        user_role: r.get(5)?,
                        scopes,
                        allow_restore: false,
                        status: parse_connection_status(&status_str),
                        last_tested_at: r.get(8)?,
                        last_synced_at: r.get(9)?,
                    })
                },
            )
            .optional()
            .map_err(|e| DomainError::Database(format!("Falha ao ler perfil do servidor: {e}")))?;
        Ok(row)
    }

    fn save_server_profile(&self, profile: &ServerProfileDto) -> AppResult<()> {
        let conn = self.lock()?;
        let scopes_json = serde_json::to_string(&profile.scopes)
            .map_err(|e| DomainError::Database(format!("Falha ao serializar escopos: {e}")))?;
        conn.execute(
            "INSERT INTO server_profile
             (id, base_url, credential_ref, allow_insecure_local_http, api_version,
              user_name, user_role, scopes_json, status, last_tested_at, last_synced_at, updated_at)
             VALUES (1, ?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11)
             ON CONFLICT(id) DO UPDATE SET
               base_url = excluded.base_url,
               credential_ref = excluded.credential_ref,
               allow_insecure_local_http = excluded.allow_insecure_local_http,
               api_version = excluded.api_version,
               user_name = excluded.user_name,
               user_role = excluded.user_role,
               scopes_json = excluded.scopes_json,
               status = excluded.status,
               last_tested_at = excluded.last_tested_at,
               last_synced_at = excluded.last_synced_at,
               updated_at = excluded.updated_at",
            params![
                profile.base_url,
                profile.credential_ref,
                i64::from(profile.allow_insecure_local_http),
                profile.api_version,
                profile.user_name,
                profile.user_role,
                scopes_json,
                connection_status_str(&profile.status),
                profile.last_tested_at,
                profile.last_synced_at,
                Utc::now().to_rfc3339()
            ],
        )
        .map_err(|e| DomainError::Database(format!("Falha ao salvar perfil do servidor: {e}")))?;
        Ok(())
    }

    fn clear_server_profile(&self) -> AppResult<()> {
        let conn = self.lock()?;
        conn.execute("DELETE FROM server_profile WHERE id = 1", [])
            .map_err(|e| {
                DomainError::Database(format!("Falha ao remover perfil do servidor: {e}"))
            })?;
        Ok(())
    }

    fn get_webdav_profile(&self) -> AppResult<Option<WebDavProfileDto>> {
        let conn = self.lock()?;
        let row = conn
            .query_row(
                "SELECT base_url, username, credential_ref, allow_insecure_local_http,
                        status, last_checked_at, last_message
                 FROM webdav_profile WHERE id = 1",
                [],
                |r| {
                    Ok(WebDavProfileDto {
                        base_url: r.get(0)?,
                        username: r.get(1)?,
                        credential_ref: r.get(2)?,
                        allow_insecure_local_http: r.get::<_, i64>(3)? != 0,
                        status: r.get(4)?,
                        last_checked_at: r.get(5)?,
                        last_message: r.get(6)?,
                    })
                },
            )
            .optional()
            .map_err(|e| DomainError::Database(format!("Falha ao ler perfil WebDAV: {e}")))?;
        Ok(row)
    }

    fn save_webdav_profile(&self, profile: &WebDavProfileDto) -> AppResult<()> {
        let conn = self.lock()?;
        conn.execute(
            "INSERT INTO webdav_profile
             (id, base_url, username, credential_ref, allow_insecure_local_http,
              status, last_checked_at, last_message, updated_at)
             VALUES (1, ?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8)
             ON CONFLICT(id) DO UPDATE SET
               base_url = excluded.base_url,
               username = excluded.username,
               credential_ref = excluded.credential_ref,
               allow_insecure_local_http = excluded.allow_insecure_local_http,
               status = excluded.status,
               last_checked_at = excluded.last_checked_at,
               last_message = excluded.last_message,
               updated_at = excluded.updated_at",
            params![
                profile.base_url,
                profile.username,
                profile.credential_ref,
                i64::from(profile.allow_insecure_local_http),
                profile.status,
                profile.last_checked_at,
                profile.last_message,
                Utc::now().to_rfc3339()
            ],
        )
        .map_err(|e| DomainError::Database(format!("Falha ao salvar perfil WebDAV: {e}")))?;
        Ok(())
    }

    fn clear_webdav_profile(&self) -> AppResult<()> {
        let conn = self.lock()?;
        conn.execute("DELETE FROM webdav_profile WHERE id = 1", [])
            .map_err(|e| DomainError::Database(format!("Falha ao remover perfil WebDAV: {e}")))?;
        Ok(())
    }

    fn list_automations(&self) -> AppResult<Vec<LocalAutomationDto>> {
        let conn = self.lock()?;
        let mut stmt = conn
            .prepare("SELECT key, enabled, updated_at FROM local_automations ORDER BY key ASC")
            .map_err(|e| DomainError::Database(format!("Falha ao consultar automações: {e}")))?;
        let rows = stmt
            .query_map([], |r| {
                let key: String = r.get(0)?;
                let label = automation_label(&key).to_string();
                Ok(LocalAutomationDto {
                    key,
                    label,
                    enabled: r.get::<_, i64>(1)? != 0,
                    updated_at: r.get(2)?,
                })
            })
            .map_err(|e| DomainError::Database(format!("Falha ao iterar automações: {e}")))?;
        rows.collect::<Result<Vec<_>, _>>()
            .map_err(|e| DomainError::Database(format!("Falha ao ler linha de automação: {e}")))
    }

    fn set_automation(&self, key: &str, enabled: bool) -> AppResult<LocalAutomationDto> {
        if !matches!(
            key,
            AUTOMATION_SAVE_MONITORING
                | AUTOMATION_PERIODIC_DISCOVERY
                | AUTOMATION_AGENT_AUTO_UPDATE
        ) {
            return Err(DomainError::Validation(format!(
                "Chave de automação desconhecida: {key}"
            )));
        }
        let now = Utc::now().to_rfc3339();
        let conn = self.lock()?;
        conn.execute(
            "INSERT INTO local_automations (key, enabled, updated_at) VALUES (?1, ?2, ?3)
             ON CONFLICT(key) DO UPDATE SET enabled = excluded.enabled, updated_at = excluded.updated_at",
            params![key, i64::from(enabled), now],
        )
        .map_err(|e| DomainError::Database(format!("Falha ao atualizar automação {key}: {e}")))?;
        Ok(LocalAutomationDto {
            key: key.to_string(),
            label: automation_label(key).to_string(),
            enabled,
            updated_at: now,
        })
    }

    fn put_cache(&self, cache_key: &str, payload_json: &str, fetched_at: &str) -> AppResult<()> {
        let conn = self.lock()?;
        conn.execute(
            "INSERT INTO cache_entries (cache_key, payload_json, fetched_at) VALUES (?1, ?2, ?3)
             ON CONFLICT(cache_key) DO UPDATE SET payload_json = excluded.payload_json, fetched_at = excluded.fetched_at",
            params![cache_key, payload_json, fetched_at],
        )
        .map_err(|e| DomainError::Database(format!("Falha ao salvar cache offline: {e}")))?;
        Ok(())
    }

    fn get_cache(&self, cache_key: &str) -> AppResult<Option<(String, String)>> {
        let conn = self.lock()?;
        conn.query_row(
            "SELECT payload_json, fetched_at FROM cache_entries WHERE cache_key = ?1",
            params![cache_key],
            |r| Ok((r.get(0)?, r.get(1)?)),
        )
        .optional()
        .map_err(|e| DomainError::Database(format!("Falha ao consultar cache offline: {e}")))
    }

    fn clear_cache(&self) -> AppResult<()> {
        let conn = self.lock()?;
        conn.execute("DELETE FROM cache_entries", [])
            .map_err(|e| DomainError::Database(format!("Falha ao limpar cache offline: {e}")))?;
        Ok(())
    }

    fn upsert_operation(&self, record: &OperationRecordDto) -> AppResult<()> {
        let conn = self.lock()?;
        conn.execute(
            "INSERT INTO operation_records
             (operation_id, kind, status, progress_pct, stage, message, error_code,
              created_at, started_at, finished_at)
             VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10)
             ON CONFLICT(operation_id) DO UPDATE SET
               status = excluded.status,
               progress_pct = excluded.progress_pct,
               stage = excluded.stage,
               message = excluded.message,
               error_code = excluded.error_code,
               started_at = excluded.started_at,
               finished_at = excluded.finished_at",
            params![
                record.operation_id,
                record.kind,
                operation_status_str(&record.status),
                record.progress_pct.map(i64::from),
                record.stage,
                record.message,
                record.error_code,
                record.created_at,
                record.started_at,
                record.finished_at
            ],
        )
        .map_err(|e| DomainError::Database(format!("Falha ao gravar operação: {e}")))?;
        Ok(())
    }

    fn list_operations(&self, limit: usize) -> AppResult<Vec<OperationRecordDto>> {
        let conn = self.lock()?;
        let clamped = limit.clamp(1, 200) as i64;
        let mut stmt = conn
            .prepare(
                "SELECT operation_id, kind, status, progress_pct, stage, message, error_code,
                        created_at, started_at, finished_at
                 FROM operation_records ORDER BY created_at DESC LIMIT ?1",
            )
            .map_err(|e| DomainError::Database(format!("Falha ao listar operações: {e}")))?;
        let rows = stmt
            .query_map(params![clamped], |r| {
                let status_str: String = r.get(2)?;
                let pct: Option<i64> = r.get(3)?;
                Ok(OperationRecordDto {
                    operation_id: r.get(0)?,
                    kind: r.get(1)?,
                    status: parse_operation_status(&status_str),
                    progress_pct: pct.and_then(|v| u8::try_from(v).ok()),
                    stage: r.get(4)?,
                    message: r.get(5)?,
                    error_code: r.get(6)?,
                    created_at: r.get(7)?,
                    started_at: r.get(8)?,
                    finished_at: r.get(9)?,
                })
            })
            .map_err(|e| DomainError::Database(format!("Falha ao iterar operações: {e}")))?;
        rows.collect::<Result<Vec<_>, _>>()
            .map_err(|e| DomainError::Database(format!("Falha ao ler operação: {e}")))
    }

    fn add_authorized_root(&self, path: &str, label: &str) -> AppResult<()> {
        let conn = self.lock()?;
        conn.execute(
            "INSERT INTO authorized_roots (path, label, created_at) VALUES (?1, ?2, ?3)
             ON CONFLICT(path) DO UPDATE SET label = excluded.label",
            params![path, label, Utc::now().to_rfc3339()],
        )
        .map_err(|e| DomainError::Database(format!("Falha ao autorizar diretório: {e}")))?;
        Ok(())
    }

    fn list_authorized_roots(&self) -> AppResult<Vec<String>> {
        let conn = self.lock()?;
        let mut stmt = conn
            .prepare("SELECT path FROM authorized_roots ORDER BY created_at ASC")
            .map_err(|e| {
                DomainError::Database(format!("Falha ao listar raízes autorizadas: {e}"))
            })?;
        let rows = stmt.query_map([], |r| r.get(0)).map_err(|e| {
            DomainError::Database(format!("Falha ao iterar raízes autorizadas: {e}"))
        })?;
        rows.collect::<Result<Vec<_>, _>>()
            .map_err(|e| DomainError::Database(format!("Falha ao ler raiz autorizada: {e}")))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn migrations_are_idempotent_and_seed_automations_disabled() {
        let tmp = tempfile::tempdir().unwrap();
        let db = tmp.path().join("memcard.db");
        let repo = SqliteRepository::open(&db).unwrap();
        let autos = repo.list_automations().unwrap();
        assert_eq!(autos.len(), 3);
        assert!(autos.iter().all(|a| !a.enabled));
        drop(repo);

        // Reabrir deve manter dados sem erro.
        let repo2 = SqliteRepository::open(&db).unwrap();
        assert_eq!(repo2.list_automations().unwrap().len(), 3);
    }

    #[test]
    fn settings_server_webdav_cache_and_operations_roundtrip() {
        let repo = SqliteRepository::open_in_memory().unwrap();
        let settings = AppSettingsDto {
            theme: "light".into(),
            compact: true,
            allow_insecure_local_http: true,
        };
        repo.save_settings(&settings).unwrap();
        assert_eq!(repo.get_settings().unwrap(), settings);

        let profile = ServerProfileDto {
            base_url: "https://memcard.home.arpa".into(),
            credential_ref: "memcard-server-token".into(),
            allow_insecure_local_http: false,
            api_version: Some("v1.8.4".into()),
            user_name: Some("Rafa Lima".into()),
            user_role: Some("Administrador".into()),
            scopes: vec!["readonly".into(), "scan".into()],
            allow_restore: false,
            status: ConnectionStatus::Connected,
            last_tested_at: Some("2026-12-19T20:00:00Z".into()),
            last_synced_at: None,
        };
        repo.save_server_profile(&profile).unwrap();
        assert_eq!(repo.get_server_profile().unwrap(), Some(profile));

        let auto = repo
            .set_automation(AUTOMATION_SAVE_MONITORING, true)
            .unwrap();
        assert!(auto.enabled);
        assert!(repo.set_automation("invalid_key", true).is_err());

        repo.put_cache("overview", r#"{"ok":true}"#, "2026-12-19T20:01:00Z")
            .unwrap();
        assert_eq!(
            repo.get_cache("overview").unwrap(),
            Some((r#"{"ok":true}"#.into(), "2026-12-19T20:01:00Z".into()))
        );

        let op = OperationRecordDto {
            operation_id: "op-123".into(),
            kind: "server_scan".into(),
            status: OperationStatus::Running,
            progress_pct: Some(50),
            stage: "Varrendo".into(),
            message: None,
            error_code: None,
            created_at: "2026-12-19T20:02:00Z".into(),
            started_at: Some("2026-12-19T20:02:01Z".into()),
            finished_at: None,
        };
        repo.upsert_operation(&op).unwrap();
        assert_eq!(repo.list_operations(10).unwrap().len(), 1);
    }
}
