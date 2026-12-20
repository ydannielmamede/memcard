# Jogos — Catálogo e Detalhe (MemCard Desktop)

Arquivo Figma: `ErLKUiRggvPIDUJjZeUaYu` · Escopo: 9 frames (5 do catálogo + 4 de detalhe).
Validação visual executada em `1440×900` (tema escuro padrão) comparando `/tmp/shots/*.png` contra screenshots MCP do Figma.

## Frames implementados

| Node ID | Frame Figma | Rota | Componente / Variant | Screenshot local | Status |
|---|---|---|---|---|---|
| `2:233` | Jogos | `/games` | `GamesPage` (`variant="cards"`) | `/tmp/shots/games.png` | Aprovado |
| `2:865` | Jogos · Tabela | `/games/table` | `GamesPage` (`variant="table"`) | `/tmp/shots/games-table.png` | Aprovado |
| `2:4372` | Jogos · Plataforma PC | `/games/platform-pc` | `GamesPage` (`variant="platform-pc"`) | `/tmp/shots/games-platform-pc.png` | Aprovado |
| `2:4504` | Jogos · Favoritos | `/games/favorites` | `GamesPage` (`variant="favorites"`) | `/tmp/shots/games-favorites.png` | Aprovado |
| `2:4635` | Jogos · Atividade de hoje | `/games/today` | `GamesPage` (`variant="today"`) | `/tmp/shots/games-today.png` | Aprovado |
| `2:786` | Hollow Knight | `/games/hollow-knight` | `GameDetailPage` (`slug="hollow-knight"`) | `/tmp/shots/game-hollow-knight.png` | Aprovado |
| `2:3979` | Celeste | `/games/celeste` | `GameDetailPage` (`slug="celeste"`) | `/tmp/shots/game-celeste.png` | Aprovado |
| `2:4110` | Zelda: Ocarina of Time | `/games/zelda-ocarina-of-time` | `GameDetailPage` (`slug="zelda-ocarina-of-time"`) | `/tmp/shots/game-zelda.png` | Aprovado |
| `2:4241` | Stardew Valley | `/games/stardew-valley` | `GameDetailPage` (`slug="stardew-valley"`) | `/tmp/shots/game-stardew.png` | Aprovado |

## Componentes usados

- UI compartilhada (reutilizada sem alterações): `PageHeader`, `Panel`, `LinkButton`, `Tag`.
- Componentes locais em `desktop/src/features/games/components/`:
  - `GamesToolbar` (`GamesToolbar.tsx` + `.module.css`) — barra de busca (`input` local + gatilho `⌕`), pílulas de filtro e alternância `▦ Grade` / `☷ Tabela`.
  - `GameCard` (`GameCard.tsx` + `.module.css`) — cartão de capa, título, plataformas, contagem/atividade e etiqueta de status.
  - `GamesTable` (`GamesTable.tsx` + `.module.css`) — tabela com cabeçalho, divisórias e linhas clicáveis.
  - `SafeLibraryNotice` (`SafeLibraryNotice.tsx` + `.module.css`) — aviso `ⓘ A biblioteca não executa jogos`.
  - `VersionTimeline` (`VersionTimeline.tsx` + `.module.css`) — histórico de versões com marcador `◆`/`◇`, hash SHA-256 monoespaçado, tag de integridade e ação/status de fixação.
- Mocks determinísticos em `desktop/src/features/games/mocks/catalog.ts`.

## Estados cobertos

- Catálogo: `cards` (4 jogos), `table` (4 linhas), `platform-pc` (3 jogos: Hollow Knight, Celeste, Stardew Valley), `favorites` (2 jogos: Hollow Knight, Stardew Valley), `today` (3 jogos: Hollow Knight, Celeste, Stardew Valley).
- Busca local em memória (filtra por título e plataforma) com estado vazio (`Nenhum jogo encontrado`).
- Detalhe: 4 slugs oficiais com resumo, metadados e 3 versões de histórico cada + fallback elegante para `:slug` desconhecido (`Jogo não encontrado` com `← Voltar aos jogos`).
- Modo somente leitura preparado em `GameDetailPage` via prop opcional `readOnly?: boolean`.

## Assets exportados

| Asset Figma | Caminho local | Dimensão original | Uso |
|---|---|---|---|
| `Capa · Hollow Knight` (`95faff8edf245363.png`) | `desktop/src/assets/games/hollow-knight.png` | 460×215 | Card catálogo e detalhe `hollow-knight` |
| `Capa · Celeste` (`2fd0c63299478fd4.png`) | `desktop/src/assets/games/celeste.png` | 460×215 | Card catálogo e detalhe `celeste` |
| `Capa · Zelda: Ocarina of Time` (`586ef9bb48fd8129.png`) | `desktop/src/assets/games/zelda-ocarina-of-time.png` | 378×264 | Card catálogo e detalhe `zelda-ocarina-of-time` |
| `Capa · Stardew Valley` (`23bb3d5d7df79ac9.png`) | `desktop/src/assets/games/stardew-valley.png` | 460×215 | Card catálogo e detalhe `stardew-valley` |

## Interações e gatilhos de diálogo (`get_interaction_context`)

| Elemento | Frame(s) | Ação |
|---|---|---|
| Botão `⌕` (`@search`) | Todos os 5 do catálogo | `openDialog("2:3313")` (Diálogo · Buscar jogo); o `<input>` filtra localmente |
| `Plataformas ▾` (`@filter`) | `2:233`, `2:865`, `2:4504`, `2:4635` | `openDialog("2:3289")` (Diálogo · Filtrar por plataforma) |
| `✓ PC` (`@filter`) | `2:4372` | Navega para `/games` |
| `☆ Favoritos` (`@fav`) | `2:233`, `2:865`, `2:4372`, `2:4635` | `openDialog("2:3297")` (Diálogo · Favoritos) |
| `★ Favoritos` (`@fav`) | `2:4504` | Navega para `/games` |
| `Atividade ▾` (`@activity`) | `2:233`, `2:865`, `2:4372`, `2:4504` | `openDialog("2:3305")` (Diálogo · Filtrar por atividade) |
| `✓ Hoje` (`@activity`) | `2:4635` | Navega para `/games` |
| `☷ Tabela` (`@go-table`) | `2:233`, `2:4372`, `2:4504`, `2:4635` | Navega para `/games/table` |
| `▦ Grade` (`@go-games`) | `2:865` | Navega para `/games` |
| Cards / linhas de jogo | Todos os 5 do catálogo | Navega para `/games/:slug` |
| `← Voltar aos jogos` (`@go-games`) | Todos os 4 de detalhe + fallback | Navega para `/games` |
| `◇ Fixar` (`@pin`) | `2:786` (Hollow Knight) | `openDialog("2:2995")` (ou `openDialog("2:3223")` quando `readOnly={true}`) |

## Divergências restantes (P0–P3) e sugestões para arquivos compartilhados

- **P0 / P1 / P2**: nenhuma divergência identificada no escopo de `features/games`.
- **P3 (componentes compartilhados, fora do escopo da Wave 1)**:
  - `desktop/src/components/ui/Tag.tsx`: adicionar variante `tone="selection"` (`var(--surface-selection)` / `var(--text-accent)`) e revisar padding vertical (`4px 8px` atual vs `5px 8px` nos frames de Jogos).
  - `desktop/src/components/ui/PageHeader.module.css`: `.eyebrow` não tem `white-space: pre`, então `"BIBLIOTECA  /  JOGOS"` colapsa espaços duplos no detalhe do jogo.
- **Pendências / ambiguidades**:
  - Os frames Figma não exibem botão de estrela individual por card nem seletor de slot no detalhe (Hollow Knight apenas mostra o texto `Slot 1` no resumo); mantida fidelidade visual aos frames.
  - Estado global de `readOnly` (variável Figma `VariableID:2:4767`) ainda não existe em `UiPrefs`; `GameDetailPage` já aceita `readOnly?: boolean` para integração na Wave 2.
  - Nenhum token novo foi necessário em `tokens.css`; `coverBg: "#203752"` (fallback atrás da capa de Hollow Knight) foi mantido inline no dado do mock.
