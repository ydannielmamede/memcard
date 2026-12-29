# Plano — Melhoria da Visão Geral v2 (Apple HIG)

> **Status:** Portão 1 aprovado · Portão 2 aprovado · **Fase 2 implementada e validada** (`npm test`, `npm run build`, `cargo test`, Python tests e AppImage).

---

## 1. Tese de design

- **Produto e público:** MemCard Desktop (Tauri + React + Rust), usado por jogadores sincronizando saves entre este PC (Windows/Proton via Ludusavi), Nintendo Switch, Recompilados e emuladores (RetroArch).
- **Trabalho único da tela** (`design-principles.md › Purpose`): responder em 1 segundo à pergunta *"meus saves estão em dia ou preciso fazer algo?"*.
- **Elemento assinatura** (*Craft*): um **bloco unificado de prontidão no topo** em largura contida (`max-width: 980px`), onde a cor de marca (*Electric Lime* `#b9f478`) é gasta em **um único lugar** — o CTA primário `Sincronizar agora` (ou ação prioritária contextual) — mantendo todo o entorno calmo e escaneável (`color.md › Liquid Glass color`, `buttons.md › Style`).
- **Contenção de cor** (`color.md › Best practices`, `feedback.md › Best practices`): verde só para o estado saudável único no topo (ou check discreto sem pill); alertas e pills coloridos reservados exclusivamente ao que exige ação.
- **Voz e copy PT-BR** (`writing.md › Best practices`, `pt-br-copy.md` — rótulos em português marcados como *sugestão da skill*): *sentence case*, verbos de ação nos botões, reticências (`…`) apenas quando o botão abre outro fluxo (`buttons.md › Push buttons`), zero jargão técnico na superfície principal.

---

## 2. Decisões fechadas (Q1–Q16 + cache SHA-256)

| ID | Tema | Decisão aprovada |
| --- | --- | --- |
| **Q1** | Escopo | Focar na **Visão geral** (`OverviewPage`) e nos ajustes transversais diretamente expostos por ela (`SyncOriginBadge`, classificação Switch/Recompilados, formatação PT-BR, Topbar `Conectado` neutro, auto-atualização), confirmando zero regressão nas demais telas (`GamesPage`, `GameDetailPage` etc.). |
| **Q2** | Estrutura da tela | Coluna única contida (`max-width: 980px`). Bloco unificado de prontidão no topo; seção condicional **`Precisa de atenção`** logo abaixo (visível apenas quando houver conflito, pendência ou jogo sem verificação neste PC); erros do agente expostos diretamente no topo (nunca só no diagnóstico recolhido); acesso a `Versões guardadas` preservado na faixa discreta; remoção do card separado `Sincronização local` e do card redundante `Jogos`. |
| **Q3** | Verdade do status | O status do topo avalia **todos os jogos monitorados neste PC** (via `/api/v1/games/index/` + `games_local_sync_statuses`), não apenas os 6 exibidos. `server_only` (`Só no servidor`) **não** conta como pendência. Usar **`"1 jogo sem verificação neste PC"`** em vez de `"Quase tudo em dia"`. |
| **Q4** | Switch vs Recompilados | Remover conversão automática `"Nintendo Switch"`/`"Switch"` → `"Recompilados"` no Desktop (`platformLabels.ts`) e no Painel Web (`saves_extras.py`). Exibir **`"Switch"`** (curto como `GBA` e `SNES`). |
| **Q5** | Remoção de `Atualizar` e auto-refresh | Remover o botão `Atualizar` da Visão geral. Atualização automática **somente de consulta de status** (nunca dispara sincronização), silenciosa (sem piscar a tela nem mover linhas), pausada com janela oculta (`document.visibilityState === "hidden"`), com debounce no foco, reativa a eventos do agente, ciclo de **60 s** e **`F5`** funcionando (reconsulta silenciosa sem recarregar a WebView). |
| **Q6** | Prototipação no Figma | Criar nova página **`Visão Geral v2 · Apple HIG`** em `Memcard-Design` (`GH2eiwTa44dfWUQpGHKZR1`) em **Modo Escuro e Modo Claro** (tema claro já existe em `tokens.css` e `UiPrefs.tsx`), cobrindo os 6 estados: *Em dia*, *Sem verificação neste PC*, *Conflito e pendência*, *Sincronizando*, *Offline e erro do agente*, e *Primeiro uso sem jogos*. |
| **Q7** | Topbar `Conectado` | Manter `"Conectado ▾"` em **cinza neutro** com aparência claramente clicável (popover preservado); cor de alerta na Topbar apenas em `offline`, `expired`, `revoked` ou `keyring_locked`. O bloco do topo não repete a conexão e, quando offline/cache, **nunca afirma que está tudo em dia** com base em dados antigos. |
| **Q8** | Ação inline em `unverified` | Usar **`"Configurar pasta…"`** (com reticências) **apenas** quando a causa for pasta não encontrada ou ilegível. Com causa desconhecida/`agent_only`, usar **`"Ver detalhes"`**. |
| **Q9** | `Versões guardadas` e `Armazenamento` | Faixa discreta abaixo de `Atividade recente`: `Versões guardadas` exibido **apenas como número, sem link** (pois `/games` não possui visão específica de versões e duplicaria `"Ver catálogo"`), ao lado de `Armazenamento` com link para `/storage`. |
| **Q10** | Horário do topo | `lastModified` do servidor nas linhas **não entra** no cálculo do horário do topo. Exibir **`"Verificado às HH:MM"`** com o horário real em que a checagem rodou; se as fontes forem checadas em momentos diferentes, vale o **mais antigo**. |
| **Q11** | Regra de rótulo e filtro `Recompilados` | Exibir `"Recompilados"` somente quando `platform === "Recompilados"` ou quando cruzar com `switchAgent.games` (`source === "recomp"`) por **ID estável** (`jksvFolder` extraído de `latestRelativePath` `jksv/<jksv_folder>/...`, nunca por nome exibido). O filtro `"Recompilados"` em `GamesPage` segue exatamente a mesma regra do rótulo, sem alterar `isRecompPlatform()` para outros usos. **Limitação conhecida:** o Painel Web continuará exibindo ports recompilados como `"Switch"` até existir marcação própria no servidor. Incluir testes para Switch, Recompilados e filtro de `GamesPage`. |
| **Q12** | `SyncOriginBadge` discreto | No estado `synced`, exibir **check discreto** (sem fundo/borda de pill verde) tanto na Visão geral quanto em `Jogos`, mantendo nome acessível (`aria-label="Sincronizado"` / texto SR) e tooltip `"Sincronizado"` ao passar o mouse. |
| **Q13** | Deduplicação e densidade | Manter título **`"Atividade recente"`** (pois também inclui `Só no servidor`). Remover duplicados já exibidos em `"Precisa de atenção"` e completar `"Atividade recente"` até **6 jogos**. Quando `"Precisa de atenção"` tiver muitos itens, recolher o excedente em **`"Mostrar mais (N)"`**. Linhas compactas (`32×48 px` de capa, ~56–60 px de altura). |
| **Q14** | Causa raiz do `unverified` (*Vampire Survivors*) | Confirmado no código: `pc-save-sync.py` grava `last_synced_hash`/`last_synced_at` sem gravar as pastas resolvidas pelo Ludusavi em `state.json`, fazendo `save_comparison.rs:895` cair em `Unverified` (`agent_only`). Correção: (1) `pc-save-sync.py` persiste pastas/arquivos resolvidos pelo Ludusavi em campos dedicados de `state.json` **mesmo quando `action == "up_to_date"`**, sem sobrescrever `save_dirs` manuais e tratando bem se a pasta sumir depois; (2) alinhar critério/hash em `save_comparison.rs` (ignorando temporários/logs/backups) para não trocar falso `unverified` por falso `local_ahead` ou conflito. |
| **Q15** | Origem nas linhas | Formato **`"Save de hoje, 01:44 · 128 KB"`** (sem `.0` em KB), acrescentando origem apenas quando `latestDevice` indicar outro dispositivo: normalização *case-insensitive* (`switch`/`nintendo switch`/`jksv` → `"do Switch"`, `android` → `"do Android"`), comparando também com o **`localDeviceName` configurado deste PC** (não apenas `"pc"` literal) para não ocultar saves vindos de outro computador. |
| **Q16** | Portões de aprovação e reaproveitamento visual | Plano → Figma (`Memcard-Design`, reaproveitando tokens e padrões existentes) → aprovação explícita das telas → Código + testes + AppImage. |
| **Perf** | Cache SHA-256 no polling de 60 s | Como todos os jogos monitorados serão checados a cada 60 s, garantir/testar que `retroarch.rs` (`HASH_CACHE`) só recalcula SHA-256 para arquivos cujo **tamanho ou data de modificação (`mtime`)** mudou. |

---

## 3. Auditoria Apple HIG, Tokens e Contraste

- **Plataforma e framework:** App desktop Tauri + React (`1440×900` padrão, `1100×700` compacto).
- **Paleta:** *Obsidian + Electric Lime* ([tokens.css](file:///home/dannielmamede/memcard/desktop/src/styles/tokens.css)).

### Contraste WCAG AA (computado a partir dos hex reais de `tokens.css`)

| Papel | Modo Escuro | Contraste | Modo Claro | Contraste | Piso HIG |
| --- | --- | --- | --- | --- | --- |
| Texto primário sobre painel | `#f4f5f7` em `#17191d` | **16,13:1** (AAA) | `#111318` em `#ffffff` | **18,58:1** (AAA) | ≥ 4,5:1 (`accessibility.md › Vision`) |
| Texto secundário sobre painel | `#a9adb7` em `#17191d` | **7,83:1** (AAA) | `#525866` em `#ffffff` | **7,13:1** (AAA) | ≥ 4,5:1 |
| Texto auxiliar / horário | `#8e93a0` em `#17191d` | **5,73:1** (AA) | `#666d7d` em `#ffffff` | **5,19:1** (AA) | ≥ 4,5:1 |
| CTA primário (`Sincronizar agora`) | `#182810` em `#b9f478` | **12,06:1** (AAA) | `#182810` em `#b9f478` | **12,06:1** (AAA) | ≥ 4,5:1 |
| Check discreto (`Sincronizado`) | `#88e7a9` em `#17191d` | **11,77:1** (AAA) | `#0b663f` em `#ffffff` | **7,03:1** (AAA) | ≥ 4,5:1 |
| Atenção / pendência | `#f1c47d` em `#2b2317` | **9,54:1** (AAA) | `#8a5a00` em `#fef6e7` | **5,52:1** (AA) | ≥ 4,5:1 |
| Conflito / erro do agente | `#ff718d` em `#17191d` | **6,70:1** (AA) | `#b31e3f` em `#fdecef` | **5,80:1** (AA) | ≥ 4,5:1 |
| Topbar `Conectado` (neutro clicável) | `#a9adb7` em `#0b0c0e` | **8,71:1** (AAA) | `#525866` em `#ffffff` | **7,13:1** (AAA) | ≥ 4,5:1 |

- **Tipografia** (`typography.md › macOS built-in text styles`): `Inter` (UI) + `JetBrains Mono` (`tabular-nums` para horários, tamanhos e diagnóstico); mínimo 11 px em micro-rótulos/tags e corpo padrão ≥ 13 px (`accessibility.md › Vision`: desktop padrão 13 pt, mínimo 10 pt).
- **Alvos clicáveis e teclado** (`accessibility.md › Mobility`, `designing-for-macos.md › Best practices`): controles ≥ 28×28 px (mínimo 20×20 px), `:focus-visible` de 2 px mantido, tooltips em ícones/check discreto e `prefers-reduced-motion` respeitado.

---

## 4. Wireframes de referência

### Largura regular (`1440×900`, conteúdo centralizado em até `980px`)

```text
┌─────────────────────────────────────────────────────────────────────────┐
│ Topbar: [🔍 Buscar jogos, conflitos ou ações…  Ctrl+K]    [● Conectado ▾]│
├─────────────────────────────────────────────────────────────────────────┤
│ Visão geral                                                             │
│ Veja se seus saves estão em dia                                         │
│                                                                         │
│ ┌─────────────────────────────────────────────────────────────────────┐ │
│ │ [✓ / ⚠ / ✕] Tudo em dia neste PC (ou: 1 jogo sem verificação...)   │ │
│ │ Verificado às 01:44 · 12 jogos monitorados neste PC   [Sincronizar  │ │
│ │ (se erro do agente: alerta direto aqui no topo)          agora]     │ │
│ │                                                       Este PC →     │ │
│ └─────────────────────────────────────────────────────────────────────┘ │
│                                                                         │
│ ┌─ Precisa de atenção (só aparece se conflito / pendência / unverified)┐│
│ │ [Capa 32×48] Vampire Survivors [PC]         [Sem verificação] [Ver  ]││
│ │              Save de hoje, 00:57 · 128 KB                    detalhes││
│ │ [Capa 32×48] Celeste [PC]                   [Novo no local]  [Enviar]││
│ │              Save de hoje, 01:30 · 64 KB                             ││
│ │                           [ Mostrar mais (3) ]   (quando > 4 itens)  ││
│ └─────────────────────────────────────────────────────────────────────┘ │
│                                                                         │
│ ┌─ Atividade recente ────────────────────────── Ver catálogo (48) → ──┐ │
│ │ [Capa 32×48] Tears of the Kingdom [Switch]                  ✓    →  │ │
│ │              Save de ontem, 15:20 · 2,4 MB · do Switch              │ │
│ │ [Capa 32×48] Super Metroid [SNES]                           ✓    →  │ │
│ │              Save de hoje, 01:44 · 32 KB                            │ │
│ │ ... (até 6 jogos, sem duplicar os de "Precisa de atenção")          │ │
│ └─────────────────────────────────────────────────────────────────────┘ │
│                                                                         │
│   1.904 versões guardadas   ·   Armazenamento: 62 GB →                  │
│   ▸ Diagnóstico do servidor                                             │
└─────────────────────────────────────────────────────────────────────────┘
```

### Largura compacta (`1100×700` ou `< 760px`)
- O bloco do topo empilha ações abaixo do resumo sem cortar texto.
- Linhas de jogo mantêm capa `32×48 px` à esquerda e ações à direita (quebrando para baixo em `< 640px`), mantendo zero scroll horizontal.

---

## 5. Inventário de frames no Figma (Portão 2)

- **Arquivo:** [Memcard-Design](https://www.figma.com/design/GH2eiwTa44dfWUQpGHKZR1/Memcard-Design)
- **Nova página:** [`Visão Geral v2 · Apple HIG`](https://www.figma.com/design/GH2eiwTa44dfWUQpGHKZR1/Memcard-Design?node-id=184-5) (`node-id: 184:5`)
- **Componentes locais:** [`Componentes · Visão Geral v2 (Apple HIG)`](https://www.figma.com/design/GH2eiwTa44dfWUQpGHKZR1/Memcard-Design?node-id=184-6) (`184:6`, 33 componentes locais reutilizáveis: Marca Escuro/Claro, Botões Primário Electric Lime / Secundário / Perigo, Topbar Pills `Conectado` neutro clicável e `Offline · reconectando`, `SyncOriginBadge` com check discreto em `Synced` e pills de atenção/info, e Tags de Plataforma `Switch`, `PC`, `SNES`, `GBA`, `Recompilados`).

| # | Estado | Modo Escuro | Modo Claro |
| --- | --- | --- | --- |
| 01 | **Em dia** | [01 · Em dia (Escuro)](https://www.figma.com/design/GH2eiwTa44dfWUQpGHKZR1/Memcard-Design?node-id=184-138) (`184:138`) | [01 · Em dia (Claro)](https://www.figma.com/design/GH2eiwTa44dfWUQpGHKZR1/Memcard-Design?node-id=184-1274) (`184:1274`) |
| 02 | **Sem verificação neste PC** (`Ver detalhes` + `Configurar pasta…`) | [02 · Sem verificação (Escuro)](https://www.figma.com/design/GH2eiwTa44dfWUQpGHKZR1/Memcard-Design?node-id=184-324) (`184:324`) | [02 · Sem verificação (Claro)](https://www.figma.com/design/GH2eiwTa44dfWUQpGHKZR1/Memcard-Design?node-id=184-1460) (`184:1460`) |
| 03 | **Conflito e pendência** (`Resolver`, `Enviar`, `Baixar`, `Mostrar mais (3)`) | [03 · Conflito (Escuro)](https://www.figma.com/design/GH2eiwTa44dfWUQpGHKZR1/Memcard-Design?node-id=184-547) (`184:547`) | [03 · Conflito (Claro)](https://www.figma.com/design/GH2eiwTa44dfWUQpGHKZR1/Memcard-Design?node-id=184-1683) (`184:1683`) |
| 04 | **Sincronizando** (progresso estável, zero flicker) | [04 · Sincronizando (Escuro)](https://www.figma.com/design/GH2eiwTa44dfWUQpGHKZR1/Memcard-Design?node-id=184-791) (`184:791`) | [04 · Sincronizando (Claro)](https://www.figma.com/design/GH2eiwTa44dfWUQpGHKZR1/Memcard-Design?node-id=184-1927) (`184:1927`) |
| 05 | **Offline e erro do agente** (não afirma estar em dia; erro do agente no topo) | [05 · Offline e Erro (Escuro)](https://www.figma.com/design/GH2eiwTa44dfWUQpGHKZR1/Memcard-Design?node-id=184-977) (`184:977`) | [05 · Offline e Erro (Claro)](https://www.figma.com/design/GH2eiwTa44dfWUQpGHKZR1/Memcard-Design?node-id=184-2113) (`184:2113`) |
| 06 | **Primeiro uso sem jogos** (empty state convidativo) | [06 · Primeiro uso (Escuro)](https://www.figma.com/design/GH2eiwTa44dfWUQpGHKZR1/Memcard-Design?node-id=184-1169) (`184:1169`) | [06 · Primeiro uso (Claro)](https://www.figma.com/design/GH2eiwTa44dfWUQpGHKZR1/Memcard-Design?node-id=184-2305) (`184:2305`) |

---

## 6. Roteiro da Fase 2 — Implementação técnica (somente após aprovação explícita do Figma)

### 6.1. Backend Rust e Python (`unverified` na raiz + comparação segura + cache SHA-256)
1. **[pc-save-sync.py](file:///home/dannielmamede/memcard/desktop/src-tauri/resources/pc-save-sync.py):** gravar `ludusavi_resolved_dirs` e `ludusavi_resolved_files` no `gstate` de `state.json` mesmo quando `action == "up_to_date"`, sem sobrescrever `save_dirs` manuais em `config.json` e tratando pastas removidas posteriormente.
2. **[save_comparison.rs](file:///home/dannielmamede/memcard/desktop/src-tauri/src/infrastructure/local/save_comparison.rs):**
   - Ler `config.json` `save_dirs` com prioridade e usar `ludusavi_resolved_files`/`ludusavi_resolved_dirs` como fallback;
   - Ignorar temporários/backups/logs (`.bak`, `.tmp`, `.log`, `.memcard-*`) e alinhar baseline com `last_synced_hash`/`last_synced_at` (com tolerância de mtime) para evitar falso `local_ahead` ou conflito;
   - Expor `recommended_action: "configure_path"` apenas quando pasta configurada estiver ausente/ilegível, e `"view_details"` quando a causa for `agent_only`/desconhecida.
3. **[models.rs](file:///home/dannielmamede/memcard/desktop/src-tauri/src/domain/models.rs) / [pc_agent.rs](file:///home/dannielmamede/memcard/desktop/src-tauri/src/infrastructure/local/pc_agent.rs) / [types.ts](file:///home/dannielmamede/memcard/desktop/src/services/types.ts):** expor `localDeviceName` (configuração do agente/dispositivo com fallback para hostname/WebDAV username).
4. **[retroarch.rs](file:///home/dannielmamede/memcard/desktop/src-tauri/src/infrastructure/local/retroarch.rs):** garantir que todas as consultas de `games_local_sync_statuses` reutilizam `HASH_CACHE` (`size`, `mtime_nanos` → `sha256`).

### 6.2. Classificação `Switch` vs `Recompilados` (Desktop + Painel Web)
1. **[platformLabels.ts](file:///home/dannielmamede/memcard/desktop/src/services/platformLabels.ts):** `formatPlatformLabel("Nintendo Switch" | "Switch")` → `"Switch"`. Manter `isRecompPlatform()` inalterada. Criar `resolveGamePlatformLabel(game, switchGames)` cruzando `jksvFolder` extraído de `game.latestRelativePath` (`jksv/<jksv_folder>/...`) com `switchAgent.games` (`source === "recomp"`).
2. **[GamesPage.tsx](file:///home/dannielmamede/memcard/desktop/src/features/games/GamesPage.tsx), [GameDetailPage.tsx](file:///home/dannielmamede/memcard/desktop/src/features/games/GameDetailPage.tsx), [RecentGamesActivityList.tsx](file:///home/dannielmamede/memcard/desktop/src/features/overview/components/RecentGamesActivityList.tsx):** usar `resolveGamePlatformLabel()` para rótulos e para o filtro `"Recompilados"`/`"Switch"` em `GamesPage`.
3. **[saves_extras.py](file:///home/dannielmamede/memcard/panel/saves/templatetags/saves_extras.py):** `display_platform` passa a retornar `"Switch"` para `"Nintendo Switch"`/`"Switch"`. Registrar limitação conhecida: Painel Web exibe recompilados como `"Switch"` até existir marcação no parser do servidor.

### 6.3. Copy PT-BR, origem real e `SyncOriginBadge`
1. **[formatters.ts](file:///home/dannielmamede/memcard/desktop/src/services/formatters.ts):** `formatRelativeSaveDate`, `formatCleanBytes` (sem `.0` em KB) e `formatSaveOrigin(latestDevice, localDeviceName)` (*case-insensitive*, omitindo vazio/`pc`/`localDeviceName`).
2. **[SyncOriginBadge.tsx](file:///home/dannielmamede/memcard/desktop/src/features/games/components/SyncOriginBadge.tsx) / [SyncOriginBadge.module.css](file:///home/dannielmamede/memcard/desktop/src/features/games/components/SyncOriginBadge.module.css):** check discreto sem pill verde para `synced`, mantendo nome acessível e tooltip `"Sincronizado"`. Validar alinhamento em cards e tabela de `GamesPage.tsx`.

### 6.4. Topbar, Auto-atualização silenciosa + `F5` e Nova Visão Geral
1. **[Topbar.tsx](file:///home/dannielmamede/memcard/desktop/src/layouts/Topbar.tsx) / [Topbar.module.css](file:///home/dannielmamede/memcard/desktop/src/layouts/Topbar.module.css):** `"Conectado ▾"` neutro clicável quando saudável; cores de alerta apenas em estados anômalos.
2. **[BackendContext.tsx](file:///home/dannielmamede/memcard/desktop/src/app/providers/BackendContext.tsx) / [OverviewPage.tsx](file:///home/dannielmamede/memcard/desktop/src/features/overview/OverviewPage.tsx):** remover `"Atualizar"` e `.calmBadge`; consulta silenciosa a cada 60 s (pausada quando oculta), foco com debounce, eventos do agente e `F5`. Calcular **`"Verificado às HH:MM"`** usando o timestamp **mais antigo** entre as fontes verificadas.
3. **[OverviewPage.tsx](file:///home/dannielmamede/memcard/desktop/src/features/overview/OverviewPage.tsx) / [OverviewPage.module.css](file:///home/dannielmamede/memcard/desktop/src/features/overview/OverviewPage.module.css) / [AppShell.tsx](file:///home/dannielmamede/memcard/desktop/src/layouts/AppShell.tsx):** coluna única `max-width: 980px`, subtítulo `"Veja se seus saves estão em dia"`, avaliação de todos os jogos monitorados neste PC (via `/api/v1/games/index/`), bloco unificado no topo (com erros do agente e sem falso `"tudo em dia"` em offline/cache), seção `"Precisa de atenção"` com `"Mostrar mais (N)"`, `"Atividade recente"` deduplicada e preenchida até 6 jogos com capas `32×48 px`, faixa discreta (`Versões guardadas` sem link + `Armazenamento →`) e `Diagnóstico do servidor` recolhido.

### 6.5. Testes e AppImage
- **Vitest (`desktop`):** `platformLabels.test.ts`, `GamesPage.test.tsx`, `OverviewPage.test.tsx`, `SyncOriginBadge`.
- **Rust (`cargo test` em `desktop/src-tauri`):** `save_comparison` (causa de `Unverified`, `ludusavi_resolved_*`, pasta removida), `retroarch` (`HASH_CACHE`).
- **Python (`panel/` e `pc-save-sync.py`):** `display_platform` e persistência de pastas resolvidas em `up_to_date`.
- **Build & AppImage (`AGENTS.md`):** `npm run build`, `npm test`, `cargo test` e `make appimage` (ou `appimage/build.sh`), informando o caminho gerado em `appimage/`.
