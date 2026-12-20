# Modelo de domínio — Backend Desktop MemCard

Entidades centrais em `desktop/src-tauri/src/domain/models.rs`:

- **`AppSettings`**: `theme`, `compact`, `allowInsecureLocalHttp`, `lastGameQuery` (preferências locais não secretas).
- **`ServerProfile`**: `baseUrl`, `credentialRef`, `allowInsecureLocalHttp`, `apiVersion`, `userName`, `userRole`, `scopes`, `status` (`disconnected | connecting | connected | expired | revoked | error`), `lastTestedAt`, `lastSyncedAt`.
- **`GameSummary` / `SaveVersion`**: espelho do catálogo da API v1 do servidor (ID estável, nome, plataforma, core, favorito, override de retenção, versões com `sha256`, tamanho, integridade, pin, nota, dispositivo).
- **`ConflictItem`**: divergência reportada pelo servidor (`id`, `gameId`, `gameName`, `platform`, `relativePath`, `reason`, `isOpen`, timestamps, `chosenVersionId`).
- **`StorageSummary` / `BackgroundJob`**: uso de saves/snapshots/mídia/banco, disco livre, status de backup/verificação e fila de jobs do servidor.
- **`AgentStatus` / `LocalAutomation`**: estado de agentes reportados pelo servidor, estado local do `memcard-pc-sync`, e 3 flags opt-in (`save_monitoring`, `periodic_discovery`, `agent_auto_update`), todas `false` por padrão.
- **`SrmDetection` / `ParserDiff` / `DesktopLauncherPreview`**: raízes Steam, `userData` SRM, status de execução (`/proc`), diff estruturado (`+`, `~`, `=`) e prévia de atalhos `.desktop` com status de ícone explícito.
- **`WebDavProfile`**: `baseUrl`, `username`, `credentialRef` (sem senha), `allowInsecureLocalHttp`, `lastCheckedAt`, `lastStatus`.
- **`OperationRecord`**: `operationId`, `kind`, `status` (`queued | running | completed | failed | cancelled`), `progressPct` (`Option<u8>` — nunca inventada), `stage`, `message`, `errorCode`, timestamps UTC.
- **`RetroArchLocalScan`**: caminho inspecionado, contagem de saves, bytes totais e amostra/lista de hashes SHA-256 (somente leitura).

## Regras

- IDs estáveis (`i64` do servidor ou UUID/chaves fixas locais); nunca nomes de exibição como chave primária.
- Timestamps internos em RFC3339 UTC.
- Nenhum campo de token/senha em modelos persistidos ou serializados para a UI.
