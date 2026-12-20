# Sincronização e conflitos — Backend Desktop MemCard

## Princípios

- O **servidor MemCard** permanece fonte central do catálogo, histórico, versões e conflitos.
- **Sem sobrescrita silenciosa:** conflitos são exibidos para decisão manual com origem, timestamp, tamanho e SHA-256.
- **Baixar para testar (`server_download_version` / `conflict_download_copy`):** baixa ou copia o arquivo para `~/Downloads/MemCard/<jogo-slug>/` com sufixo numérico único quando necessário, valida SHA-256 e nunca substitui o save ativo.
- **Resolução remota e restauração (API v1):** implementadas em `panel/saves/api_v1_writes.py` com escopos `write`/`admin`, confirmação explícita (`CONFIRMAR`) para restauração/limpeza, verificação `ALLOW_RESTORE`, publicação de diretiva Switch/PC e auditoria em `AuditEvent`.
- **Estratégia híbrida de saves:** sincronização automática bidirecional de PC via agente `pc-save-sync.py` (embutido em `resources/` do AppImage como fallback caso `~/.local/bin/memcard-pc-sync` não esteja instalado, usando `python3` + Ludusavi + rclone/WebDAV), combinada com download/upload manual direto via API v1.
- **Separação local vs servidor:** preferências visuais e `allowInsecureLocalHttp` residem apenas no SQLite local do desktop; dispositivos, políticas de retenção, tokens e histórico de auditoria residem no servidor MemCard.
- **Automações locais opt-in:** `save_monitoring`, `periodic_discovery` e `agent_auto_update` iniciam sempre como `false` no SQLite e só mudam mediante ação explícita e revogável.
- **Locks por recurso:** `OperationManager` impede duas operações destrutivas concorrentes sobre o mesmo recurso (ex.: `srm-parser`, `pc-sync`, `webdav`).
- **Modo offline:** quando o servidor está inacessível, comandos de leitura retornam o último snapshot válido do SQLite com `fromCache: true` e `lastSyncedAt`.
