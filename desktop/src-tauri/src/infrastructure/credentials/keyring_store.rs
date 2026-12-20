use keyring::{Entry, Error as KeyringError};

use crate::domain::errors::{AppResult, DomainError};
use crate::domain::models::CredentialStoreStatusDto;
use crate::domain::redaction::redact_secrets;
use crate::ports::credentials::CredentialStore;

pub const KEYRING_SERVICE: &str = "br.memcard.desktop";
pub const KEYRING_BACKEND_NAME: &str = "linux-secret-service";
const PROBE_KEY: &str = "__memcard_desktop_probe__";

/// Implementação de `CredentialStore` baseada no Secret Service do Linux (`keyring`).
///
/// Por política de segurança, não existe fallback em texto puro: se o cofre do sistema
/// estiver indisponível ou bloqueado, todas as operações retornam `KeyringUnavailable`.
pub struct KeyringCredentialStore;

impl KeyringCredentialStore {
    pub fn new() -> Self {
        Self
    }

    fn validate_key(key: &str) -> AppResult<&str> {
        let trimmed = key.trim();
        if trimmed.is_empty() {
            return Err(DomainError::Validation(
                "A chave da credencial não pode ser vazia.".to_string(),
            ));
        }
        Ok(trimmed)
    }

    fn entry(key: &str) -> AppResult<Entry> {
        let valid_key = Self::validate_key(key)?;
        Entry::new(KEYRING_SERVICE, valid_key).map_err(map_keyring_error)
    }
}

impl Default for KeyringCredentialStore {
    fn default() -> Self {
        Self::new()
    }
}

impl CredentialStore for KeyringCredentialStore {
    fn status(&self) -> CredentialStoreStatusDto {
        let entry = match Entry::new(KEYRING_SERVICE, PROBE_KEY) {
            Ok(entry) => entry,
            Err(err) => {
                return CredentialStoreStatusDto {
                    available: false,
                    backend: KEYRING_BACKEND_NAME.to_string(),
                    message: redact_secrets(&format!(
                        "Secret Service indisponível neste ambiente ({err}). Nenhum segredo será salvo em texto puro."
                    )),
                };
            }
        };

        // Consulta somente leitura para verificar o Secret Service sem gravar lixo persistente.
        match entry.get_password() {
            Ok(_) | Err(KeyringError::NoEntry) => CredentialStoreStatusDto {
                available: true,
                backend: KEYRING_BACKEND_NAME.to_string(),
                message: "Cofre de credenciais do sistema disponível (Secret Service).".to_string(),
            },
            Err(KeyringError::NoStorageAccess(_)) => CredentialStoreStatusDto {
                available: false,
                backend: KEYRING_BACKEND_NAME.to_string(),
                message: "Cofre de credenciais encontrado, mas bloqueado ou sem acesso. Desbloqueie o chaveiro do sistema.".to_string(),
            },
            Err(KeyringError::PlatformFailure(_)) => CredentialStoreStatusDto {
                available: false,
                backend: KEYRING_BACKEND_NAME.to_string(),
                message: "Secret Service indisponível neste ambiente. Nenhum segredo será salvo em texto puro.".to_string(),
            },
            Err(other) => CredentialStoreStatusDto {
                available: false,
                backend: KEYRING_BACKEND_NAME.to_string(),
                message: redact_secrets(&format!(
                    "Não foi possível acessar o cofre de credenciais do sistema: {other}."
                )),
            },
        }
    }

    fn store(&self, key: &str, secret: &str) -> AppResult<()> {
        if secret.is_empty() {
            return Err(DomainError::Validation(
                "O segredo da credencial não pode ser vazio.".to_string(),
            ));
        }
        let entry = Self::entry(key)?;
        entry.set_password(secret).map_err(map_keyring_error)
    }

    fn get(&self, key: &str) -> AppResult<Option<String>> {
        let entry = Self::entry(key)?;
        match entry.get_password() {
            Ok(secret) => Ok(Some(secret)),
            Err(KeyringError::NoEntry) => Ok(None),
            Err(err) => Err(map_keyring_error(err)),
        }
    }

    fn delete(&self, key: &str) -> AppResult<()> {
        let entry = Self::entry(key)?;
        match entry.delete_credential() {
            Ok(()) | Err(KeyringError::NoEntry) => Ok(()),
            Err(err) => Err(map_keyring_error(err)),
        }
    }
}

fn map_keyring_error(err: KeyringError) -> DomainError {
    match err {
        KeyringError::PlatformFailure(inner) => DomainError::KeyringUnavailable(format!(
            "Secret Service indisponível neste ambiente ({inner}). Nenhum segredo será salvo em texto puro."
        )),
        KeyringError::NoStorageAccess(inner) => DomainError::KeyringUnavailable(format!(
            "Sem acesso ao cofre de credenciais do sistema ({inner}). Desbloqueie o chaveiro do sistema."
        )),
        KeyringError::Invalid(attr, reason) => DomainError::Validation(format!(
            "Atributo de credencial inválido ({attr}): {reason}."
        )),
        KeyringError::TooLong(attr, max) => DomainError::Validation(format!(
            "Atributo de credencial excede o limite do sistema ({attr}, máx. {max})."
        )),
        KeyringError::BadEncoding(_) => DomainError::IntegrityMismatch(
            "Credencial armazenada no cofre do sistema não está em UTF-8 válido.".to_string(),
        ),
        KeyringError::Ambiguous(items) => DomainError::Conflict(format!(
            "Encontradas {} entradas ambíguas no cofre do sistema para esta chave.",
            items.len()
        )),
        KeyringError::NoEntry => {
            DomainError::NotFound("Credencial não encontrada no cofre do sistema.".to_string())
        }
        other => DomainError::KeyringUnavailable(format!(
            "Erro inesperado no serviço de credenciais do sistema: {other}."
        )),
    }
}
