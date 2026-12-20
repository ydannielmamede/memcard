# Visão geral (`/overview`)

Arquivo Figma: `ErLKUiRggvPIDUJjZeUaYu` · Dono da implementação: Wave 1 (`desktop/src/features/overview/**` + shell compartilhado `Sidebar`, `Topbar`, `topbarStates`, `navigation`, `tokens.css`).

## Frames cobertos

| Node ID | Frame | Rota / modo | Componentes usados | Estados | Assets locais | Interações / gatilhos | Pendências |
|---|---|---|---|---|---|---|---|
| `2:75` | Visão geral (1440×900) | `/overview` (`variant="default"`) | `PageHeader`, `ServerHeroCard`, `ScannerAlertBanner`, `OperationsRow`, `DevicesAndStorageRow`, `ConnectionStatesRow`, `ProgressBar` | Conectado (`✓ Conectado`) | `src/assets/overview/activity-trace-dark.svg` | `@go-connect` → `/connect`, `@scan` → `openDialog("2:2810")`, `@go-storage` → `/storage`, `@go-conflicts` → `/conflicts`, `@go-pc` → `/pc-sync`, `@go-offline` → `/overview/offline`, `@go-expired` → `/overview/expired`, `@go-compact` → toggle compacto | `@profile` (troca de papel) e `@nav8` condicional seguem sem modal definido |
| `2:1761` | Visão geral · Modo offline (1440×900) | `/overview/offline` (`variant="offline"`, `handle.session="offline"`) | Mesmos + `ConnectionBanner` | Offline (`○ Desconectado` na topbar, `Dados atualizados há 12 min`, `○ Cache local` no hero) | `src/assets/overview/activity-trace-dark.svg` | `@go-connect` → `/connect`, `@perm` (`Verificar agora`) → `openDialog("2:3239")` (apenas clique por acessibilidade; no Figma também há `ON_HOVER`), `@go-expired` → `/overview/expired`; pill `Modo offline` não clicável | Botão de janela compacta omitido no frame Figma, mantido no shell persistente |
| `2:1943` | Visão geral · Sessão expirada (1440×900) | `/overview/expired` (`variant="expired"`, `handle.session="expired"`) | Mesmos + `ConnectionBanner` (`tone="accent"`) | Sessão expirada (`△ Sessão expirada` na topbar, `Dados atualizados há 2 min`, `○ Acesso expirado` no hero) | `src/assets/overview/activity-trace-dark.svg` | `@go-connect` → `/connect`, `@perm` (`Verificar agora`) → `openDialog("2:3239")`, `@go-offline` → `/overview/offline`; pill `Sessão expirada` não clicável | Mesmo do offline |
| `2:2633` | Visão geral · 1100 × 700 | `/overview` com `data-compact="true"` | Mesmos | Compacto (sidebar `224px`, topbar `0 16px` / gap `8px`, página `20px`, botão rodapé `Janela de 1440 × 900`) | `src/assets/overview/activity-trace-compact.svg` (128×48) | `@go-home` → toggle compacto | Sem divergência de conteúdo |
| `2:3358` | Visão geral · Tema claro (1440×900) | `/overview` com `data-theme="light"` | Mesmos | Tema claro (`data-theme="light"`, label `Tema claro`) | `src/assets/overview/activity-trace-light.svg`, `src/assets/icons/light/{brand-memory,status-shield,theme-light}.svg` | `@theme` → toggle tema | `text/error` e `text/on-accent` seguem pendentes em `tokens.css` (não retornados por `get_variable_defs` em `2:3358`) |

## Notas de fidelidade (shell + overview)

- **Ícones da sidebar**: usam os SVGs originais em `src/assets/icons/` via `mask-image` com `background-color: currentColor` para refletir corretamente tema escuro/claro e item ativo em qualquer rota sem duplicar ou editar arquivos SVG. Marca (`brand-memory`), escudo (`status-shield`) e tema (`theme-dark` / `theme-light`) usam diretamente os arquivos exportados do Figma para escuro e claro.
- **Ícone de janela compacta**: no Figma (`2:75`, `2:2633`, `2:3358`), o ícone de `Janela de 1100 × 700` / `Janela de 1440 × 900` é o mesmo ícone de sol (`theme-dark.svg` / `theme-light.svg`), portanto foi reutilizado sem criar ícone paralelo.
- **Borda do item ativo da sidebar**: adicionado `border: 1px solid transparent` em `.item` para eliminar deslocamento de 1px ao alternar rota ativa.
- **Divisórias do shell**: `Sidebar` usa `border-right` e `Topbar` usa `border-bottom` (evita dobra de 2px na junção).
- **Badge de conflitos (`2`)**: removido `margin-left: 12px` para usar `gap: 10px` como no Figma.
- **Barras de progresso (P3 intencional)**: no Figma, as barras estáticas tinham larguras fixas (`112px` e `152px`); na implementação elas refletem dinamicamente `64%` e `37%` para coerência com os rótulos numéricos.
- **Altura dos cartões inferiores (P3 intencional)**: `Agentes e dispositivos` e `Armazenamento` usam `align-items: stretch` na grid de 2 colunas para alinhar bases visualmente.
- **Badge do hero em offline/expired**: mantido `tone="success"` (`surface/success` + `text/success`) porque os frames `2:1761` e `2:1943` do Figma aplicam explicitamente essas variáveis em `○ Cache local` e `○ Acesso expirado`.
- **Acessibilidade**: gatilhos `@perm` abrem `2:3239` no clique (não em hover) para evitar abertura acidental e armadilha de foco.
- **Validação visual (Chromium Playwright)**:
  - `/tmp/shots/overview-dark.png` (1440×900 dark) — aprovado (0 erros de console)
  - `/tmp/shots/overview-offline.png` (1440×900 offline) — aprovado (0 erros de console)
  - `/tmp/shots/overview-expired.png` (1440×900 expired) — aprovado (0 erros de console)
  - `/tmp/shots/overview-light.png` (1440×900 light) — aprovado com ressalva P2 (ver abaixo)
  - `/tmp/shots/overview-compact.png` (1100×700 compact) — aprovado (0 erros de console)
- **Divergência P2 (asset Figma)**: o `<pattern>` interno dos SVGs `activity-trace-{dark,light}.svg` exportados do Figma traz `stroke="#31524D"` fixo (não vinculado a variável de tema). No Chromium ele aparece nítido (especialmente no tema claro, onde fica mais escuro que o fundo `#e3f1eb`); no preview PNG do Figma o padrão só apareceu no frame compacto (`2:2633`). O SVG original foi mantido sem edição.
