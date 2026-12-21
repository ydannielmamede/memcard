# Regras do projeto

- Sempre que implementar uma nova funcionalidade no app desktop (`desktop/`) e for necessário recompilar, gere o AppImage atualizado em `appimage/` executando `make appimage` (ou `appimage/build.sh`) ao final e informe o caminho do arquivo gerado.
- Se o toolchain (cargo, webkit2gtk-4.1) estiver ausente, avise o usuário em vez de pular a etapa.
