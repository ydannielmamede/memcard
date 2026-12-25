# Design tokens — MemCard Design (Obsidian + Electric Lime)

Fonte: [`Memcard-Design`](https://www.figma.com/design/GH2eiwTa44dfWUQpGHKZR1/Memcard-Design?node-id=0-1) (`fileKey: GH2eiwTa44dfWUQpGHKZR1`, `22` frames: `6` Painel Web + `16` Desktop).  
Implementação: [`desktop/src/styles/tokens.css`](../../desktop/src/styles/tokens.css) e [`panel/static/css/app.css`](../../panel/static/css/app.css).

## Paleta Dark (padrão) e Light (derivada)

| Token semântico | Dark | Light | Uso principal |
| --- | --- | --- | --- |
| `--surface-window` / `--bg` | `#0b0c0e` | `#f6f7f9` | Canvas global |
| `--surface-sidebar` / `--sidebar-bg` | `#0b0c0e` | `#ffffff` | Barra lateral esquerda (`240px`) |
| `--surface-topbar` | `#0b0c0e` | `#ffffff` | Barra superior Desktop (`56px`) |
| `--surface-panel` / `--surface` | `#17191d` | `#ffffff` | Cards, item ativo da sidebar, inputs |
| `--surface-panel-elevated` / `--surface-2` | `#191c20` | `#eef0f4` | Sub-cards e superfícies elevadas |
| `--surface-button` | `#17191d` | `#f1f3f6` | Botão secundário (hover `#202329` / `#e5e8ee`) |
| `--border-default` / `--border` | `#2a2d34` | `#d8dde6` | Contorno de cards, inputs e botões |
| `--border-subtle` | `#1f2228` | `#e6e9ef` | Divisores de linhas, sidebar e topbar |
| `--border-focus` | `#b9f478` | `#4f8f18` | Foco acessível (`:focus-visible`) |
| `--text-primary` / `--text` | `#f4f5f7` | `#111318` | Títulos, KPIs e texto principal |
| `--text-secondary` | `#a9adb7` | `#525866` | Subtítulos, labels e metadados |
| `--text-muted-soft` / `--text-muted` | `#8e93a0` | `#666d7d` | Dicas discretas e placeholders |
| `--surface-accent` / `--accent` | `#b9f478` | `#b9f478` | **Electric Lime** — CTA primário, switches ligados, marca |
| `--surface-accent-hover` / `--accent-hover` | `#c8f892` | `#a8ec62` | Hover de CTA primário |
| `--text-on-accent` / `--accent-fg` | `#182810` | `#182810` | Texto/ícone sobre `#b9f478` |
| `--status-ok` / `--ok` | `#65dda1` | `#0d7a4c` | Ponto/indicador `Sincronizado` / `Online` |
| `--surface-success` / `--ok-bg` | `#14251c` | `#e7f7ef` | Pill `● Conectado`, card `Save atual` |
| `--text-success` / `--ok-fg` | `#88e7a9` | `#0b663f` | Texto de sucesso |
| `--border-success` / `--ok-border` | `#2e4a3f` | `#9ed8bc` | Borda de pills e card `Save atual` |
| `--status-danger` / `--danger` | `#ff718d` | `#cc294c` | **Coral** — conflito, contador sem caixa, alertas |
| `--surface-error` / `--danger-bg` | `rgba(255, 113, 141, 0.10)` | `#fdecef` | Fundo suave de banner/badge de conflito |
| `--surface-pinned` / `--pinned-bg` | `#1a1625` | `#f3effd` | Fundo de versão fixada |
| `--border-pinned` / `--pinned-border` | `#5b468f` | `#c4b5fd` | Borda de versão fixada |
| `--text-pinned` / `--pinned-fg` | `#c4b5fd` | `#5b21b6` | Texto/badge `Fixado` |
| `--pill-active-bg` / `--pill-active-fg` | `#f4f5f7` / `#0b0c0e` | `#111318` / `#ffffff` | Pill de filtro ativa (`Todos`) |

## Tipografia

- **UI:** `Inter` (`400`, `500`, `600`, `700`) — `@fontsource/inter` no Desktop e Google Fonts no Painel Web.
- **Mono:** `JetBrains Mono` (`400`, `500`, `600`) para hashes SHA-256, caminhos, AppIDs, URLs e diffs.

## Marca

- Ícone quadrado arredondado **Electric Lime** (`#b9f478`) com recorte de cartão de memória em `#182810`:
  - `desktop/src/assets/icons/brand-memory.svg`
  - `desktop/src/assets/icons/light/brand-memory.svg`
  - `panel/static/icons/icon.svg`
