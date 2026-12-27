use std::fs;
use std::path::{Path, PathBuf};
use std::sync::Mutex;

use chrono::Utc;
use rusqlite::{params, Connection, OptionalExtension};

use crate::domain::errors::{AppResult, DomainError};
use crate::domain::models::{
    AppSettingsDto, ConnectionStatus, DetectedLibraryGameRecord, DiskKind,
    GamePrefixBindingRecord, LocalAutomationDto, OperationRecordDto, OperationStatus,
    PendingSteamShortcutRecord, ServerProfileDto, StorageLibraryRecord,
    StorageLibrarySubdirsDto, WebDavProfileDto, AUTOMATION_AGENT_AUTO_UPDATE,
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

    fn list_storage_libraries(&self) -> AppResult<Vec<StorageLibraryRecord>> {
        let conn = self.lock()?;
        let mut stmt = conn
            .prepare(
                "SELECT id, label, root_path, mount_point, filesystem, disk_kind, is_default,
                        enable_pc_games, enable_recomps, enable_prefixes, enable_roms,
                        enable_staging, created_at, updated_at, last_scanned_at
                 FROM storage_libraries
                 ORDER BY is_default DESC, label ASC",
            )
            .map_err(|e| {
                DomainError::Database(format!("Falha ao listar bibliotecas de armazenamento: {e}"))
            })?;
        let rows = stmt
            .query_map([], row_to_storage_library)
            .map_err(|e| {
                DomainError::Database(format!("Falha ao iterar bibliotecas de armazenamento: {e}"))
            })?;
        rows.collect::<Result<Vec<_>, _>>().map_err(|e| {
            DomainError::Database(format!("Falha ao ler biblioteca de armazenamento: {e}"))
        })
    }

    fn get_storage_library(&self, id: &str) -> AppResult<Option<StorageLibraryRecord>> {
        let conn = self.lock()?;
        conn.query_row(
            "SELECT id, label, root_path, mount_point, filesystem, disk_kind, is_default,
                    enable_pc_games, enable_recomps, enable_prefixes, enable_roms,
                    enable_staging, created_at, updated_at, last_scanned_at
             FROM storage_libraries
             WHERE id = ?1",
            params![id],
            row_to_storage_library,
        )
        .optional()
        .map_err(|e| {
            DomainError::Database(format!("Falha ao consultar biblioteca de armazenamento: {e}"))
        })
    }

    fn upsert_storage_library(&self, record: &StorageLibraryRecord) -> AppResult<()> {
        let conn = self.lock()?;
        let tx = conn.unchecked_transaction().map_err(|e| {
            DomainError::Database(format!(
                "Falha ao iniciar transação de biblioteca de armazenamento: {e}"
            ))
        })?;
        if record.is_default {
            tx.execute(
                "UPDATE storage_libraries SET is_default = 0 WHERE is_default = 1 AND id != ?1",
                params![record.id],
            )
            .map_err(|e| {
                DomainError::Database(format!("Falha ao atualizar biblioteca padrão: {e}"))
            })?;
        }
        tx.execute(
            "INSERT INTO storage_libraries
             (id, label, root_path, mount_point, filesystem, disk_kind, is_default,
              enable_pc_games, enable_recomps, enable_prefixes, enable_roms, enable_staging,
              created_at, updated_at, last_scanned_at)
             VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11, ?12, ?13, ?14, ?15)
             ON CONFLICT(id) DO UPDATE SET
               label = excluded.label,
               root_path = excluded.root_path,
               mount_point = excluded.mount_point,
               filesystem = excluded.filesystem,
               disk_kind = excluded.disk_kind,
               is_default = excluded.is_default,
               enable_pc_games = excluded.enable_pc_games,
               enable_recomps = excluded.enable_recomps,
               enable_prefixes = excluded.enable_prefixes,
               enable_roms = excluded.enable_roms,
               enable_staging = excluded.enable_staging,
               updated_at = excluded.updated_at,
               last_scanned_at = COALESCE(excluded.last_scanned_at, storage_libraries.last_scanned_at)",
            params![
                record.id,
                record.label,
                record.root_path,
                record.mount_point,
                record.filesystem,
                record.disk_kind.as_str(),
                i64::from(record.is_default),
                i64::from(record.subdirs.pc_games),
                i64::from(record.subdirs.recomps),
                i64::from(record.subdirs.prefixes),
                i64::from(record.subdirs.roms),
                i64::from(record.subdirs.staging),
                record.created_at,
                record.updated_at,
                record.last_scanned_at
            ],
        )
        .map_err(|e| {
            DomainError::Database(format!("Falha ao salvar biblioteca de armazenamento: {e}"))
        })?;
        let auth_label = format!("MemCardLibrary: {}", record.label);
        tx.execute(
            "INSERT INTO authorized_roots (path, label, created_at) VALUES (?1, ?2, ?3)
             ON CONFLICT(path) DO UPDATE SET label = excluded.label",
            params![record.root_path, auth_label, record.updated_at],
        )
        .map_err(|e| {
            DomainError::Database(format!(
                "Falha ao registrar raiz autorizada da biblioteca: {e}"
            ))
        })?;
        tx.commit().map_err(|e| {
            DomainError::Database(format!(
                "Falha ao confirmar transação de biblioteca de armazenamento: {e}"
            ))
        })?;
        Ok(())
    }

    fn delete_storage_library(&self, id: &str) -> AppResult<StorageLibraryRecord> {
        let conn = self.lock()?;
        let tx = conn.unchecked_transaction().map_err(|e| {
            DomainError::Database(format!(
                "Falha ao iniciar transação de remoção de biblioteca: {e}"
            ))
        })?;
        let record: StorageLibraryRecord = tx
            .query_row(
                "SELECT id, label, root_path, mount_point, filesystem, disk_kind, is_default,
                        enable_pc_games, enable_recomps, enable_prefixes, enable_roms,
                        enable_staging, created_at, updated_at, last_scanned_at
                 FROM storage_libraries
                 WHERE id = ?1",
                params![id],
                row_to_storage_library,
            )
            .optional()
            .map_err(|e| {
                DomainError::Database(format!("Falha ao consultar biblioteca para remoção: {e}"))
            })?
            .ok_or_else(|| {
                DomainError::NotFound(format!("Biblioteca de armazenamento não encontrada: {id}"))
            })?;
        tx.execute("DELETE FROM storage_libraries WHERE id = ?1", params![id])
            .map_err(|e| {
                DomainError::Database(format!("Falha ao desvincular biblioteca: {e}"))
            })?;
        tx.execute(
            "DELETE FROM authorized_roots WHERE path = ?1 AND label LIKE 'MemCardLibrary:%'",
            params![record.root_path],
        )
        .map_err(|e| {
            DomainError::Database(format!(
                "Falha ao remover raiz autorizada da biblioteca: {e}"
            ))
        })?;
        tx.commit().map_err(|e| {
            DomainError::Database(format!(
                "Falha ao confirmar remoção de biblioteca: {e}"
            ))
        })?;
        Ok(record)
    }

    fn set_default_storage_library(&self, id: &str) -> AppResult<StorageLibraryRecord> {
        let now = Utc::now().to_rfc3339();
        let conn = self.lock()?;
        let tx = conn.unchecked_transaction().map_err(|e| {
            DomainError::Database(format!(
                "Falha ao iniciar transação de biblioteca padrão: {e}"
            ))
        })?;
        let exists: bool = tx
            .query_row(
                "SELECT EXISTS(SELECT 1 FROM storage_libraries WHERE id = ?1)",
                params![id],
                |r| r.get(0),
            )
            .map_err(|e| {
                DomainError::Database(format!("Falha ao verificar biblioteca padrão: {e}"))
            })?;
        if !exists {
            return Err(DomainError::NotFound(format!(
                "Biblioteca de armazenamento não encontrada: {id}"
            )));
        }
        tx.execute(
            "UPDATE storage_libraries SET is_default = 0 WHERE is_default = 1 AND id != ?1",
            params![id],
        )
        .map_err(|e| DomainError::Database(format!("Falha ao limpar biblioteca padrão: {e}")))?;
        tx.execute(
            "UPDATE storage_libraries SET is_default = 1, updated_at = ?2 WHERE id = ?1",
            params![id, now],
        )
        .map_err(|e| DomainError::Database(format!("Falha ao definir biblioteca padrão: {e}")))?;
        let record = tx
            .query_row(
                "SELECT id, label, root_path, mount_point, filesystem, disk_kind, is_default,
                        enable_pc_games, enable_recomps, enable_prefixes, enable_roms,
                        enable_staging, created_at, updated_at, last_scanned_at
                 FROM storage_libraries
                 WHERE id = ?1",
                params![id],
                row_to_storage_library,
            )
            .map_err(|e| {
                DomainError::Database(format!("Falha ao ler biblioteca padrão atualizada: {e}"))
            })?;
        tx.commit().map_err(|e| {
            DomainError::Database(format!(
                "Falha ao confirmar biblioteca padrão: {e}"
            ))
        })?;
        Ok(record)
    }

    fn mark_storage_library_scanned(&self, id: &str, scanned_at: &str) -> AppResult<()> {
        let conn = self.lock()?;
        let affected = conn
            .execute(
                "UPDATE storage_libraries SET last_scanned_at = ?2, updated_at = ?2 WHERE id = ?1",
                params![id, scanned_at],
            )
            .map_err(|e| {
                DomainError::Database(format!(
                    "Falha ao registrar timestamp de scan da biblioteca: {e}"
                ))
            })?;
        if affected == 0 {
            return Err(DomainError::NotFound(format!(
                "Biblioteca de armazenamento não encontrada: {id}"
            )));
        }
        Ok(())
    }

    fn upsert_pending_wrapper_op(&self, game_name: &str, enabled: bool) -> AppResult<()> {
        let conn = self
            .conn
            .lock()
            .map_err(|_| DomainError::Database("Lock do SQLite indisponível.".to_string()))?;
        let now = Utc::now().to_rfc3339();
        conn.execute(
            "INSERT INTO pending_wrapper_ops (game_name, enabled, requested_at)
             VALUES (?1, ?2, ?3)
             ON CONFLICT(game_name) DO UPDATE SET enabled = excluded.enabled, requested_at = excluded.requested_at",
            params![game_name, i64::from(enabled), now],
        )
        .map_err(|e| DomainError::Database(format!("Falha ao salvar wrapper pendente: {e}")))?;
        Ok(())
    }

    fn remove_pending_wrapper_op(&self, game_name: &str) -> AppResult<()> {
        let conn = self
            .conn
            .lock()
            .map_err(|_| DomainError::Database("Lock do SQLite indisponível.".to_string()))?;
        conn.execute(
            "DELETE FROM pending_wrapper_ops WHERE game_name = ?1",
            params![game_name],
        )
        .map_err(|e| DomainError::Database(format!("Falha ao remover wrapper pendente: {e}")))?;
        Ok(())
    }

    fn list_pending_wrapper_ops(&self) -> AppResult<Vec<crate::domain::models::PendingWrapperOpDto>> {
        let conn = self
            .conn
            .lock()
            .map_err(|_| DomainError::Database("Lock do SQLite indisponível.".to_string()))?;
        let mut stmt = conn
            .prepare(
                "SELECT game_name, enabled, requested_at FROM pending_wrapper_ops ORDER BY requested_at ASC",
            )
            .map_err(|e| DomainError::Database(format!("Falha ao listar wrappers pendentes: {e}")))?;
        let rows = stmt
            .query_map([], |row| {
                Ok(crate::domain::models::PendingWrapperOpDto {
                    game_name: row.get(0)?,
                    enabled: row.get::<_, i64>(1)? != 0,
                    requested_at: row.get(2)?,
                })
            })
            .map_err(|e| DomainError::Database(format!("Falha ao ler wrappers pendentes: {e}")))?;
        let mut out = Vec::new();
        for row in rows {
            out.push(row.map_err(|e| DomainError::Database(e.to_string()))?);
        }
        Ok(out)
    }

    fn list_game_prefix_bindings(&self) -> AppResult<Vec<GamePrefixBindingRecord>> {
        let conn = self
            .conn
            .lock()
            .map_err(|_| DomainError::Database("Lock do SQLite indisponível.".to_string()))?;
        let mut stmt = conn
            .prepare(
                "SELECT game_key, game_name, launcher, app_id, mode, prefix_path, library_id, proton_tool, pending_apply, updated_at
                 FROM game_prefix_bindings
                 ORDER BY updated_at DESC",
            )
            .map_err(|e| {
                DomainError::Database(format!("Falha ao listar vínculos de prefixos: {e}"))
            })?;
        let rows = stmt
            .query_map([], row_to_game_prefix_binding)
            .map_err(|e| {
                DomainError::Database(format!("Falha ao ler vínculos de prefixos: {e}"))
            })?;
        let mut out = Vec::new();
        for row in rows {
            out.push(row.map_err(|e| DomainError::Database(e.to_string()))?);
        }
        Ok(out)
    }

    fn get_game_prefix_binding(
        &self,
        game_key: &str,
    ) -> AppResult<Option<GamePrefixBindingRecord>> {
        let conn = self
            .conn
            .lock()
            .map_err(|_| DomainError::Database("Lock do SQLite indisponível.".to_string()))?;
        conn.query_row(
            "SELECT game_key, game_name, launcher, app_id, mode, prefix_path, library_id, proton_tool, pending_apply, updated_at
             FROM game_prefix_bindings
             WHERE game_key = ?1",
            params![game_key],
            row_to_game_prefix_binding,
        )
        .optional()
        .map_err(|e| DomainError::Database(format!("Falha ao buscar vínculo de prefixo: {e}")))
    }

    fn upsert_game_prefix_binding(&self, record: &GamePrefixBindingRecord) -> AppResult<()> {
        let conn = self
            .conn
            .lock()
            .map_err(|_| DomainError::Database("Lock do SQLite indisponível.".to_string()))?;
        conn.execute(
            "INSERT INTO game_prefix_bindings (
               game_key, game_name, launcher, app_id, mode, prefix_path, library_id, proton_tool, pending_apply, updated_at
             ) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10)
             ON CONFLICT(game_key) DO UPDATE SET
               game_name = excluded.game_name,
               launcher = excluded.launcher,
               app_id = excluded.app_id,
               mode = excluded.mode,
               prefix_path = excluded.prefix_path,
               library_id = excluded.library_id,
               proton_tool = excluded.proton_tool,
               pending_apply = excluded.pending_apply,
               updated_at = excluded.updated_at",
            params![
                record.game_key,
                record.game_name,
                record.launcher,
                record.app_id,
                record.mode,
                record.prefix_path,
                record.library_id,
                record.proton_tool,
                if record.pending_apply { 1i64 } else { 0i64 },
                record.updated_at,
            ],
        )
        .map_err(|e| DomainError::Database(format!("Falha ao salvar vínculo de prefixo: {e}")))?;
        Ok(())
    }

    fn delete_game_prefix_binding(&self, game_key: &str) -> AppResult<()> {
        let conn = self
            .conn
            .lock()
            .map_err(|_| DomainError::Database("Lock do SQLite indisponível.".to_string()))?;
        conn.execute(
            "DELETE FROM game_prefix_bindings WHERE game_key = ?1",
            params![game_key],
        )
        .map_err(|e| DomainError::Database(format!("Falha ao remover vínculo de prefixo: {e}")))?;
        Ok(())
    }

    fn mark_game_prefix_binding_applied(&self, game_key: &str) -> AppResult<()> {
        let conn = self
            .conn
            .lock()
            .map_err(|_| DomainError::Database("Lock do SQLite indisponível.".to_string()))?;
        conn.execute(
            "UPDATE game_prefix_bindings SET pending_apply = 0, updated_at = ?2 WHERE game_key = ?1",
            params![game_key, Utc::now().to_rfc3339()],
        )
        .map_err(|e| {
            DomainError::Database(format!(
                "Falha ao marcar vínculo de prefixo como aplicado: {e}"
            ))
        })?;
        Ok(())
    }

    fn list_detected_library_games(
        &self,
        status_filter: Option<&str>,
    ) -> AppResult<Vec<DetectedLibraryGameRecord>> {
        let conn = self.lock()?;
        if let Some(status) = status_filter.map(str::trim).filter(|s| !s.is_empty()) {
            let mut stmt = conn
                .prepare(
                    "SELECT id, library_id, library_label, subdir, folder_name, folder_path,
                            game_kind, candidate_exe, candidate_score, ignored_aux_count,
                            ludusavi_title, status, folder_mtime_secs, folder_size_bytes,
                            detected_at, updated_at
                     FROM detected_library_games
                     WHERE status = ?1
                     ORDER BY detected_at DESC, folder_name ASC",
                )
                .map_err(|e| {
                    DomainError::Database(format!(
                        "Falha ao preparar consulta de jogos detectados: {e}"
                    ))
                })?;
            let rows = stmt
                .query_map(params![status], row_to_detected_library_game)
                .map_err(|e| {
                    DomainError::Database(format!("Falha ao listar jogos detectados: {e}"))
                })?;
            rows.collect::<Result<Vec<_>, _>>()
                .map_err(|e| DomainError::Database(format!("Falha ao ler jogo detectado: {e}")))
        } else {
            let mut stmt = conn
                .prepare(
                    "SELECT id, library_id, library_label, subdir, folder_name, folder_path,
                            game_kind, candidate_exe, candidate_score, ignored_aux_count,
                            ludusavi_title, status, folder_mtime_secs, folder_size_bytes,
                            detected_at, updated_at
                     FROM detected_library_games
                     ORDER BY detected_at DESC, folder_name ASC",
                )
                .map_err(|e| {
                    DomainError::Database(format!(
                        "Falha ao preparar consulta de jogos detectados: {e}"
                    ))
                })?;
            let rows = stmt
                .query_map([], row_to_detected_library_game)
                .map_err(|e| {
                    DomainError::Database(format!("Falha ao listar jogos detectados: {e}"))
                })?;
            rows.collect::<Result<Vec<_>, _>>()
                .map_err(|e| DomainError::Database(format!("Falha ao ler jogo detectado: {e}")))
        }
    }

    fn get_detected_library_game(&self, id: &str) -> AppResult<Option<DetectedLibraryGameRecord>> {
        let conn = self.lock()?;
        conn.query_row(
            "SELECT id, library_id, library_label, subdir, folder_name, folder_path,
                    game_kind, candidate_exe, candidate_score, ignored_aux_count,
                    ludusavi_title, status, folder_mtime_secs, folder_size_bytes,
                    detected_at, updated_at
             FROM detected_library_games
             WHERE id = ?1",
            params![id],
            row_to_detected_library_game,
        )
        .optional()
        .map_err(|e| DomainError::Database(format!("Falha ao consultar jogo detectado: {e}")))
    }

    fn get_detected_library_game_by_path(
        &self,
        folder_path: &str,
    ) -> AppResult<Option<DetectedLibraryGameRecord>> {
        let conn = self.lock()?;
        conn.query_row(
            "SELECT id, library_id, library_label, subdir, folder_name, folder_path,
                    game_kind, candidate_exe, candidate_score, ignored_aux_count,
                    ludusavi_title, status, folder_mtime_secs, folder_size_bytes,
                    detected_at, updated_at
             FROM detected_library_games
             WHERE folder_path = ?1",
            params![folder_path],
            row_to_detected_library_game,
        )
        .optional()
        .map_err(|e| {
            DomainError::Database(format!("Falha ao consultar jogo detectado por caminho: {e}"))
        })
    }

    fn upsert_detected_library_game(&self, record: &DetectedLibraryGameRecord) -> AppResult<()> {
        let conn = self.lock()?;
        conn.execute(
            "INSERT INTO detected_library_games (
               id, library_id, library_label, subdir, folder_name, folder_path,
               game_kind, candidate_exe, candidate_score, ignored_aux_count,
               ludusavi_title, status, folder_mtime_secs, folder_size_bytes,
               detected_at, updated_at
             ) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11, ?12, ?13, ?14, ?15, ?16)
             ON CONFLICT(folder_path) DO UPDATE SET
               library_id = excluded.library_id,
               library_label = excluded.library_label,
               subdir = excluded.subdir,
               folder_name = excluded.folder_name,
               game_kind = excluded.game_kind,
               candidate_exe = excluded.candidate_exe,
               candidate_score = excluded.candidate_score,
               ignored_aux_count = excluded.ignored_aux_count,
               ludusavi_title = COALESCE(excluded.ludusavi_title, detected_library_games.ludusavi_title),
               status = excluded.status,
               folder_mtime_secs = excluded.folder_mtime_secs,
               folder_size_bytes = excluded.folder_size_bytes,
               updated_at = excluded.updated_at",
            params![
                record.id,
                record.library_id,
                record.library_label,
                record.subdir,
                record.folder_name,
                record.folder_path,
                record.game_kind,
                record.candidate_exe,
                record.candidate_score,
                record.ignored_aux_count,
                record.ludusavi_title,
                record.status,
                record.folder_mtime_secs,
                record.folder_size_bytes,
                record.detected_at,
                record.updated_at,
            ],
        )
        .map_err(|e| DomainError::Database(format!("Falha ao salvar jogo detectado: {e}")))?;
        Ok(())
    }

    fn set_detected_library_game_status(&self, id: &str, status: &str) -> AppResult<()> {
        let conn = self.lock()?;
        conn.execute(
            "UPDATE detected_library_games SET status = ?2, updated_at = ?3 WHERE id = ?1",
            params![id, status, Utc::now().to_rfc3339()],
        )
        .map_err(|e| {
            DomainError::Database(format!("Falha ao atualizar status de jogo detectado: {e}"))
        })?;
        Ok(())
    }

    fn delete_detected_library_game(&self, id: &str) -> AppResult<()> {
        let conn = self.lock()?;
        conn.execute("DELETE FROM detected_library_games WHERE id = ?1", params![id])
            .map_err(|e| DomainError::Database(format!("Falha ao remover jogo detectado: {e}")))?;
        Ok(())
    }

    fn list_pending_steam_shortcuts(
        &self,
        status_filter: Option<&str>,
    ) -> AppResult<Vec<PendingSteamShortcutRecord>> {
        let conn = self.lock()?;
        if let Some(status) = status_filter.map(str::trim).filter(|s| !s.is_empty()) {
            let mut stmt = conn
                .prepare(
                    "SELECT id, game_key, game_name, app_id, game_kind, payload_json,
                            status, last_error, created_at, updated_at
                     FROM pending_steam_shortcuts
                     WHERE status = ?1
                     ORDER BY created_at ASC",
                )
                .map_err(|e| DomainError::Database(format!("Falha ao preparar fila Steam: {e}")))?;
            let rows = stmt
                .query_map(params![status], row_to_pending_steam_shortcut)
                .map_err(|e| DomainError::Database(format!("Falha ao listar fila Steam: {e}")))?;
            rows.collect::<Result<Vec<_>, _>>()
                .map_err(|e| DomainError::Database(format!("Falha ao ler item da fila Steam: {e}")))
        } else {
            let mut stmt = conn
                .prepare(
                    "SELECT id, game_key, game_name, app_id, game_kind, payload_json,
                            status, last_error, created_at, updated_at
                     FROM pending_steam_shortcuts
                     ORDER BY created_at ASC",
                )
                .map_err(|e| DomainError::Database(format!("Falha ao preparar fila Steam: {e}")))?;
            let rows = stmt
                .query_map([], row_to_pending_steam_shortcut)
                .map_err(|e| DomainError::Database(format!("Falha ao listar fila Steam: {e}")))?;
            rows.collect::<Result<Vec<_>, _>>()
                .map_err(|e| DomainError::Database(format!("Falha ao ler item da fila Steam: {e}")))
        }
    }

    fn upsert_pending_steam_shortcut(&self, record: &PendingSteamShortcutRecord) -> AppResult<()> {
        let conn = self.lock()?;
        conn.execute(
            "INSERT INTO pending_steam_shortcuts (
               id, game_key, game_name, app_id, game_kind, payload_json,
               status, last_error, created_at, updated_at
             ) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10)
             ON CONFLICT(game_key) DO UPDATE SET
               game_name = excluded.game_name,
               app_id = excluded.app_id,
               game_kind = excluded.game_kind,
               payload_json = excluded.payload_json,
               status = excluded.status,
               last_error = excluded.last_error,
               updated_at = excluded.updated_at",
            params![
                record.id,
                record.game_key,
                record.game_name,
                record.app_id,
                record.game_kind,
                record.payload_json,
                record.status,
                record.last_error,
                record.created_at,
                record.updated_at,
            ],
        )
        .map_err(|e| {
            DomainError::Database(format!("Falha ao enfileirar atalho Steam pendente: {e}"))
        })?;
        Ok(())
    }

    fn set_pending_steam_shortcut_status(
        &self,
        id: &str,
        status: &str,
        last_error: Option<&str>,
    ) -> AppResult<()> {
        let conn = self.lock()?;
        conn.execute(
            "UPDATE pending_steam_shortcuts
             SET status = ?2, last_error = ?3, updated_at = ?4
             WHERE id = ?1",
            params![id, status, last_error, Utc::now().to_rfc3339()],
        )
        .map_err(|e| {
            DomainError::Database(format!("Falha ao atualizar status da fila Steam: {e}"))
        })?;
        Ok(())
    }

    fn remove_pending_steam_shortcut(&self, id: &str) -> AppResult<()> {
        let conn = self.lock()?;
        conn.execute(
            "DELETE FROM pending_steam_shortcuts WHERE id = ?1",
            params![id],
        )
        .map_err(|e| DomainError::Database(format!("Falha ao remover item da fila Steam: {e}")))?;
        Ok(())
    }

    fn remove_pending_steam_shortcut_by_key(&self, game_key: &str) -> AppResult<()> {
        let conn = self.lock()?;
        conn.execute(
            "DELETE FROM pending_steam_shortcuts WHERE game_key = ?1",
            params![game_key],
        )
        .map_err(|e| {
            DomainError::Database(format!("Falha ao remover item da fila Steam por chave: {e}"))
        })?;
        Ok(())
    }
}

fn row_to_detected_library_game(r: &rusqlite::Row<'_>) -> rusqlite::Result<DetectedLibraryGameRecord> {
    Ok(DetectedLibraryGameRecord {
        id: r.get(0)?,
        library_id: r.get(1)?,
        library_label: r.get(2)?,
        subdir: r.get(3)?,
        folder_name: r.get(4)?,
        folder_path: r.get(5)?,
        game_kind: r.get(6)?,
        candidate_exe: r.get(7)?,
        candidate_score: r.get(8)?,
        ignored_aux_count: r.get(9)?,
        ludusavi_title: r.get(10)?,
        status: r.get(11)?,
        folder_mtime_secs: r.get(12)?,
        folder_size_bytes: r.get(13)?,
        detected_at: r.get(14)?,
        updated_at: r.get(15)?,
    })
}

fn row_to_pending_steam_shortcut(
    r: &rusqlite::Row<'_>,
) -> rusqlite::Result<PendingSteamShortcutRecord> {
    Ok(PendingSteamShortcutRecord {
        id: r.get(0)?,
        game_key: r.get(1)?,
        game_name: r.get(2)?,
        app_id: r.get(3)?,
        game_kind: r.get(4)?,
        payload_json: r.get(5)?,
        status: r.get(6)?,
        last_error: r.get(7)?,
        created_at: r.get(8)?,
        updated_at: r.get(9)?,
    })
}

fn row_to_game_prefix_binding(r: &rusqlite::Row<'_>) -> rusqlite::Result<GamePrefixBindingRecord> {
    Ok(GamePrefixBindingRecord {
        game_key: r.get(0)?,
        game_name: r.get(1)?,
        launcher: r.get(2)?,
        app_id: r.get(3)?,
        mode: r.get(4)?,
        prefix_path: r.get(5)?,
        library_id: r.get(6)?,
        proton_tool: r.get(7)?,
        pending_apply: r.get::<_, i64>(8)? != 0,
        updated_at: r.get(9)?,
    })
}

fn row_to_storage_library(r: &rusqlite::Row<'_>) -> rusqlite::Result<StorageLibraryRecord> {
    let disk_kind_raw: String = r.get(5)?;
    Ok(StorageLibraryRecord {
        id: r.get(0)?,
        label: r.get(1)?,
        root_path: r.get(2)?,
        mount_point: r.get(3)?,
        filesystem: r.get(4)?,
        disk_kind: DiskKind::from_str_lossy(&disk_kind_raw),
        is_default: r.get::<_, i64>(6)? != 0,
        subdirs: StorageLibrarySubdirsDto {
            pc_games: r.get::<_, i64>(7)? != 0,
            recomps: r.get::<_, i64>(8)? != 0,
            prefixes: r.get::<_, i64>(9)? != 0,
            roms: r.get::<_, i64>(10)? != 0,
            staging: r.get::<_, i64>(11)? != 0,
        },
        created_at: r.get(12)?,
        updated_at: r.get(13)?,
        last_scanned_at: r.get(14)?,
    })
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
            telemetry_opt_in: false,
            ..Default::default()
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

        // pending_wrapper_ops CRUD
        repo.upsert_pending_wrapper_op("REANIMAL", true).unwrap();
        let pending = repo.list_pending_wrapper_ops().unwrap();
        assert_eq!(pending.len(), 1);
        assert_eq!(pending[0].game_name, "REANIMAL");
        assert!(pending[0].enabled);
        repo.remove_pending_wrapper_op("REANIMAL").unwrap();
        assert!(repo.list_pending_wrapper_ops().unwrap().is_empty());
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

    #[test]
    fn storage_libraries_single_default_and_authorized_roots_sync() {
        let repo = SqliteRepository::open_in_memory().unwrap();
        let make_lib = |id: &str, label: &str, root: &str, is_default: bool| StorageLibraryRecord {
            id: id.into(),
            label: label.into(),
            root_path: root.into(),
            mount_point: Some("/mnt".into()),
            filesystem: Some("ext4".into()),
            disk_kind: DiskKind::Ssd,
            is_default,
            subdirs: StorageLibrarySubdirsDto::default(),
            created_at: "2026-12-21T18:00:00Z".into(),
            updated_at: "2026-12-21T18:00:00Z".into(),
            last_scanned_at: None,
        };

        repo.add_authorized_root("/manual/keep", "Raiz Manual")
            .unwrap();

        let lib_a = make_lib("lib-a", "SSD Principal", "/mnt/ssd/MemCardLibrary", true);
        let lib_b = make_lib("lib-b", "HD 500GB", "/mnt/hd500/MemCardLibrary", true);

        repo.upsert_storage_library(&lib_a).unwrap();
        repo.upsert_storage_library(&lib_b).unwrap();

        let listed = repo.list_storage_libraries().unwrap();
        assert_eq!(listed.len(), 2);
        assert_eq!(listed.iter().filter(|l| l.is_default).count(), 1);
        assert_eq!(listed[0].id, "lib-b");
        assert!(listed[0].is_default);

        // Restrição parcial SQLite deve rejeitar dois is_default = 1 mesmo fora do repo.
        let dup_err = repo.lock().unwrap().execute(
            "UPDATE storage_libraries SET is_default = 1 WHERE id = 'lib-a'",
            [],
        );
        assert!(dup_err.is_err());

        let switched = repo.set_default_storage_library("lib-a").unwrap();
        assert!(switched.is_default);
        assert!(!repo.get_storage_library("lib-b").unwrap().unwrap().is_default);

        repo.mark_storage_library_scanned("lib-a", "2026-12-21T19:00:00Z")
            .unwrap();
        assert_eq!(
            repo.get_storage_library("lib-a")
                .unwrap()
                .unwrap()
                .last_scanned_at
                .as_deref(),
            Some("2026-12-21T19:00:00Z")
        );

        let roots = repo.list_authorized_roots().unwrap();
        assert!(roots.contains(&"/manual/keep".to_string()));
        assert!(roots.contains(&"/mnt/ssd/MemCardLibrary".to_string()));
        assert!(roots.contains(&"/mnt/hd500/MemCardLibrary".to_string()));

        let deleted = repo.delete_storage_library("lib-b").unwrap();
        assert_eq!(deleted.id, "lib-b");
        let roots_after = repo.list_authorized_roots().unwrap();
        assert!(roots_after.contains(&"/manual/keep".to_string()));
        assert!(roots_after.contains(&"/mnt/ssd/MemCardLibrary".to_string()));
        assert!(!roots_after.contains(&"/mnt/hd500/MemCardLibrary".to_string()));
        assert!(repo.delete_storage_library("nao-existe").is_err());
    }

    #[test]
    fn migration_0005_detected_games_and_pending_steam_shortcuts_crud() {
        let repo = SqliteRepository::open_in_memory().unwrap();
        let det = DetectedLibraryGameRecord {
            id: "det-1".into(),
            library_id: "lib-1".into(),
            library_label: "Library A".into(),
            subdir: "pc-games".into(),
            folder_name: "SampleTitle".into(),
            folder_path: "/mnt/lib/pc-games/SampleTitle".into(),
            game_kind: "windows".into(),
            candidate_exe: Some("/mnt/lib/pc-games/SampleTitle/Game.exe".into()),
            candidate_score: 90,
            ignored_aux_count: 1,
            ludusavi_title: Some("Sample Title".into()),
            status: "detected".into(),
            folder_mtime_secs: 1700000000,
            folder_size_bytes: 1024,
            detected_at: "2026-12-27T12:00:00Z".into(),
            updated_at: "2026-12-27T12:00:00Z".into(),
        };
        repo.upsert_detected_library_game(&det).unwrap();
        assert_eq!(repo.list_detected_library_games(Some("detected")).unwrap().len(), 1);
        assert!(repo
            .get_detected_library_game_by_path(&det.folder_path)
            .unwrap()
            .is_some());
        repo.set_detected_library_game_status("det-1", "configured")
            .unwrap();
        assert!(repo
            .list_detected_library_games(Some("detected"))
            .unwrap()
            .is_empty());
        assert_eq!(
            repo.list_detected_library_games(Some("configured"))
                .unwrap()
                .len(),
            1
        );
        repo.delete_detected_library_game("det-1").unwrap();
        assert!(repo.list_detected_library_games(None).unwrap().is_empty());

        let pending = PendingSteamShortcutRecord {
            id: "pend-1".into(),
            game_key: "windows::sample-title".into(),
            game_name: "Sample Title".into(),
            app_id: "2147483649".into(),
            game_kind: "windows".into(),
            payload_json: r#"{"exe":"/x/game.exe"}"#.into(),
            status: "pending".into(),
            last_error: None,
            created_at: "2026-12-27T12:00:00Z".into(),
            updated_at: "2026-12-27T12:00:00Z".into(),
        };
        repo.upsert_pending_steam_shortcut(&pending).unwrap();
        assert_eq!(
            repo.list_pending_steam_shortcuts(Some("pending"))
                .unwrap()
                .len(),
            1
        );
        repo.set_pending_steam_shortcut_status("pend-1", "failed", Some("steam busy"))
            .unwrap();
        let failed = repo.list_pending_steam_shortcuts(Some("failed")).unwrap();
        assert_eq!(failed.len(), 1);
        assert_eq!(failed[0].last_error.as_deref(), Some("steam busy"));
        repo.remove_pending_steam_shortcut_by_key("windows::sample-title")
            .unwrap();
        assert!(repo.list_pending_steam_shortcuts(None).unwrap().is_empty());
    }
}
