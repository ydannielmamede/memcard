use std::collections::HashMap;
use std::sync::Mutex;

use zeroize::Zeroizing;

use crate::domain::errors::{AppResult, DomainError};
use crate::domain::models::CredentialStoreStatusDto;
use crate::ports::credentials::CredentialStore;

const MEMORY_BACKEND_NAME: &str = "in-memory-test";

/// Implementação thread-safe em memória de `CredentialStore` para testes automatizados.
///
/// Os valores são armazenados com `Zeroizing<String>` e zerados automaticamente ao serem
/// removidos, sobrescritos ou descartados.
pub struct InMemoryCredentialStore {
    available: bool,
    secrets: Mutex<HashMap<String, Zeroizing<String>>>,
}

impl InMemoryCredentialStore {
    pub fn new() -> Self {
        Self {
            available: true,
            secrets: Mutex::new(HashMap::new()),
        }
    }

    /// Constrói um store simulando ausência/indisponibilidade do Secret Service.
    pub fn unavailable() -> Self {
        Self {
            available: false,
            secrets: Mutex::new(HashMap::new()),
        }
    }

    fn ensure_available(&self) -> AppResult<()> {
        if self.available {
            return Ok(());
        }
        Err(DomainError::KeyringUnavailable(
            "Cofre de credenciais indisponível (simulação de teste). Nenhum segredo será salvo em texto puro.".to_string(),
        ))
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

    fn lock_secrets(
        &self,
    ) -> AppResult<std::sync::MutexGuard<'_, HashMap<String, Zeroizing<String>>>> {
        self.secrets.lock().map_err(|_| {
            DomainError::Unexpected(
                "Falha ao adquirir lock do armazenamento em memória.".to_string(),
            )
        })
    }
}

impl Default for InMemoryCredentialStore {
    fn default() -> Self {
        Self::new()
    }
}

impl CredentialStore for InMemoryCredentialStore {
    fn status(&self) -> CredentialStoreStatusDto {
        if self.available {
            CredentialStoreStatusDto {
                available: true,
                backend: MEMORY_BACKEND_NAME.to_string(),
                message: "Armazenamento de credenciais em memória ativo (uso exclusivo em testes)."
                    .to_string(),
            }
        } else {
            CredentialStoreStatusDto {
                available: false,
                backend: MEMORY_BACKEND_NAME.to_string(),
                message: "Cofre de credenciais indisponível (simulação de teste). Nenhum segredo será salvo em texto puro.".to_string(),
            }
        }
    }

    fn store(&self, key: &str, secret: &str) -> AppResult<()> {
        self.ensure_available()?;
        let valid_key = Self::validate_key(key)?;
        if secret.is_empty() {
            return Err(DomainError::Validation(
                "O segredo da credencial não pode ser vazio.".to_string(),
            ));
        }
        let mut guard = self.lock_secrets()?;
        // Substituir descarta o Zeroizing<String> anterior, zerando a memória ocupada por ele.
        guard.insert(valid_key.to_string(), Zeroizing::new(secret.to_string()));
        Ok(())
    }

    fn get(&self, key: &str) -> AppResult<Option<String>> {
        self.ensure_available()?;
        let valid_key = Self::validate_key(key)?;
        let guard = self.lock_secrets()?;
        Ok(guard.get(valid_key).map(|value| value.as_str().to_string()))
    }

    fn delete(&self, key: &str) -> AppResult<()> {
        self.ensure_available()?;
        let valid_key = Self::validate_key(key)?;
        let mut guard = self.lock_secrets()?;
        // Drop explícito garante zeroização imediata do buffer removido.
        drop(guard.remove(valid_key));
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::domain::errors::ErrorCode;

    #[test]
    fn store_get_overwrite_and_delete_round_trip() {
        let store = InMemoryCredentialStore::new();
        assert!(store.status().available);

        assert_eq!(store.get("api-token").unwrap(), None);

        store.store("api-token", "secret-v1").unwrap();
        assert_eq!(
            store.get("api-token").unwrap().as_deref(),
            Some("secret-v1")
        );

        store.store("api-token", "secret-v2").unwrap();
        assert_eq!(
            store.get("api-token").unwrap().as_deref(),
            Some("secret-v2")
        );

        store.delete("api-token").unwrap();
        assert_eq!(store.get("api-token").unwrap(), None);

        // Deleção idempotente.
        store.delete("api-token").unwrap();
    }

    #[test]
    fn rejects_empty_key_and_empty_secret() {
        let store = InMemoryCredentialStore::new();

        let err_key = store.store("   ", "secret").unwrap_err();
        assert_eq!(err_key.code(), ErrorCode::ValidationError);

        let err_secret = store.store("api-token", "").unwrap_err();
        assert_eq!(err_secret.code(), ErrorCode::ValidationError);

        let err_get = store.get("").unwrap_err();
        assert_eq!(err_get.code(), ErrorCode::ValidationError);

        let err_del = store.delete(" ").unwrap_err();
        assert_eq!(err_del.code(), ErrorCode::ValidationError);
    }

    #[test]
    fn unavailable_mode_returns_keyring_unavailable() {
        let store = InMemoryCredentialStore::unavailable();
        let status = store.status();
        assert!(!status.available);
        assert!(status.message.contains("indisponível"));

        assert_eq!(
            store.store("api-token", "secret").unwrap_err().code(),
            ErrorCode::KeyringUnavailable
        );
        assert_eq!(
            store.get("api-token").unwrap_err().code(),
            ErrorCode::KeyringUnavailable
        );
        assert_eq!(
            store.delete("api-token").unwrap_err().code(),
            ErrorCode::KeyringUnavailable
        );
    }
}
