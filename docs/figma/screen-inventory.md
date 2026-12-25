# Inventário de telas — MemCard Design (GH2eiwTa44dfWUQpGHKZR1)

Arquivo Figma: [`Memcard-Design`](https://www.figma.com/design/GH2eiwTa44dfWUQpGHKZR1/Memcard-Design?node-id=0-1) (`22` frames: `6` Painel Web + `16` Desktop).  
Plano consolidado: [`plan/redesign-web-desktop-figma.md`](../../plan/redesign-web-desktop-figma.md).

## Taxonomia aplicada

Em todas as telas redesenhadas, referências legadas do Figma a `"Nintendo Switch"` / `"Switch Recomps"` foram adaptadas para **`Windows (Proton)`** vs **`Nativos / Recompilados`** (plataforma exibida **`Recompilados`**), mantendo compatibilidade interna silenciosa (`/jksv/`, `memcard-jksv`, `switch-sync.json`, IPC `switch_agent_*`).

## App Desktop (`desktop/src/`) — 16 frames

| Node ID | Frame Figma | Rota React | Implementação |
| --- | --- | --- | --- |
| `3:2` | Visão geral | `/overview` | `features/overview/OverviewPage.tsx` (4 KPI cards, banner coral + Lime `Resolver`, `Atividade recente`) |
| `3:46` | Conectar · Desconectado | `/connect` | `features/connect/ConnectPage.tsx` (card centralizado minimalista + pareamento por URL) |
| `3:89` | Conectar · Conectado | `/connect` | `features/connect/ConnectPage.tsx` (`Este computador` + `Aparelhos conectados` + `WebDAV`) |
| `3:133` | Jogos | `/games` | `features/games/GamesPage.tsx` (capas `2:3` com borda coral em conflito, `Grade · Lista`, pills) |
| `7:2` | Detalhe do jogo | `/games/:slug` | `features/games/GameDetailPage.tsx` (hero banner + capa `2:3` `contain`, `2fr 1fr` timeline + política) |
| `3:177` | Conflitos | `/conflicts` | `features/conflicts/ConflictsPage.tsx` (lista de cards largos + `Comparar e resolver`) |
| `10:63` | Conflito · Comparar versões | `/conflicts` (sub-view) | `features/conflicts/ConflictsPage.tsx` (comparação lado a lado + `CONFIRMAR` + política + undo) |
| `3:221` | Jogos no PC | `/pc-sync` | `features/pc-sync/PcSyncPage.tsx` (abas `Windows (Proton)` \| `Nativos / Recompilados`, `Auto sync` pill) |
| `10:2` | Jogos no PC · Automação | `/pc-sync` | `features/pc-sync/PcSyncPage.tsx` (automação opcional + ferramentas + watcher opt-in em `AdvancedDetails`) |
| `3:265` | Biblioteca Steam | `/steam-srm` | `features/steam-srm/SteamSrmPage.tsx` (abas Obsidian, parsers SRM, diff e atalhos `.desktop`) |
| `3:309` | Conexões | `/integrations` | `features/integrations/IntegrationsPage.tsx` (lista limpa de integrações) |
| `11:2` | Conexões · Integrações | `/integrations` (topo) | `features/integrations/IntegrationsPage.tsx` (card WebDAV no topo com pareamento e subpath tests) |
| `3:353` | Armazenamento | `/storage` | `features/storage/StoragePage.tsx` (aba `Discos locais` com `LocalLibrariesPanel`) |
| `11:58` | Armazenamento · Tarefas e limpeza | `/storage` | `features/storage/StoragePage.tsx` (aba `Tarefas e limpeza` com simulação e `CONFIRMAR`) |
| `3:397` | Configurações | `/settings` | `features/settings/SettingsPage.tsx` (aba `Geral` com `Sistema/Escuro/Claro`, switches Lime e diagnóstico) |
| `11:109` | Configurações · Administração | `/settings` | `features/settings/SettingsPage.tsx` (aba `Administração` com retenção, dispositivos, tokens e auditoria) |

## Painel Web (`panel/`) — 6 frames + sub-páginas

| Node ID | Frame Figma | Template Django | Notas |
| --- | --- | --- | --- |
| `2:2` | Catálogo (Grade) | `saves/dashboard.html` | Grid `2:3` com borda coral em conflito, `● Sincronizado`/`● Conflito`, busca e pills |
| `2:220` | Catálogo em lista | `saves/dashboard.html` (`?view=list`) | Tabela `.games-list-table` com miniatura `32×32`, plataforma, versões e status |
| `2:119` | Detalhe do jogo | `saves/game_detail.html` | Breadcrumb `Catálogo / <plataforma>`, CTA Lime `Baixar versão atual (.zip)` |
| `2:144` | Conflito | `saves/conflict_detail.html` | Eyebrow coral, `Dois aparelhos, dois saves.`, borda Lime + `MAIS RECENTE` + `CONFIRMAR` |
| `2:169` | Conectar | `saves/connect.html` | 4 cards horizontais com borda Lime + passos `1`/`2`/`3` em Lime (todos os IDs preservados) |
| `2:195` | Configurações | `saves/settings.html` | `_settings_tabs.html`, 4 KPI cards (`Servidor`, `Scanner`, `Armazenamento`, `Conflitos`), switches Lime |
| — | Sub-abas & Auth | `saves/{devices,storage,backup,scan_history,operations,security,activity}.html`, `registration/{login,totp_verify}.html` | Reutilizam `_settings_tabs.html` e paleta Obsidian + Electric Lime |
