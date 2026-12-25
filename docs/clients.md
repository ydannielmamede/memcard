# Matriz de compatibilidade de clientes

| Cliente / Modo | Suporte | Descoberta | Observações |
|---|---|---|---|
| MemCard Desktop (AppImage Linux x86_64) | **Automático** (pareamento por URL) | Integrado | Embute `rclone` e `ludusavi` verificados por SHA-256; fora do AppImage oferece **Instalar / Recuperar** |
| PC Ludusavi/rclone (`--mode sync` / `--wrap`) | **Manual / Wrapper** | `--scan` manual | Puxa antes de abrir e envia ao fechar; recomendado enquanto piloto estiver ativo |
| PC watcher contínuo (`--watch`) | **Opt-in** (desabilitado por padrão) | Apenas jogos já configurados | Fila limitada (`64`), sem `IN_MODIFY`, pausa durante gameplay, backoff e controles na UI |
| Switch Recomps (`--wrap` / `--watch`) | **Manual / Opt-in** | Descoberta ou manual | Watcher desabilitado por padrão; aplica limites `Nice=19`, `IOSchedulingClass=idle`, `CPUQuota=25%` |
| JKSV (console Nintendo Switch) | **Manual** | Export/import no console | Nunca acessa saves protegidos nem Nintendo Switch Online |
| RetroArch 1.22+ | **Manual** (Cloud Sync WebDAV nativo) | Arquivos em `/retroarch/` | Não execute agente paralelo na mesma pasta (verifique sobreposição em Conexões) |
| Android / iPhone / emuladores standalone | **Manual** (cliente WebDAV compatível) | Pastas `/standalone/`, `/retroarch/`, `/jksv/` | Sem agente MemCard instalado nesses dispositivos |
| Steam Cloud / PSN / Nintendo Switch Online | **Não suportado (fora do escopo)** | — | Sem integração oficial nem acesso a saves protegidos |

## Piloto e ativação de watchers

Todos os watchers contínuos permanecem **desabilitados por padrão** e nunca são
ativados automaticamente após atualização. Só recomende ativação contínua após
aprovar os gates de desempenho (`p95 <= +2%`, `p99 <= +3%`, `idle CPU <= 0,5%`,
`0` leituras de save durante gameplay) via captura real de MangoHud em mais de
um ambiente (`scripts/benchmark-watcher.py --mangohud-off ... --mangohud-on ...`).
