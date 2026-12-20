// Camada desktop apenas: abre a janela Tauri. Sem comandos `invoke`, sem backend.
#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .run(tauri::generate_context!())
        .expect("erro ao executar o MemCard Desktop");
}
