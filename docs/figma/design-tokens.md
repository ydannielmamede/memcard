# Design tokens — Memcard Desktop PC Design

Fonte: `get_variable_defs` nos frames `2:75` (escuro), `2:3358` (claro), `2:312`, `2:2125`/`2:2270`/`2:3183`/`2:3231` (erros/diálogos) e inspeção final das 26 telas + 42 diálogos.  
Implementação: [`desktop/src/styles/tokens.css`](../../desktop/src/styles/tokens.css).

## Cores (variáveis Figma → CSS)

| Variável Figma | Escuro | Claro | CSS |
|---|---|---|---|
| surface/window | `#12181a` | `#f2f6f5` | `--surface-window` |
| surface/sidebar | `#151d20` | `#e8f0ed` | `--surface-sidebar` |
| surface/topbar | `#171f22` | `#f8faf9` | `--surface-topbar` |
| surface/panel | `#1b2428` | `#ffffff` | `--surface-panel` |
| surface/button | `#273438` | `#e0eae7` | `--surface-button` |
| surface/tag | `#202b2e` | `#edf3f1` | `--surface-tag` |
| surface/selection | `#193a34` | `#d8f0e8` | `--surface-selection` |
| surface/server | `#172d2b` | `#e3f1eb` | `--surface-server` |
| surface/accent | `#71e4ca` | `#91ebd4` | `--surface-accent` |
| surface/success | `#20392d` | `#e0f2e4` | `--surface-success` |
| surface/warning | `#392f24` | `#f5ead7` | `--surface-warning` |
| surface/warning-action | `#403529` | `#f0e2c8` | `--surface-warning-action` |
| surface/alert | `#30271f` | `#faeedc` | `--surface-alert` |
| *(overlay backdrop)* | `rgba(0, 0, 0, 0.55)` | `rgba(0, 0, 0, 0.55)` | `--surface-scrim` |
| text/primary | `#eef4f3` | `#172522` | `--text-primary` |
| text/secondary | `#a8b9ba` | `#485d56` | `--text-secondary` |
| text/accent | `#71e4ca` | `#17634f` | `--text-accent` |
| text/success | `#a2e6b0` | `#265933` | `--text-success` |
| text/warning | `#f1c47d` | `#704715` | `--text-warning` |
| text/error | `#ffaaa6` | `#a62b26` *(fallback acessível)* | `--text-error` |
| text/on-accent | `#102824` | — *(pendente, usa `#102824`)* | `--text-on-accent` |
| border/default | `#303e42` | `#c6d4d0` | `--border-default` |
| border/selection | `#315e53` | `#6fa697` | `--border-selection` |
| border/focus | `#71e4ca` | `#287b64` | `--border-focus` |

Textos variáveis de string: `label/theme` (`"Tema escuro"` / `"Tema claro"`), `rotulo-papel` (`"Rafa Lima  ·  Administrador"` / `"Rafa Lima  ·  Somente leitura"`).

## Tipografia (empacotada localmente via `@fontsource/inter` e `@fontsource/jetbrains-mono`)

| Uso | Família | Peso | Tamanho / line-height |
|---|---|---|---|
| Título de página | Inter | Bold 700 | 32 / 44 |
| Título de hero | Inter | Bold 700 | 25 / 34 |
| Título de diálogo | Inter | Bold 700 | 23 / 33 |
| Nome da marca | Inter | Bold 700 | 15 / 21 |
| Título de alerta / card | Inter | SemiBold 600 | 13 / 18 |
| Subtítulo | Inter | Regular 400 | 13 / 18 |
| Corpo | Inter | Regular 400 | 12 / 17 |
| Item de navegação | Inter | Medium 500 (ativo: SemiBold 600) | 12 / 17 (compacto: 11 / 17) |
| Botão / tag | Inter | SemiBold 600 | 11 / 15 |
| Eyebrow / grupos | JetBrains Mono | Regular 400 | 10 / 14 |
| URL / metadados mono | JetBrains Mono | Regular 400 | 12 / 17 |
| Métrica grande | JetBrains Mono | Regular 400 | 26 / 36 |
| Rodapé mono | JetBrains Mono | Regular 400 | 9 / 13 |

## Raios, sombras, espaçamento e modo compacto

- Raios: `--radius-sm: 6px` (botões, tags), `--radius-md: 8px` (nav, inputs, botões de diálogo), `--radius-lg: 10px` (painéis, marca), `--radius-xl: 12px` (diálogos).
- Sombra: `--shadow-dialog: 0 12px 32px 0 #00000073`.
- Borda: `1px solid var(--border-default)`.
- Dimensões de shell:
  - Padrão (`1440×900`): `--sidebar-width: 256px`, `--topbar-height: 64px`, `--topbar-padding-x: 24px`, `--topbar-gap: 12px`, `--page-padding: 24px 32px`.
  - Compacto (`[data-compact="true"]`, `1100×700`): `--sidebar-width: 224px`, `--topbar-padding-x: 16px`, `--topbar-gap: 8px`, `--page-padding: 20px`.

## Pendências e observações

- `text/error` no tema claro não veio em `get_variable_defs` (`2:3358`); adotado `#a62b26` como fallback acessível (>= 4.5:1 em `--surface-panel` e `--surface-alert`).
- `text/on-accent` no tema claro segue sem valor específico retornado pelo Figma; `#102824` tem excelente contraste sobre `#91ebd4`.
- `coverBg: "#203752"` (fundo atrás da capa de Hollow Knight) permanece no mock de catálogo.
- Zero URLs externas de fonte ou imagem em `src/` e `dist/` (compatível com CSP `default-src 'self'`).
