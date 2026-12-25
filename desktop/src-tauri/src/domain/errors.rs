use serde::Serialize;
use thiserror::Error;

use super::redaction::redact_secrets;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum ErrorCode {
    ValidationError,
    PermissionDenied,
    NotFound,
    DiskFull,
    IntegrityMismatch,
    DatabaseError,
    NetworkError,
    Timeout,
    TlsRequired,
    AuthInvalidToken,
    AuthExpired,
    AuthRevoked,
    InsufficientScope,
    RestoreDisabled,
    RateLimited,
    ServerIncompatible,
    ServerWriteApiUnavailable,
    KeyringUnavailable,
    SrmRunning,
    AgentNotInstalled,
    Conflict,
    Cancelled,
    UnexpectedError,
}

impl ErrorCode {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::ValidationError => "VALIDATION_ERROR",
            Self::PermissionDenied => "PERMISSION_DENIED",
            Self::NotFound => "NOT_FOUND",
            Self::DiskFull => "DISK_FULL",
            Self::IntegrityMismatch => "INTEGRITY_MISMATCH",
            Self::DatabaseError => "DATABASE_ERROR",
            Self::NetworkError => "NETWORK_ERROR",
            Self::Timeout => "TIMEOUT",
            Self::TlsRequired => "TLS_REQUIRED",
            Self::AuthInvalidToken => "AUTH_INVALID_TOKEN",
            Self::AuthExpired => "AUTH_EXPIRED",
            Self::AuthRevoked => "AUTH_REVOKED",
            Self::InsufficientScope => "INSUFFICIENT_SCOPE",
            Self::RestoreDisabled => "RESTORE_DISABLED",
            Self::RateLimited => "RATE_LIMITED",
            Self::ServerIncompatible => "SERVER_INCOMPATIBLE",
            Self::ServerWriteApiUnavailable => "SERVER_WRITE_API_UNAVAILABLE",
            Self::KeyringUnavailable => "KEYRING_UNAVAILABLE",
            Self::SrmRunning => "SRM_RUNNING",
            Self::AgentNotInstalled => "AGENT_NOT_INSTALLED",
            Self::Conflict => "CONFLICT",
            Self::Cancelled => "CANCELLED",
            Self::UnexpectedError => "UNEXPECTED_ERROR",
        }
    }
}

#[derive(Debug, Error)]
pub enum DomainError {
    #[error("{0}")]
    Validation(String),
    #[error("{0}")]
    PermissionDenied(String),
    #[error("{0}")]
    NotFound(String),
    #[error("{0}")]
    DiskFull(String),
    #[error("{0}")]
    IntegrityMismatch(String),
    #[error("{0}")]
    Database(String),
    #[error("{0}")]
    Network(String),
    #[error("{0}")]
    Timeout(String),
    #[error("{0}")]
    TlsRequired(String),
    #[error("{0}")]
    AuthInvalidToken(String),
    #[error("{0}")]
    AuthExpired(String),
    #[error("{0}")]
    AuthRevoked(String),
    #[error("{0}")]
    InsufficientScope(String),
    #[error("{0}")]
    RestoreDisabled(String),
    #[error("{message}")]
    RateLimited {
        message: String,
        retry_after_secs: Option<u64>,
    },
    #[error("{0}")]
    ServerIncompatible(String),
    #[error("{0}")]
    ServerWriteApiUnavailable(String),
    #[error("{0}")]
    KeyringUnavailable(String),
    #[error("{0}")]
    SrmRunning(String),
    #[error("{0}")]
    AgentNotInstalled(String),
    #[error("{0}")]
    Conflict(String),
    #[error("{0}")]
    Cancelled(String),
    #[error("{0}")]
    Unexpected(String),
}

#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct CommandErrorDto {
    pub code: ErrorCode,
    pub message: String,
    pub retryable: bool,
    pub details: Option<String>,
}

impl DomainError {
    pub fn code(&self) -> ErrorCode {
        match self {
            Self::Validation(_) => ErrorCode::ValidationError,
            Self::PermissionDenied(_) => ErrorCode::PermissionDenied,
            Self::NotFound(_) => ErrorCode::NotFound,
            Self::DiskFull(_) => ErrorCode::DiskFull,
            Self::IntegrityMismatch(_) => ErrorCode::IntegrityMismatch,
            Self::Database(_) => ErrorCode::DatabaseError,
            Self::Network(_) => ErrorCode::NetworkError,
            Self::Timeout(_) => ErrorCode::Timeout,
            Self::TlsRequired(_) => ErrorCode::TlsRequired,
            Self::AuthInvalidToken(_) => ErrorCode::AuthInvalidToken,
            Self::AuthExpired(_) => ErrorCode::AuthExpired,
            Self::AuthRevoked(_) => ErrorCode::AuthRevoked,
            Self::InsufficientScope(_) => ErrorCode::InsufficientScope,
            Self::RestoreDisabled(_) => ErrorCode::RestoreDisabled,
            Self::RateLimited { .. } => ErrorCode::RateLimited,
            Self::ServerIncompatible(_) => ErrorCode::ServerIncompatible,
            Self::ServerWriteApiUnavailable(_) => ErrorCode::ServerWriteApiUnavailable,
            Self::KeyringUnavailable(_) => ErrorCode::KeyringUnavailable,
            Self::SrmRunning(_) => ErrorCode::SrmRunning,
            Self::AgentNotInstalled(_) => ErrorCode::AgentNotInstalled,
            Self::Conflict(_) => ErrorCode::Conflict,
            Self::Cancelled(_) => ErrorCode::Cancelled,
            Self::Unexpected(_) => ErrorCode::UnexpectedError,
        }
    }

    pub fn is_retryable(&self) -> bool {
        matches!(
            self,
            Self::Network(_) | Self::Timeout(_) | Self::RateLimited { .. }
        )
    }

    pub fn to_dto(&self) -> CommandErrorDto {
        let details = match self {
            Self::RateLimited {
                retry_after_secs: Some(secs),
                ..
            } => Some(format!("Tente novamente após {secs}s.")),
            _ => None,
        };
        CommandErrorDto {
            code: self.code(),
            message: redact_secrets(&self.to_string()),
            retryable: self.is_retryable(),
            details,
        }
    }
}

impl From<DomainError> for CommandErrorDto {
    fn from(value: DomainError) -> Self {
        value.to_dto()
    }
}

pub type AppResult<T> = Result<T, DomainError>;

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn redacts_secrets_in_command_error_dto() {
        let err = DomainError::AuthInvalidToken(
            "Falha com Authorization: Bearer mc_secret_1234567890".to_string(),
        );
        let dto = err.to_dto();
        assert_eq!(dto.code, ErrorCode::AuthInvalidToken);
        assert!(!dto.retryable);
        assert!(!dto.message.contains("mc_secret_1234567890"));
        assert!(dto.message.contains("[REDACTED]"));
    }

    #[test]
    fn rate_limited_sets_retryable_and_details() {
        let err = DomainError::RateLimited {
            message: "Muitas requisições.".to_string(),
            retry_after_secs: Some(30),
        };
        let dto = err.to_dto();
        assert!(dto.retryable);
        assert_eq!(dto.details.as_deref(), Some("Tente novamente após 30s."));
    }
}
