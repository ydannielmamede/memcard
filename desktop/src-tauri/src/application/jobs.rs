use std::collections::{HashMap, HashSet};
use std::sync::{Arc, Mutex};

use chrono::Utc;
use tokio_util::sync::CancellationToken;
use uuid::Uuid;

use crate::domain::errors::{AppResult, DomainError};
use crate::domain::models::{OperationProgressEventDto, OperationRecordDto, OperationStatus};
use crate::domain::redaction::redact_secrets;
use crate::infrastructure::logging::LocalLogger;
use crate::ports::repository::AppRepository;

pub type ProgressEmitter = Arc<dyn Fn(OperationProgressEventDto) + Send + Sync>;

/// Gerencia operações locais/remotas: ID estável, cancelamento cooperativo, locks por recurso e persistência.
pub struct OperationManager {
    repo: Arc<dyn AppRepository>,
    logger: Arc<LocalLogger>,
    active_tokens: Mutex<HashMap<String, CancellationToken>>,
    resource_locks: Mutex<HashSet<String>>,
    emitter: Mutex<Option<ProgressEmitter>>,
}

pub struct OperationGuard {
    manager: Arc<OperationManager>,
    pub record: OperationRecordDto,
    pub cancel: CancellationToken,
    resource_key: Option<String>,
    finished: bool,
}

impl OperationManager {
    pub fn new(repo: Arc<dyn AppRepository>, logger: Arc<LocalLogger>) -> Self {
        Self {
            repo,
            logger,
            active_tokens: Mutex::new(HashMap::new()),
            resource_locks: Mutex::new(HashSet::new()),
            emitter: Mutex::new(None),
        }
    }

    pub fn set_emitter(&self, emitter: ProgressEmitter) {
        let mut guard = self.emitter.lock().unwrap_or_else(|e| e.into_inner());
        *guard = Some(emitter);
    }

    pub fn begin(
        self: &Arc<Self>,
        kind: &str,
        resource_key: Option<&str>,
        stage: &str,
    ) -> AppResult<OperationGuard> {
        if let Some(key) = resource_key {
            let mut locks = self
                .resource_locks
                .lock()
                .map_err(|_| DomainError::Unexpected("Lock interno indisponível.".to_string()))?;
            if locks.contains(key) {
                return Err(DomainError::Conflict(format!(
                    "Já existe uma operação em andamento para '{key}'. Aguarde a conclusão ou cancele antes de tentar novamente."
                )));
            }
            locks.insert(key.to_string());
        }

        let op_id = Uuid::new_v4().to_string();
        let now = Utc::now().to_rfc3339();
        let record = OperationRecordDto {
            operation_id: op_id.clone(),
            kind: kind.to_string(),
            status: OperationStatus::Running,
            progress_pct: None,
            stage: stage.to_string(),
            message: None,
            error_code: None,
            created_at: now.clone(),
            started_at: Some(now),
            finished_at: None,
        };
        let cancel = CancellationToken::new();

        if let Ok(mut tokens) = self.active_tokens.lock() {
            tokens.insert(op_id.clone(), cancel.clone());
        }
        let _ = self.repo.upsert_operation(&record);
        self.logger
            .info(Some(&op_id), &format!("start kind={kind} stage={stage}"));
        self.emit(&record);

        Ok(OperationGuard {
            manager: Arc::clone(self),
            record,
            cancel,
            resource_key: resource_key.map(str::to_string),
            finished: false,
        })
    }

    pub fn cancel(&self, operation_id: &str) -> bool {
        let token = self
            .active_tokens
            .lock()
            .ok()
            .and_then(|map| map.get(operation_id).cloned());
        if let Some(tok) = token {
            tok.cancel();
            self.logger
                .info(Some(operation_id), "cancel requested by user");
            return true;
        }
        false
    }

    fn emit(&self, record: &OperationRecordDto) {
        let emitter = self.emitter.lock().ok().and_then(|guard| guard.clone());
        if let Some(emit_fn) = emitter {
            emit_fn(OperationProgressEventDto {
                operation_id: record.operation_id.clone(),
                kind: record.kind.clone(),
                status: record.status.clone(),
                progress_pct: record.progress_pct,
                stage: record.stage.clone(),
                message: record.message.clone(),
                error_code: record.error_code.clone(),
            });
        }
    }

    fn release(&self, operation_id: &str, resource_key: Option<&str>) {
        if let Ok(mut tokens) = self.active_tokens.lock() {
            tokens.remove(operation_id);
        }
        if let Some(key) = resource_key {
            if let Ok(mut locks) = self.resource_locks.lock() {
                locks.remove(key);
            }
        }
    }
}

impl OperationGuard {
    pub fn update_progress(&mut self, progress_pct: Option<u8>, stage: &str) {
        self.record.progress_pct = progress_pct;
        self.record.stage = stage.to_string();
        let _ = self.manager.repo.upsert_operation(&self.record);
        self.manager.emit(&self.record);
    }

    pub fn complete(mut self, stage: &str, message: Option<String>) -> OperationRecordDto {
        self.record.status = OperationStatus::Completed;
        self.record.progress_pct = Some(100);
        self.record.stage = stage.to_string();
        self.record.message = message.map(|m| redact_secrets(&m));
        self.record.finished_at = Some(Utc::now().to_rfc3339());
        self.persist_and_finish();
        self.record.clone()
    }

    pub fn fail(mut self, error: &DomainError) -> OperationRecordDto {
        self.record.status = if matches!(error, DomainError::Cancelled(_)) {
            OperationStatus::Cancelled
        } else {
            OperationStatus::Failed
        };
        self.record.stage = if matches!(error, DomainError::Cancelled(_)) {
            "Cancelada".to_string()
        } else {
            "Falha".to_string()
        };
        self.record.message = Some(redact_secrets(&error.to_string()));
        self.record.error_code = Some(error.code().as_str().to_string());
        self.record.finished_at = Some(Utc::now().to_rfc3339());
        self.persist_and_finish();
        self.record.clone()
    }

    fn persist_and_finish(&mut self) {
        self.finished = true;
        let _ = self.manager.repo.upsert_operation(&self.record);
        self.manager.logger.info(
            Some(&self.record.operation_id),
            &format!(
                "finish status={:?} stage={}",
                self.record.status, self.record.stage
            ),
        );
        self.manager.emit(&self.record);
        self.manager
            .release(&self.record.operation_id, self.resource_key.as_deref());
    }
}

impl Drop for OperationGuard {
    fn drop(&mut self) {
        if !self.finished {
            self.record.status = OperationStatus::Cancelled;
            self.record.stage = "Cancelada".to_string();
            self.record.error_code = Some("CANCELLED".to_string());
            self.record.finished_at = Some(Utc::now().to_rfc3339());
            self.persist_and_finish();
        }
    }
}
