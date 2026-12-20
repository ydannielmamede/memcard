use crate::domain::errors::AppResult;
use crate::domain::models::CredentialStoreStatusDto;

/// Fronteira isolada para armazenamento seguro de segredos (OS Keyring ou mock em memória).
pub trait CredentialStore: Send + Sync {
    fn status(&self) -> CredentialStoreStatusDto;
    fn store(&self, key: &str, secret: &str) -> AppResult<()>;
    fn get(&self, key: &str) -> AppResult<Option<String>>;
    fn delete(&self, key: &str) -> AppResult<()>;
}
