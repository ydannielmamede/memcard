# Plano do Sistema de Animações — MemCard ("Obsidian Alive")

Este documento define a linguagem de movimento, a arquitetura e as fases de implementação para deixar o **app Desktop** (`desktop/`) e o **Painel Web** (`panel/`) fluidos, responsivos e com sensação de sistema vivo — preservando a identidade visual **Obsidian + Electric Lime**, a performance em 60–120 FPS e a acessibilidade.

## 1. Princípios e Linguagem de Movimento

- **Estilo**: fluidez rápida e orgânica (estilo Linear/Apple) no uso diário, com momentos expressivos em aberturas de jogo, notificações e status ao vivo.
- **GPU-only**: animar apenas `transform`, `opacity`, `grid-template-rows` e `clip-path`. Evitar animar propriedades de layout custosas (`top`, `left`, `margin`, `width` em grandes containers).
- **Saídas mais rápidas que entradas**: recolhimentos e fechamentos são ~30% mais curtos que aberturas para nunca atrasar o usuário.
- **Zero dependências novas**:
  - **Desktop**: CSS Modules + hooks React leves (`motion.ts`, `Collapsible`, `Skeleton`).
  - **Painel Web**: CSS + vanilla JS leve (`panel/static/js/motion.js` usando Web Animations API).
- **Acessibilidade obrigatória**:
  - Respeita `@media (prefers-reduced-motion: reduce)` em ambos os lados.
  - Preferência manual **"Reduzir animações"** no Desktop (`UiPrefs` / `:root[data-reduced-motion="true"]`).

### Curvas compartilhadas

| Token | Curva | Uso |
| --- | --- | --- |
| `--ease-spring` | `cubic-bezier(0.34, 1.38, 0.64, 1)` | Micro-elástico: toggles, ícones, badges, toasts |
| `--ease-out-expo` | `cubic-bezier(0.16, 1, 0.3, 1)` | Premium e suave: modais, sheets, drawers, hero de jogo |
| `--ease-smooth` | `cubic-bezier(0.22, 1, 0.36, 1)` | Transições gerais de layout e expandir/recolher |
| `--ease-exit` | `cubic-bezier(0.4, 0, 1, 1)` | Saídas rápidas de overlays, toasts e menus |

### Escala de durações

| Token | Duração | Uso |
| --- | --- | --- |
| `--dur-instant` | `90ms` | Clique / feedback tátil (`active`) |
| `--dur-fast` | `150ms` | Hover, saída de menus/toasts, micro-feedback |
| `--dur-normal` | `240ms` | Toasts, acordeões, menus, troca de rota |
| `--dur-slow` | `360ms` | Modais, sheets, drawers |
| `--dur-dramatic` | `500ms` | Abertura cinematográfica do hero de jogo |

## 2. Fases de Implementação

### Fase 0 — Documentação do Plano
- Registro deste plano em `docs/motion-system-plan.md`.

### Fase 1 — Fundação
- **Desktop**:
  - Tokens de movimento e brilhos semânticos em `desktop/src/styles/tokens.css`.
  - Suporte a `:root[data-reduced-motion="true"]`, transição suave de tema e keyframes globais em `desktop/src/styles/globals.css`.
  - Utilitário `desktop/src/styles/motion.ts` (`prefersReducedMotion`, `shouldAnimateExit`, `usePresence`).
  - Primitivos `Collapsible` e `Skeleton` (`GameCardSkeletonGrid`).
  - Preferência manual `reducedMotion` em `UiPrefs` com toggle em Configurações e crossfade suave ao alternar tema.
- **Painel Web**:
  - Tokens de movimento e regra completa `@media (prefers-reduced-motion: reduce)` em `panel/static/css/app.css`.
  - Script base `panel/static/js/motion.js` carregado em `panel/templates/base.html`.

### Fase 2 — Expandir/Recolher, Notificações, Avisos e Modais/Sheets
- **Expandir e recolher**:
  - `AdvancedDetails` no Desktop com `grid-template-rows: 0fr → 1fr`, opacidade e chevron com mola; `Collapsible` em `PendingSteamQueueCard` e grupos de `StoragePage`.
  - Aprimoramento automático de `<details>` no Painel Web via `motion.js` (exceto `.action-menu`, que recebe animação própria de popover), além de transição suave em `#filters-drawer`, `#games-bulk-bar`, `#manage-panel` e `#cover-picker-panel`.
- **Notificações (Toasts vivos)**:
  - Entrada com `--ease-spring`, barra de vida fina na base com pause ao passar o mouse, micro-animação do ícone por tom e saída fluida no Desktop (`Toast.tsx`) e no Painel Web (`window.MemCardToast`).
- **Avisos na tela**:
  - `Callout` com saída animada; `DataStateBanner`, `AttentionBanner` e `DetectedGamesBanner` com destaque luminoso sutil na entrada.
  - `.messages .alert` e `#pwa-update-banner` animados no Painel Web.
- **Modais, Sheets e Menus Flutuantes**:
  - Animação de entrada **e saída** com `usePresence` em `DialogHost`, `ConfirmDialog`, `ActionMenu` (com `transform-origin` dinâmico), popover da `Topbar`, `HeroMoreMenu`, `AddGameSheet`, `PrefixAssignSheet`, `PrefixRemoveDialog`, `ManualSaveUploadDialog` e `AddLibraryDialog`.
  - Saída animada em `#quick-search-backdrop` e modais do Painel Web.

### Fase 3 — Experiência "Abrir um Jogo"
- **Catálogo → Detalhe do jogo (Hero Morph + Cinema Reveal)**:
  - `viewTransition` nos links de jogos no Desktop (React Router 7) e `@view-transition { navigation: auto; }` + `view-transition-name: game-cover-{{ game.pk }}` no Painel Web.
  - Banner do jogo com zoom-out cinematográfico suave e entrada em cascata de capa, título, badges, ações e `VersionTimeline`.
- **Ao abrir o jogo de verdade (`--wrap`)**:
  - Pílula **Jogando agora** (`LiveGamePill`) na `Topbar` do Desktop conectada ao `pcAgent.activeGame` / `recentEvents` (estados: sincronizando pré-abertura, jogando agora com pulso verde-lima, enviando save e flash de concluído).
  - Destaque pulsante no card do jogo em execução no catálogo e na atividade recente.

### Fase 4 — Vida Ambiente e Micro-interações Globais
- **Desktop**:
  - Transição de rota suave em `AppShell`.
  - Indicador lateral ativo e micro-interações na `Sidebar`.
  - Indicador deslizante no `SegmentedControl`.
  - `ToggleSwitch` elástico com squash/stretch, pulsos sutis em `Tag`, entrada/saída suave na `ActivityProgressBar`, elevação/seta deslizante em `MetricCard`, hover refinado/stagger/skeletons em `GameCard`/`GamesPage` e ícone girando no refresh de `OverviewPage`.
- **Painel Web**:
  - Pulsos em `.status-dot.online`, `.nav-conflict-count` e `.game-status-dot.is-conflict`.
  - Indicador lateral em `.nav-link.active`, elevação/zoom/stagger em `.game-card`, animação elástica em `.fav-star-btn`, micro-interações em `.stat-card`/`.filter-pill`/`.tabs`, fade em `#top-activity-bar` e `.mc-skeleton`.

### Fase 5 — Futuro / Opcional
- **Mini-OSD flutuante de sistema** ao abrir/fechar um jogo via Steam ou atalho `.desktop` (janela Tauri transparente, *always-on-top*, sem roubar foco).

## 3. Verificação e Entrega
- Testes unitários e typecheck no Desktop (`npm run typecheck`, `npm run test`, `npm run build`).
- Testes e lint no Painel Web (`uv run --locked python manage.py test saves`, `make lint`).
- Um commit por fase.
- Geração do AppImage atualizado (`make appimage`) ao concluir as alterações em `desktop/`.
