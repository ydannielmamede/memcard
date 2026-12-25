# appimage/

Saída da compilação do app desktop (MemCard Desktop, Tauri) em AppImage.

- Gerar/atualizar: `make appimage` (ou `appimage/build.sh`).
- Os arquivos `*.AppImage` são ignorados pelo git (passam de 100 MiB); apenas este README e os scripts são versionados.
- O AppImage embute versões fixadas e verificadas por SHA-256 de `rclone` e `ludusavi` (manifesto em `desktop/src-tauri/resources/tools-manifest.json`, licenças em `desktop/src-tauri/resources/tools/THIRD_PARTY_LICENSES.txt`).
- Pré-requisitos de build (Arch): `rustup webkit2gtk-4.1 libayatana-appindicator patchelf squashfs-tools`.
- Rodar sem FUSE: `./MemCard*.AppImage --appimage-extract-and-run`.
- Validar execução em ambiente limpo (sem `rclone`/`ludusavi` no `PATH`): `bash scripts/test-appimage-clean-env.sh`.

## Instalação fora do AppImage

Fora do AppImage, o MemCard Desktop verifica primeiro cópias gerenciadas (`~/.local/share/memcard-desktop/tools/`) e depois pacotes do sistema (`PATH`). Quando `rclone` ou `ludusavi` não estiver disponível, a interface oferece o botão **Instalar / Recuperar**, que baixa a versão fixada do manifesto com verificação SHA-256, progresso e cancelamento — sem exigir comandos no fluxo padrão.

Pacotes suportados por distribuição (alternativa opcional):
- **Arch Linux:** `rclone`, `ludusavi` (AUR)
- **Debian / Ubuntu:** `rclone` (apt) ou instalador embutido para `ludusavi`
- **Fedora:** `rclone` (dnf) ou instalador embutido para `ludusavi`

Regra: sempre que uma nova funcionalidade do desktop exigir recompilação, rode `make appimage` e deixe o AppImage atualizado aqui.
