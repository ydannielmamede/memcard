# Validação visual — MemCard Desktop

Comparação realizada em Chromium (Playwright, `desktop/scripts/shot.mjs`, 0 erros de console) contra os screenshots `get_design_context` do Figma (`ErLKUiRggvPIDUJjZeUaYu`), **além de execução real no Tauri 2 / WebKitGTK no Linux (Hyprland/Wayland)**.

## Resumo de execução

- **TypeScript (`tsc --noEmit`)**: PASS (0 erros)
- **Testes (`vitest run`)**: PASS (**13/13 arquivos, 121/121 testes**)
- **Build web (`vite build`)**: PASS (`449ms`, 0 URLs externas/Figma em `src/` e `dist/`)
- **Build Tauri 2 Linux (`CARGO_NET_OFFLINE=true npx tauri build --debug --no-bundle`)**: PASS (`desktop/src-tauri/target/debug/memcard-desktop`, `18.50s`)
- **Execução real WebKitGTK no Linux**: PASS — janela abriu e permaneceu estável no Wayland sem erros/panics GTK ou WebKit; screenshot capturado via `grim` em `/tmp/shots/tauri-linux-window.png` e inspecionado (Inter, JetBrains Mono, SVGs, `mask-image`, barras de progresso, tags e bordas fiéis ao Chromium e ao Figma).
- **Revisão de código (`react-reviewer`)**: 0 CRITICAL; HIGH corrigidos (`--text-error` acessível no tema claro, `--surface-scrim`, `outline` `:focus-visible` compatível com Safari 15/WebKitGTK, `key={openId}` + `aria-describedby` em `DialogHost`, `type="password"` + sem `autoFocus` em `CredentialsPanel`, `aria-current` removido de elementos estáticos, `aria-disabled` em Settings read-only, `min-height: 24px` em alvos clicáveis, barra de progresso do Storage sincronizada em `64%`, `prefers-reduced-motion` reforçado).

## Telas cheias (26/26)

| Node ID | Tela / variante | Dimensão | Captura local | Resultado | Divergências / correções |
|---|---|---|---|---|---|
| `2:75` | Visão geral | 1440×900 | `/tmp/shots/final-overview.png` | Aprovado | P3: barras dinâmicas `64%`/`37%` e base alinhada na grid |
| `2:1761` | Visão geral · Modo offline | 1440×900 | `/tmp/shots/final-overview-offline.png` | Aprovado | P3: `@perm` abre no clique (a11y) |
| `2:1943` | Visão geral · Sessão expirada | 1440×900 | `/tmp/shots/final-overview-expired.png` | Aprovado | P3: `@perm` abre no clique (a11y) |
| `2:2633` | Visão geral · 1100 × 700 | 1100×700 | `/tmp/shots/final-overview-compact.png` | Aprovado | Corrigido clipping em `"Configurações e segurança"` na sidebar 224px |
| `2:3358` | Visão geral · Tema claro | 1440×900 | `/tmp/shots/final-overview-light.png` | Aprovado | P2: `<pattern>` interno do SVG `activity-trace-light.svg` usa `#31524D` fixo do Figma |
| `2:154` | Conectar ao MemCard | 1440×900 | `/tmp/shots/final-connect-v2.png` | Aprovado | Topbar `○ Desconectado` integrada; token `type="password"` sem `autoFocus` |
| `2:4837` | Conectar · Conectado | 1440×900 | `/tmp/shots/final-connect-connected.png` | Aprovado | Topbar `Dados atualizados há 0 min` integrada |
| `2:4974` | Conectar · Conectando | 1440×900 | `/tmp/shots/final-connect-connecting.png` | Aprovado | Topbar `◌ Conectando` integrada |
| `2:233` | Jogos | 1440×900 | `/tmp/shots/final-games.png` | Aprovado | Nenhuma P0–P2 |
| `2:865` | Jogos · Tabela | 1440×900 | `/tmp/shots/final-games-table.png` | Aprovado | Nenhuma P0–P2 |
| `2:4372` | Jogos · Plataforma PC | 1440×900 | `/tmp/shots/final-games-platform-pc.png` | Aprovado | Nenhuma P0–P2 |
| `2:4504` | Jogos · Favoritos | 1440×900 | `/tmp/shots/final-games-favorites.png` | Aprovado | Nenhuma P0–P2 |
| `2:4635` | Jogos · Atividade de hoje | 1440×900 | `/tmp/shots/final-games-today.png` | Aprovado | Nenhuma P0–P2 |
| `2:786` | Hollow Knight | 1440×900 | `/tmp/shots/final-game-hollow-knight.png` | Aprovado | `white-space: pre` corrigido no `PageHeader` |
| `2:3979` | Celeste | 1440×900 | `/tmp/shots/final-game-celeste.png` | Aprovado | Nenhuma P0–P2 |
| `2:4110` | Zelda: Ocarina of Time | 1440×900 | `/tmp/shots/final-game-zelda.png` | Aprovado | Nenhuma P0–P2 |
| `2:4241` | Stardew Valley | 1440×900 | `/tmp/shots/final-game-stardew.png` | Aprovado | Nenhuma P0–P2 |
| `2:312` | Conflitos | 1440×900 | `/tmp/shots/final-conflicts.png` | Aprovado | Nenhuma P0–P2 |
| `2:2125` | Conflitos · Restauração bloqueada | 1440×900 | `/tmp/shots/final-conflicts-restore-blocked.png` | Aprovado | P3: copy literal `"Ver restauração bloqueada"` preservado |
| `2:391` | PC e sincronização | 1440×900 | `/tmp/shots/final-pc-sync.png` | Aprovado | Nenhuma P0–P2 |
| `2:470` | Steam e SRM | 1440×900 | `/tmp/shots/final-steam-srm.png` | Aprovado | Nenhuma P0–P2 |
| `2:2270` | Steam e SRM · SRM fechado | 1440×900 | `/tmp/shots/final-steam-srm-closed.png` | Aprovado | Nenhuma P0–P2 |
| `2:549` | Outras integrações | 1440×900 | `/tmp/shots/final-integrations.png` | Aprovado | Nota: `○ Desligado` em WebDAV segue cor do Figma (`tone="success"`); revisar no design se deve ser neutro |
| `2:628` | Armazenamento e tarefas | 1440×900 | `/tmp/shots/final-storage-v2.png` | Aprovado | Barra de progresso ajustada de `384px` fixo para `64%` (`aria-valuenow={64}`) |
| `2:707` | Configurações e segurança | 1440×900 | `/tmp/shots/final-settings.png` | Aprovado | Nenhuma P0–P2 |
| `2:2478` | Configurações · Somente leitura | 1440×900 | `/tmp/shots/final-settings-read-only.png` | Aprovado | Topbar `Rafa Lima  ·  Somente leitura` integrada |

## Redimensionamento desktop (1100×700 e 1680×1050)

- Capturados e verificados sem erros de console: `/games`, `/games/table`, `/conflicts`, `/settings` em `1100×700` e `1680×1050` (`/tmp/shots/resize-1100-*.png`, `/tmp/shots/resize-1680-*.png`).
- **Correção aplicada**: em `1100×700` compacto (`224px`), `"Configurações e segurança"` encostava na borda direita do item ativo; resolvido com `min-width: 0; overflow: hidden; text-overflow: ellipsis;` e `gap: 8px; padding: 10px 8px; font-size: 11px;` em `Sidebar.module.css` — revalidado em `/tmp/shots/resize-1100-settings-fixed.png`.

## Diálogos representativos validados visualmente (42/42 registrados e testados via Vitest)

- Ação: `2:2810` (`/tmp/shots/dialog-2-2810.png` dark, `/tmp/shots/dialog-2-2810-light.png` light), `2:2907` (`/tmp/shots/dialog-2-2907.png` — corrigidos eyebrow `accent` e foco do input).
- Feedback/filtros: `2:3155` (sucesso), `2:3183` (erro), `2:3199` (aviso), `2:3239` (restrito `⛨`), `2:3289` (filtro plataforma), `2:3313` (busca), `2:3323` (detalhe slot Celeste). Todos aprovados sem divergências P0–P2.

## Validação real Tauri 2 / WebKitGTK (Linux)

- Binário: `/home/dannielmamede/memcard/desktop/src-tauri/target/debug/memcard-desktop`
- Captura compositor Wayland (`grim`): `/tmp/shots/tauri-linux-window.png`
- Status: **Aprovado** — renderização nativa WebKitGTK em Linux coincide com Chromium/Figma, 0 erros em runtime.
