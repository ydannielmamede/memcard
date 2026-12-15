pub mod conflicts;
pub mod discovery;
pub mod engine;
pub mod error;
pub mod jksv;
pub mod storage;
pub mod telemetry;
pub mod webdav;

#[cfg(feature = "uniffi")]
uniffi::setup_scaffolding!();

/// Helper exportado via UniFFI para extrair Title ID diretamente no Android (Kotlin).
#[cfg_attr(feature = "uniffi", uniffi::export)]
pub fn core_extract_title_id(nx_meta_bytes: Vec<u8>) -> Option<String> {
    jksv::extract_title_id_from_nx_meta(&nx_meta_bytes)
}

/// Helper exportado via UniFFI para gerar slug compatível com o painel MemCard.
#[cfg_attr(feature = "uniffi", uniffi::export)]
pub fn core_slugify(name: String) -> String {
    jksv::slugify_name(&name)
}
