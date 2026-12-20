# Sincronização e conflitos — Backend Desktop MemCard

## Princípios

- O **servidor MemCard** permanece fonte central do catálogo, histórico, versões e conflitos.
- **Sem sobrescrita silenciosa:** conflitos são exibidos para decisão manual com origem, timestamp, tamanho e SHA-256.
- **Baixar para testar (`conflict_download_copy`):** copia o arquivo para `~/Downloads/MemCard/<jogo-slug>/` com sufixo numérico único quando necessário, valida SHA-256 e nunca substitui o save ativo.
- **Resolução remota e restauração:** dependem de endpoints de escrita ainda ausentes na API v1 (`panel/saves/api_v1.py`). Quando conectado ao servidor real, o app informa honestamente via `SERVER_WRITE_API_UNAVAILABLE` e orienta usar o painel web até a evolução da API.
- **Automações locais opt-in:** `save_monitoring`, `periodic_discovery` e `agent_auto_update` iniciam sempre como `false` no SQLite e só mudam mediante ação explícita e revogável.
- **Locks por recurso:** `OperationManager` impede duas operações destrutivas concorrentes sobre o mesmo recurso (ex.: `srm-parser`, `pc-sync`, `webdav`).
- **Modo offline:** quando o servidor está inacessível, comandos de leitura retornam o último snapshot válido do SQLite com `fromCache: true` e `lastSyncedAt`.
