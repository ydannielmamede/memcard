# Inventário de assets — MemCard Desktop

Todos os assets foram exportados diretamente do Figma (`ErLKUiRggvPIDUJjZeUaYu`) e armazenados localmente em `desktop/src/assets/`. Nenhuma URL temporária do Figma existe em `src/` ou `dist/`.

## Capas de jogos (`desktop/src/assets/games/`)

| Arquivo local | Tipo | Dimensão / tamanho | Uso |
|---|---|---|---|
| `src/assets/games/hollow-knight.png` | PNG | 460×215 · 43 KB | `/games`, `/games/platform-pc`, `/games/favorites`, `/games/today`, `/games/hollow-knight` |
| `src/assets/games/celeste.png` | PNG | 460×215 · 44 KB | `/games`, `/games/platform-pc`, `/games/today`, `/games/celeste` |
| `src/assets/games/stardew-valley.png` | PNG | 460×215 · 58 KB | `/games`, `/games/platform-pc`, `/games/favorites`, `/games/today`, `/games/stardew-valley` |
| `src/assets/games/zelda-ocarina-of-time.png` | PNG | 378×264 · 127 KB | `/games`, `/games/zelda-ocarina-of-time` |

## Gráficos de atividade (`desktop/src/assets/overview/`)

| Arquivo local | Tipo | Dimensão / tamanho | Uso | Observação |
|---|---|---|---|---|
| `src/assets/overview/activity-trace-dark.svg` | SVG | 262×72 · 1.5 KB | `/overview`, `/overview/offline`, `/overview/expired` (tema escuro) | `<pattern>` interno usa `stroke="#31524D"` literal |
| `src/assets/overview/activity-trace-light.svg` | SVG | 262×72 · 1.5 KB | `/overview` (tema claro) | Mesmo `<pattern>` fixo do Figma (P2 documentado) |
| `src/assets/overview/activity-trace-compact.svg` | SVG | 128×48 · 1.7 KB | `/overview` (modo compacto `1100×700`) | — |

## Controles específicos (`desktop/src/assets/pc-sync/`)

| Arquivo local | Tipo | Dimensão / tamanho | Uso |
|---|---|---|---|
| `src/assets/pc-sync/toggle-dot.svg` | SVG | 12×12 · 231 B | Pill de automação (`Desligado`) em `/pc-sync` |

## Ícones do shell (`desktop/src/assets/icons/` e `light/`)

| Conjunto | Arquivos | Dimensão | Uso |
|---|---|---|---|
| Marca / status / tema (escuro) | `brand-memory.svg` (22×22), `status-shield.svg` (17×17), `theme-dark.svg` (16×16) | 16–22px | `Sidebar` e `Topbar` (tema escuro) |
| Marca / status / tema (claro) | `light/brand-memory.svg` (22×22), `light/status-shield.svg` (17×17), `light/theme-light.svg` (16×16) | 16–22px | `Sidebar` e `Topbar` (tema claro) |
| Navegação (tema escuro) | `nav-connect.svg`, `nav-overview.svg`, `nav-games.svg`, `nav-conflicts.svg`, `nav-pc-sync.svg`, `nav-steam-srm.svg`, `nav-integrations.svg`, `nav-storage.svg`, `nav-settings.svg` | 17×17 | `Sidebar` via CSS `mask-image` + `currentColor` |
| Navegação (tema claro) | `light/nav-*.svg` (mesmos 9 nomes) | 17×17 | Exportados do Figma (`2:3358`); atualmente substituídos dinamicamente por `mask-image` sobre os SVGs base (evita troca redundante de DOM) |
| Legado | `icons/activity-trace.svg` | 262×72 | Cópia inicial substituída por `overview/activity-trace-*.svg` (candidata a limpeza futura) |

## Fontes empacotadas (`@fontsource/*`)

- `@fontsource/inter` (`400`, `500`, `600`, `700`) — arquivos `.woff2`/`.woff` em `dist/assets/`.
- `@fontsource/jetbrains-mono` (`400`) — arquivos `.woff2`/`.woff` em `dist/assets/`.
