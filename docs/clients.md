# Compatibilidade de clientes

| Cliente / Modo | Status | Descoberta | Observações |
|---|---|---|---|
| MemCard Desktop (AppImage Linux x86_64) | Automático (pareamento por URL) | Integrado | Embute `rclone` e `ludusavi` com SHA-256 verificado; fora do AppImage oferece botão **Instalar / Recuperar** |
| PC Ludusavi/rclone (`--mode sync` / `--wrap`) | Manual / wrapper por jogo | `--scan` manual | Puxa antes de abrir e envia ao fechar; recomendado até gate de frametime passar |
| PC watcher contínuo (`--watch`) | Opt-in (desativado por padrão) | Apenas jogos já configurados | Não habilitar por padrão enquanto o gate de desempenho não passar |
| JKSV Nintendo Switch + Recomps (`--wrap` / `--watch`) | Manual / Opt-in | Manual ou payload configurado | Requer exportação/importação via JKSV no console quando aplicável |
| RetroArch 1.22+ | Manual (Cloud Sync nativo) | Arquivos em `retroarch/saves/` | Configure WebDAV direto no RetroArch; não rode agente paralelo na mesma pasta |
| Android / iPhone / emuladores standalone | Manual (WebDAV compatível) | Conforme cliente | Sem agente MemCard instalado |
| Steam Cloud / PSN / Nintendo Switch Online | **Não suportado (fora do escopo)** | — | Sem acesso a saves protegidos por plataforma |

## Instalação fora do AppImage

- O caminho padrão não exige comandos: caso `rclone` ou `ludusavi` esteja ausente, use o botão **Instalar / Recuperar** em **Jogos no PC** ou **Configurações → Diagnóstico de ferramentas** (download com SHA-256 fixado, progresso e cancelamento).
- Caso prefira pacotes da distribuição, `rclone` e `ludusavi` do sistema são usados apenas como fallback quando não há cópia embutida nem gerenciada pelo MemCard.

Use `--scan` manualmente ao descobrir novos jogos. `--watch` permanece opt-in e
desabilitado por padrão até validação dos gates de desempenho em hardware real.
Consulte [`docs/cloud-experience-baseline.md`](cloud-experience-baseline.md) para
o inventário completo e protocolo de benchmark.
