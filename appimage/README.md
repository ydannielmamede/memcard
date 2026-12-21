# appimage/

Saída da compilação do app desktop (MemCard Desktop, Tauri) em AppImage.

- Gerar/atualizar: `make appimage` (ou `appimage/build.sh`).
- Os arquivos `*.AppImage` são ignorados pelo git (passam de 100 MiB); apenas este README e o script são versionados.
- Pré-requisitos (Arch): `rustup webkit2gtk-4.1 libayatana-appindicator patchelf squashfs-tools`.
- Rodar sem FUSE: `./MemCard*.AppImage --appimage-extract-and-run`.

Regra: sempre que uma nova funcionalidade do desktop exigir recompilação, rode `make appimage` e deixe o AppImage atualizado aqui.
