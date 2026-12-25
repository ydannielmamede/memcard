# Validação — Redesign Obsidian + Electric Lime (`GH2eiwTa44dfWUQpGHKZR1`)

Data: **2026-12-25**

## Validação visual (Playwright Firefox `162.0.1` / `firefox-1589`)

### App Desktop (`desktop/`)
Script atualizado ([shot.mjs](file:///home/dannielmamede/memcard/desktop/scripts/shot.mjs)) com suporte a `--browser <firefox|chromium|webkit>` (padrão `firefox` via `PLAYWRIGHT_BROWSER` ou flag CLI).

- **Escopo capturado:**
  - `1440×900` dark (12 telas): Visão geral, Conectar, Jogos (grade e tabela), Detalhe do jogo, Conflitos, Jogos no PC, Steam/SRM, Conexões, Armazenamento, Configurações (Geral e Administração).
  - `1440×900` light (3 telas): Visão geral, Jogos, Configurações.
  - `1100×700` compact (2 telas): Visão geral, Jogos.
- **Console errors:** 0.
- **Correções visuais aplicadas e re-inspecionadas:**
  - `ConnectPage.module.css`: adicionadas classes `.sampleStates` e `.warningPill` (eliminou pills concatenados `Token inválidoIncompatívelSem HTTPS`).
  - `VersionTimeline.module.css`: adicionado `overflow-wrap: anywhere; word-break: break-all;` em `.hash` e `flex-shrink: 0;` em `.pill` (SHA-256 não invade mais o badge `✓ Integridade verificada`).
  - `GamesToolbar.module.css`: removida borda/padding/sombra interna redundante em `.searchInput` (busca sem borda dupla).
  - `tokens.css` + `Sidebar.module.css`: criado token `--surface-nav-active` (`#17191d` dark / `#eef0f4` light) para destacar o item ativo no tema claro.
  - `IntegrationsPage.tsx`: removida duplicidade de ponto em badge mock e aplicado `tone="neutral"` para `Desligado`.
  - Ícones atualizados para Electric Lime (`#b9f478` / `#182810`): `desktop/public/favicon.svg`, `desktop/src-tauri/icons/icon.png` (512×512).

### Painel Web Django (`panel/`)
Validado contra banco efêmero isolado (`/tmp/memcard-shot-db.sqlite3`, removido após a captura; bancos reais intactos).

- **Escopo capturado:**
  - `1440×900` dark: `/login/`, `/` (grade), `/?view=list` (lista), `/games/1/`, `/conflicts/`, `/conflicts/1/`, `/connect/`, `/settings/`, `/activity/`.
  - `390×844` mobile: `/` (grade 2 colunas, sem overflow horizontal).
- **Status HTTP:** todas as rotas retornaram `200` na re-captura.
- **Correções aplicadas e re-inspecionadas:**
  - **Bug P0 (HTTP 500 em `/settings/`):** `panel/saves/views_legacy.py` referenciava `settings.SAVES_DIR` em vez de `settings.SAVES_ROOT`. Corrigido e confirmado `200 /settings/`.
  - `panel/templates/saves/activity.html`: aplicado filtro `|display_platform` em `"Por Plataforma"` (`Recompilados` em vez de `Nintendo Switch`).
  - `panel/static/css/app.css`:
    - `.alert:not(:has(> .alert-icon)) { display: block; line-height: 1.55; }` (eliminou quebra de `<strong>` em colunas nos banners de aviso em `/conflicts/1/` e `/connect/`).
    - Ocultado `.sidebar-close-btn` (`×`) em `@media (min-width: 901px)`.
    - Removida borda e `box-shadow` inset redundante de `.sidebar .nav-link.active`.
  - Ícones atualizados para Electric Lime: `panel/static/icons/icon.svg`, `icon-192.png`, `icon-512.png`.

## Verificações automatizadas

### App Desktop (`desktop/`)
- `npm run typecheck` (`tsc --noEmit`): **PASS** (0 erros).
- `npm test` (`vitest run`): **PASS** (**21/21 arquivos, 183/183 testes**).
- `npm run build` (`vite build`): **PASS**.
- `cargo test --quiet` (`desktop/src-tauri`): **PASS** (104 unitários + 14 integração + 4 doc/smoke; 1 E2E ignorado por exigir servidor ao vivo).

### Painel Web (`panel/`)
- `uv run --locked --project panel ruff check --config ruff.toml panel/saves/context_processors.py panel/saves/views_legacy.py`: **PASS**.
- `manage.py makemigrations --check --dry-run`: **PASS** (nenhuma migração pendente).
- `manage.py check`: **PASS** (0 problemas).
- `manage.py test saves.tests_resilience saves.tests_device_pairing saves.tests_api_v1_writes saves.tests_backup_hub saves.tests.WebViewsTests`: **46/47 PASS**.
  - Única falha pré-existente (inalterada por este redesign): `saves.tests.WebViewsTests.test_srm_desktop_script_download_and_shortcut_sync` (`rungameid/2147483649` vs `9223372041183297536`).
