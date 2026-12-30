# Plano — Melhoria do MemCard Desktop v3 (Apple HIG)

> **Status:** Portão 1 aprovado · Portão 2 (Figma) concluído e aprovado · **Portão 3 (Implementação) concluído e validado.**
>
> **Validação final:**
> - **Vitest:** 30/30 arquivos passaram (233/233 testes)
> - **Build frontend (`tsc --noEmit && vite build`):** OK (0 erros)
> - **Cargo (`cargo test`):** 196/196 testes passaram (175 lib + 17 `backend_integration` + 4 `storage_libraries_integration`; 1 E2E Django ignorado)
> - **AppImage publicado:** `/home/dannielmamede/memcard/appimage/MemCard Desktop_0.1.0_amd64.AppImage` (140.88 MiB)
>
> **Nota sobre a URL original:** o nó `49-30` informado na URL inicial não existia mais no arquivo [`Memcard-Design`](https://www.figma.com/design/GH2eiwTa44dfWUQpGHKZR1/Memcard-Design) (`GH2eiwTa44dfWUQpGHKZR1`). Por isso, criamos uma nova página dedicada (`194:2` — `Desktop v3 · Apple HIG`) mantendo a convenção visual de [`Visão Geral v2 · Apple HIG`](https://www.figma.com/design/GH2eiwTa44dfWUQpGHKZR1/Memcard-Design?node-id=184-5) (`184:5`).

---

## 1. Design review Apple HIG (estado atual do código)

- **Plataforma e framework:** App desktop Linux construído com **Tauri + React + Rust** (`1440×900` padrão, mínimo `1100×700` em [tauri.conf.json](file:///home/dannielmamede/memcard/desktop/src-tauri/tauri.conf.json#L13-L19)).
- **Tese do produto:** *Um gerenciador de saves calmo e confiável onde a interface silencia quando tudo está em dia e só pede atenção quando existe decisão real.*
- **Elemento assinatura:** o uso contido do **Electric Lime (`#b9f478`)** como único ponto de ação primária sobre superfícies *Obsidian* silenciosas — já consolidado na [OverviewPage.tsx](file:///home/dannielmamede/memcard/desktop/src/features/overview/OverviewPage.tsx) v2, agora estendido para todo o app.
- **Avaliação geral antes da v3:** **Needs work** (Visão Geral v2 em nível *Good/Excellent*; demais 6 telas com densidade excessiva, múltiplos CTAs primários, ausência de fluxo de desinstalação e lacunas globais de acessibilidade).

### Achados críticos (Critical)

1. **Campos manuais de WebDAV sem rótulo visível nem nome acessível**
   - Em [IntegrationsPage.tsx](file:///home/dannielmamede/memcard/desktop/src/features/integrations/IntegrationsPage.tsx#L297-L315), os 3 `<input>` (`davUrl`, `davUser`, `davPass`) dependem apenas de `placeholder`, sem `<label>` nem `aria-label`.
   - *Referência:* `writing.md › Best practices` (*"label all fields clearly, and use hint or placeholder text so people know how to format the information"*) e `accessibility.md › Vision`.
   - *Correção:* rótulos visíveis acima de cada campo (`Endereço WebDAV`, `Usuário`, `Senha`) com `htmlFor`, mantendo `placeholder` apenas como exemplo de formato.
2. **Tipografia rígida em `px`, textos em `10px` e ausência de escala de texto**
   - CSS global em `px` fixo ([globals.css](file:///home/dannielmamede/memcard/desktop/src/styles/globals.css#L18)) e 6 ocorrências de `10px` (`Topbar`, `DialogHost`, `AddGameSheet`, `ManualSaveUploadDialog`, `GameCover`, `SwitchSyncPage`).
   - *Referência:* `accessibility.md › Vision` (*"Support larger text sizes"*, piso desktop `10 pt`, padrão `13 pt`) e `cross-platform.md` (uso de `rem` em Tauri/Electron).
   - *Correção:* migrar para tokens em `rem` com piso efetivo de `11px` (`0.6875rem`) e controle de escala (`Padrão 100%` / `Médio 112%` / `Grande 125%` — *sugestão da skill*).
3. **`backdrop-filter: blur(...)` sem fallback para transparência reduzida**
   - 7 modais/sheets (`ConfirmDialog`, `DialogHost`, `AddGameSheet`, `ManualSaveUploadDialog`, `PrefixAssignSheet`, `PrefixRemoveDialog`, `StoragePage`) aplicam `blur(4px|8px)` sem `@media (prefers-reduced-transparency: reduce)`.
   - *Referência:* `dark-mode.md › Best practices` e `accessibility.md`.
   - *Correção:* fallback sólido de alto contraste com `backdrop-filter: none` quando transparência reduzida estiver ativa.

### Melhorias prioritárias (High / Medium)

- **[High] Bordas de controles abaixo de 3:1 e texto secundário no limite no claro:** `--border-default` mede **1.28:1** no escuro e **1.36:1** no claro (*computado*). Novo token `--border-control` (`#606879` escuro = **3.15:1**; `#858e9f` claro = **3.30:1**) e ajuste de `--text-muted-soft` claro de `#666d7d` para `#596070` (**6.30:1** em `#ffffff`, **5.52:1** em `#eef0f4`).
  - *Referência:* `color.md › Best practices`.
- **[High] Múltiplos botões `tone="accent"` simultâneos e papel primário em ação de substituição/destrutiva:** em [ConflictsPage.tsx](file:///home/dannielmamede/memcard/desktop/src/features/conflicts/ConflictsPage.tsx#L266), cada item da lista recebe `tone="accent"`; na confirmação de `CONFIRMAR` em [GameDetailPage.tsx](file:///home/dannielmamede/memcard/desktop/src/features/games/GameDetailPage.tsx#L1943) também. Máximo de **1 CTA Electric Lime por tela** e `tone="danger"` para ações destrutivas.
  - *Referência:* `buttons.md › Style` e `buttons.md › Role`.
- **[High] Sobrecarga cognitiva em `GameDetailPage` (2.066 linhas) e `PcSyncPage` (1.179 linhas):** refatorar `GameDetailPage` em 3 abas segmentadas (*Saves e histórico*, *Este PC e compatibilidade*, *Opções*) e `PcSyncPage` com bloco unificado de prontidão no topo.
  - *Referência:* `layout.md › Visual hierarchy` (*progressive disclosure*).
- **[High] Ausência de fluxo para desinstalar / limpar jogos removidos de `pc-games/`:** hoje apagar uma pasta em `MemCardLibrary/pc-games/` deixa o atalho em `shortcuts.vdf`, mantém o `.desktop` (limpeza depende do `shortcuts.vdf` em [srm.rs](file:///home/dannielmamede/memcard/desktop/src-tauri/src/infrastructure/local/srm.rs#L817)), mantém o prefixo Proton e mantém a entrada em `config.json`. Novo fluxo reutilizando `remove_shortcut_from_vdf` ([vdf.rs](file:///home/dannielmamede/memcard/desktop/src-tauri/src/infrastructure/local/vdf.rs#L616)) e `clean_orphan_desktop_launchers` ([srm.rs](file:///home/dannielmamede/memcard/desktop/src-tauri/src/infrastructure/local/srm.rs#L817)), preservando saves no servidor.
  - *Referência:* `feedback.md › Best practices` e `design-principles.md › Agency`.
- **[Medium] Consistência pós-Visão Geral v2:** promover atualização silenciosa + `F5` para [AppShell.tsx](file:///home/dannielmamede/memcard/desktop/src/layouts/AppShell.tsx), remover botões `Atualizar` redundantes e unificar `formatCleanBytes` em [formatters.ts](file:///home/dannielmamede/memcard/desktop/src/services/formatters.ts).
  - *Referência:* `design-principles.md › Familiarity`.
- **[Medium] Copy PT-BR e remoção de acessórios:** remover eyebrows redundantes em caixa alta (`BIBLIOTECA / JOGOS`, `SISTEMA`, `SINCRONIZAÇÃO`), padronizar *Switch* / *Recompilados* / *Lista* / *Grade* e mover `SHA-256` e caminhos brutos para `Detalhes técnicos` recolhido.
  - *Referência:* `writing.md › Best practices` e `pt-br-copy.md` (*rótulos PT-BR são sugestões da skill*).
- **[Medium] Atalhos de teclado e menu de contexto:** `Ctrl+1..7` para seções, `Ctrl+,` para Configurações, `Ctrl+\` para recolher Sidebar e menu de contexto nos cards/linhas de `GamesPage` (com acesso equivalente via `⋯`).
  - *Referência:* `designing-for-macos.md › Best practices` e `cross-platform.md`.

### O que funciona bem (preservar)

- [OverviewPage.tsx](file:///home/dannielmamede/memcard/desktop/src/features/overview/OverviewPage.tsx) v2: largura contida `980px`, bloco único de prontidão, check discreto em [SyncOriginBadge.tsx](file:///home/dannielmamede/memcard/desktop/src/features/games/components/SyncOriginBadge.tsx) e auto-refresh sem flicker.
- Contraste AAA no texto principal (`16.13:1` escuro / `18.58:1` claro).
- Sidebar retrátil com 7 destinos em 3 grupos e busca rápida `Ctrl+K`.
- Suporte a `prefers-reduced-motion` e tema seguindo o sistema por padrão.

---

## 2. Sistema de Tokens v3 e Contraste WCAG AA

| Token | Escuro | Contraste | Claro | Contraste | Fonte |
| --- | --- | --- | --- | --- | --- |
| `--surface-window` / `--surface-panel` | `#0b0c0e` / `#17191d` | — | `#f6f7f9` / `#ffffff` | — | Existente |
| `--text-primary` sobre panel | `#f4f5f7` | **16.13:1** (AAA) | `#111318` | **18.58:1** (AAA) | Computado |
| `--text-secondary` sobre panel | `#a9adb7` | **7.83:1** (AAA) | `#525866` | **7.13:1** (AAA) | Computado |
| `--text-muted-soft` sobre panel / elevated | `#8e93a0` | **5.73:1 / 5.56:1** | **`#596070`** *(novo)* | **6.30:1 / 5.52:1** | Computado |
| **`--border-control`** sobre panel *(novo)* | **`#606879`** | **3.15:1** (UI AA) | **`#858e9f`** | **3.30:1** (UI AA) | Computado |
| `--border-control` (`prefers-contrast: more`) | **`#788194`** | **4.50:1** | **`#525866`** | **7.13:1** | Computado |
| `--surface-accent` / `--text-on-accent` | `#b9f478` / `#182810` | **12.06:1** (AAA) | `#b9f478` / `#182810` | **12.06:1** (AAA) | Computado |
| `--status-danger` / `--surface-error` | `#ff718d` / `#2e2228` | **5.81:1** (AA) | `#b31e3f` / `#fdecef` | **5.80:1** (AA) | Computado |
| Escala tipográfica (`rem`) | `--text-xs: 0.6875rem` (11px), `--text-sm: 0.8125rem` (13px), `--text-md: 0.875rem` (14px), `--text-lg: 1.125rem` (18px), `--text-xl: 1.5rem` (24px) | — | Idêntica | — | Sugestão da skill |

---

## 3. Wireframes de Referência

### Regular (`1440×900`) — Detalhe do Jogo (3 abas)
```text
← Jogos                                                          [ ⋯ ]
┌──────────────────────────────────────────────────────────────────────┐
│ [Capa]  Hades II  [PC]  [★ Favorito]                                 │
│         ✓ Em dia · Save de hoje, 18:10 · 128 KB  [Sincronizar agora] │
└──────────────────────────────────────────────────────────────────────┘
[ Saves e histórico ]   [ Este PC e compatibilidade ]   [ Opções ]
┌─ Estado neste PC vs Servidor ────────────────────────────────────────┐
│ Este PC: hoje, 18:10 (igual ao servidor)             ✓ Sincronizado  │
└──────────────────────────────────────────────────────────────────────┘
┌─ Linha do tempo (12 versões)                       [Enviar save…]    │
│ ● Atual · Hoje, 18:10 · 128 KB · Este PC         [Baixar] [Fixar]    │
│ ○ Fixada · Ontem, 22:04 · 124 KB · Este PC       [Restaurar…] [Baix.]│
└──────────────────────────────────────────────────────────────────────┘
```

### Compacto (`1100×700`)
- Em **Detalhe do Jogo**, o botão primário quebra abaixo do subtítulo e os metadados da timeline empilham sem scroll horizontal.
- Em **Conflitos**, a fila lateral vira lista → detalhe com botão `← Voltar aos conflitos`.
- Em **Este PC**, o card de prontidão empilha o CTA abaixo do aviso quando a largura útil ficar `< 760px`.

---

## 4. Inventário de Frames no Figma (Portão 2 — Concluído)

- **Arquivo:** [Memcard-Design](https://www.figma.com/design/GH2eiwTa44dfWUQpGHKZR1/Memcard-Design) (`GH2eiwTa44dfWUQpGHKZR1`)
- **Página:** [`Desktop v3 · Apple HIG`](https://www.figma.com/design/GH2eiwTa44dfWUQpGHKZR1/Memcard-Design?node-id=194-2) (`node-id: 194:2`)
- **Componentes locais (27 componentes):** [`Componentes · Desktop v3 (Apple HIG)`](https://www.figma.com/design/GH2eiwTa44dfWUQpGHKZR1/Memcard-Design?node-id=194-3) (`194:3`) — Marca Escuro/Claro, Botão Primário Electric Lime, Botões Secundários com `--border-control`, Botões Destrutivos, Topbar `Conectado` neutro, Badges (`Synced Check`, `Pendente`, `Conflito`, `Pasta removida`) e Tags de Plataforma (`PC`, `Switch`, `Recompilados`, `SNES`, `GBA`).

| # | Tela | Modo Escuro (`y = 0`) | Modo Claro (`y = 1080`) |
| --- | --- | --- | --- |
| 01 | **Jogos — Catálogo e Menu de Contexto** | [01 · Jogos (Escuro)](https://www.figma.com/design/GH2eiwTa44dfWUQpGHKZR1/Memcard-Design?node-id=195-2) (`195:2`) | [01 · Jogos (Claro)](https://www.figma.com/design/GH2eiwTa44dfWUQpGHKZR1/Memcard-Design?node-id=197-131) (`197:131`) |
| 02 | **Detalhe do Jogo — 3 Abas Segmentadas** | [02 · Detalhe (Escuro)](https://www.figma.com/design/GH2eiwTa44dfWUQpGHKZR1/Memcard-Design?node-id=195-248) (`195:248`) | [02 · Detalhe (Claro)](https://www.figma.com/design/GH2eiwTa44dfWUQpGHKZR1/Memcard-Design?node-id=197-377) (`197:377`) |
| 03 | **Sheet · Desinstalar Jogo deste PC** | [03 · Desinstalar (Escuro)](https://www.figma.com/design/GH2eiwTa44dfWUQpGHKZR1/Memcard-Design?node-id=195-413) (`195:413`) | [03 · Desinstalar (Claro)](https://www.figma.com/design/GH2eiwTa44dfWUQpGHKZR1/Memcard-Design?node-id=197-542) (`197:542`) |
| 04 | **Conflitos — Split View de Decisão** | [04 · Conflitos (Escuro)](https://www.figma.com/design/GH2eiwTa44dfWUQpGHKZR1/Memcard-Design?node-id=196-80) (`196:80`) | [04 · Conflitos (Claro)](https://www.figma.com/design/GH2eiwTa44dfWUQpGHKZR1/Memcard-Design?node-id=198-209) (`198:209`) |
| 05 | **Este PC — Prontidão e Jogos Removidos** | [05 · Este PC (Escuro)](https://www.figma.com/design/GH2eiwTa44dfWUQpGHKZR1/Memcard-Design?node-id=196-225) (`196:225`) | [05 · Este PC (Claro)](https://www.figma.com/design/GH2eiwTa44dfWUQpGHKZR1/Memcard-Design?node-id=198-354) (`198:354`) |
| 06 | **Conexões & Configurações — Formulários e Escala** | [06 · Conexões e Escala (Escuro)](https://www.figma.com/design/GH2eiwTa44dfWUQpGHKZR1/Memcard-Design?node-id=196-357) (`196:357`) | [06 · Conexões e Escala (Claro)](https://www.figma.com/design/GH2eiwTa44dfWUQpGHKZR1/Memcard-Design?node-id=198-486) (`198:486`) |

### Verificação automática no Figma

- **Total de nós de texto:** `610`
- **Famílias usadas:** exclusivamente `Inter` e `JetBrains Mono` (`0` fontes inválidas)
- **Nós com `fontSize < 11px`:** `0`
- **Nós com `width <= 0`:** `0`
- **Frames editáveis:** `12` (`1440×900`), usando instâncias dos `27` componentes locais (sem screenshots achatados).
- **Correção visual aplicada após screenshot:** removidos preenchimentos brancos padrão herdados de `figma.createAutoLayout()` (`254` no escuro, `254` no claro, `13` na prateleira de componentes) e ajustado espaçamento do rodapé de decisão em `Conflitos` (`04`).

---

## 5. Roteiro de Implementação (Portão 3 — SOMENTE após aprovação explícita)

1. **Fase A — Fundações e Acessibilidade:**
   - Adicionar `--border-control` (dark/light/high-contrast) e ajustar `--text-muted-soft` (light) em [tokens.css](file:///home/dannielmamede/memcard/desktop/src/styles/tokens.css).
   - Migrar escala tipográfica para `rem` (eliminando `10px`), adicionar controle de escala de texto (`100% / 112% / 125%`) em Configurações e `@media (prefers-reduced-transparency: reduce)` nos 7 modais/sheets.
   - Adicionar `<label htmlFor>` visíveis nos 3 inputs WebDAV em [IntegrationsPage.tsx](file:///home/dannielmamede/memcard/desktop/src/features/integrations/IntegrationsPage.tsx#L297-L315).
   - Unificar `formatCleanBytes`, promover `F5` silencioso e registrar atalhos (`Ctrl+1..7`, `Ctrl+,`, `Ctrl+\`) em [AppShell.tsx](file:///home/dannielmamede/memcard/desktop/src/layouts/AppShell.tsx).
2. **Fase B — Jogos, Detalhe do Jogo e Desinstalação Segura:**
   - Refatorar [GameDetailPage.tsx](file:///home/dannielmamede/memcard/desktop/src/features/games/GameDetailPage.tsx) em 3 abas segmentadas (*Saves e histórico*, *Este PC e compatibilidade*, *Opções*).
   - Adicionar menu de contexto acessível em [GamesPage.tsx](file:///home/dannielmamede/memcard/desktop/src/features/games/GamesPage.tsx) (e botão `⋯`).
   - Implementar comando Tauri + Sheet `Desinstalar deste PC` reaproveitando `remove_shortcut_from_vdf` ([vdf.rs](file:///home/dannielmamede/memcard/desktop/src-tauri/src/infrastructure/local/vdf.rs#L616)) e `clean_orphan_desktop_launchers` ([srm.rs](file:///home/dannielmamede/memcard/desktop/src-tauri/src/infrastructure/local/srm.rs#L817)), preservando saves no servidor.
3. **Fase C — Conflitos e Este PC:**
   - Split view de [ConflictsPage.tsx](file:///home/dannielmamede/memcard/desktop/src/features/conflicts/ConflictsPage.tsx) sem CTAs Electric Lime repetidos e com `Detalhes técnicos` recolhido.
   - Bloco unificado de prontidão + seção condicional `Pastas removidas em pc-games/` em [PcSyncPage.tsx](file:///home/dannielmamede/memcard/desktop/src/features/pc-sync/PcSyncPage.tsx).
4. **Fase D — Polimento, Testes e AppImage:**
   - Revisar copy PT-BR, remover eyebrows repetitivos e botões `Atualizar` redundantes.
   - Rodar `npm test`, `npm run build`, `cargo test` e validar visualmente em `1440×900` e `1100×700` (escuro, claro, alto contraste, zoom 125%).
   - Gerar AppImage atualizado via `make appimage` (conforme regra do projeto em `AGENTS.md`).
