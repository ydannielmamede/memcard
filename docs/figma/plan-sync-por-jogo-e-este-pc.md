# Plano — Sincronização por Jogo, Remoção do SRM e Nova Página "Este PC"

> **Status:** Portão 1 aprovado · Portão 2 em revisão visual no Figma (`Memcard-Design` → página **`Sync por Jogo & Este PC · Apple HIG`**).  
> **Regra obrigatória:** Nenhuma alteração em `desktop/` será feita até a aprovação explícita das telas desenhadas no Figma.

---

## 1. Decisões fechadas (Q1–Q9)

| ID | Decisão | Escolha aprovada |
| --- | --- | --- |
| **Q1** | Remoção do Steam ROM Manager (SRM) | Remoção completa da UI, comandos de parser, presets (`srm-memcard-*.json`), rótulos `"SRM"` e fallbacks de leitura do `userConfigurations.json`, mantendo 100% da engine nativa (`shortcuts.vdf`, fila segura, `.desktop` e saúde do Proton). |
| **Q2** | Novo sentido e consolidação da sidebar | Unificar `Jogos no PC` + `Biblioteca Steam` em um único destino na barra lateral (**`Este PC`**). |
| **Q3** | Jogos locais ainda sem 1º save no servidor | Catálogo unificado em **Jogos** (servidor + jogos locais ainda sem save no servidor), permitindo abrir o detalhe de ambos. |
| **Q4** | Controles transferidos para o Detalhe do Jogo | Mover `Auto sync`, `Sincronizar`, `Testar pasta de save` e cobrir tanto Windows (Proton) quanto Nativos / Recompilados, eliminando o botão redundante `Carregar no local` do hero. |
| **Q5** | Portões de aprovação | **Portão 1 (Plano)** → **Portão 2 (Telas no Figma em nova página)** → aprovação explícita → **Implementação + AppImage**. |
| **Q6** | Estrutura de **Este PC** (`/pc-sync`) | 2 abas internas (**`Geral`** e **`Prefixos`**). Redirecionar `/steam-srm`, `/steam-srm/closed` e `/switch-sync` → `/pc-sync`. Preferências de Nativos / Recompilados ficam em bloco retrátil (`AdvancedDetails`) dentro de `Geral` para evitar uma 3ª aba vazia. |
| **Q7** | Posição dos controles no Detalhe do Jogo | Botão **`Sincronizar`** no Hero (verde-lima apenas quando pendente / só no local; neutro quando sincronizado) + switch **`Auto sync`** integrado ao Card de Sincronização (logo abaixo da comparação Este PC ↔ Servidor). |
| **Q8** | Jogos só neste PC e `+ Adicionar jogo` | Rota `/games/local/:slug` com estado vazio convidativo na Linha do Tempo; **`+ Adicionar jogo`** concentrado em **Este PC** (cabeçalho de **Jogos** fica apenas com a busca). |
| **Q9** | Escopo dos frames no Figma | Nova página **`Sync por Jogo & Este PC · Apple HIG`** em `GH2eiwTa44dfWUQpGHKZR1` com 4 frames `1440×900+` (Dark) + quadro compacto de especificações e componentes HIG. |

---

## 2. Auditoria Apple HIG e Tokens Semânticos

- **Plataforma e framework:** App desktop Tauri + React (`1440×900` padrão, `1100×700` compacto).
- **Paleta:** *Obsidian + Electric Lime* ([tokens.css](file:///home/dannielmamede/memcard/desktop/src/styles/tokens.css)).

### Contraste WCAG AA (computado a partir dos hex de `tokens.css`)

| Par semântico | Dark | Razão | Light | Razão | Piso HIG |
| --- | --- | --- | --- | --- | --- |
| Texto primário sobre painel | `#f4f5f7` / `#17191d` | **16,13:1** | `#111318` / `#ffffff` | **18,58:1** | ≥ 4,5:1 (`accessibility.md › Vision`) |
| Texto secundário sobre painel | `#a9adb7` / `#17191d` | **7,83:1** | `#525866` / `#ffffff` | **7,13:1** | ≥ 4,5:1 |
| Texto suave sobre painel | `#8e93a0` / `#17191d` | **5,73:1** | `#666d7d` / `#ffffff` | **5,19:1** | ≥ 4,5:1 |
| Texto sobre CTA Electric Lime | `#182810` / `#b9f478` | **12,06:1** | `#182810` / `#b9f478` | **12,06:1** | ≥ 4,5:1 |
| Sucesso sobre fundo sucesso | `#88e7a9` / `#14251c` | **10,72:1** | `#0b663f` / `#e7f7ef` | — | ≥ 4,5:1 |
| Atenção sobre fundo atenção | `#f1c47d` / `#2b2317` | **9,54:1** | `#8a5a00` / `#fef6e7` | — | ≥ 4,5:1 |

### Principais correções guiadas pelas guidelines

1. **Propósito único por tela e sidebar enxuta** (`design-principles.md › Purpose`, `design-principles.md › Simplicity`, `sidebars.md › Best practices`):
   - Remove a duplicação entre `Jogos no PC` e `Biblioteca Steam` e elimina todo o legado do SRM.
   - A barra lateral passa de 3 para 2 itens em `SINCRONIZAÇÃO`: **`Este PC`** e `Conexões`.
2. **Hierarquia clara de ações no Detalhe do Jogo** (`buttons.md › Style`, `toggles.md › Desktop (macOS) › Switches`):
   - **1 botão verde-lima por tela** — reservado à ação recomendada; **zero verde** quando sincronizado.
   - Switch **`Auto sync`** agrupado no mesmo card que compara **Este PC ↔ Servidor**, junto ao status *Pendente fechar Steam* (com ação *Fechar Steam e aplicar*) ou *Erro*.
   - Remove o botão redundante `Carregar no local` do hero; pull forçado e diagnóstico ficam no menu `⋯`.
3. **Toolbar enxuta e progressive disclosure em `Este PC`** (`toolbars.md › Best practices`, `layout.md › Visual hierarchy`):
   - Topo com 1 CTA verde-lima (`+ Adicionar jogo`) + 2 ações secundárias (`Sincronizar saves`, `Verificar pastas`).
   - 2 abas reais (`Geral` e `Prefixos`); preferências de Nativos / Recompilados, Atividade recente e Detalhes técnicos/Watcher ficam em blocos retráteis (`AdvancedDetails`).
4. **Catálogo unificado e copy consistente** (`design-principles.md › Familiarity`, `pt-br-copy.md`):
   - Jogos configurados neste PC que ainda não têm save no servidor aparecem em **Jogos** com badge **`Aguardando 1º save`** (*sugestão da skill*), usando *sentence case* e rótulos iniciando por verbo (*"Sincronizar"*, *"Adicionar jogo"*, *"Verificar pastas"*, *"Testar pasta de save"*, *"Baixar do servidor…"*).
   - Alvos clicáveis `>= 28×28 px` (`accessibility.md › Mobility`), foco verde apenas em `:focus-visible`, status nunca só por cor (cor + ícone + texto).

---

## 3. Arquitetura-alvo e Wireframes

### 3.1 Barra lateral
- **MEUS JOGOS:** `Visão geral` · `Jogos` · `Conflitos`
- **SINCRONIZAÇÃO:** **`Este PC`** (`/pc-sync`; redireciona `/steam-srm` e `/switch-sync`) · `Conexões`
- **SISTEMA:** `Armazenamento` · `Configurações`

### 3.2 Detalhe do Jogo (`/games/:id` e `/games/local/:slug`)

```text
┌─────────────────────────────────────────────────────────────────────────┐
│ ← Voltar aos jogos                                                [⋯]   │
│ ┌──────┐  Hollow Knight: Silksong                                       │
│ │ Capa │  [PC (Windows)]  5 versões · Último save hoje, 01:02           │
│ └──────┘  [↻ Sincronizar*]  [↑ Enviar save manual…]  [★]                │
│           (*verde só se pendente/só no local; neutro se sincronizado)   │
├─────────────────────────────────────────────────────────────────────────┤
│ CARD DE SINCRONIZAÇÃO (Este PC ↔ Servidor)                              │
│  ● Sincronizado — Seus saves estão em dia.        (ou CTA contextual)   │
│  ┌─────────────────────────────┐  ┌─────────────────────────────┐       │
│  │ Este PC · Agente local      │  │ Servidor · Última versão    │       │
│  │ .../compatdata/...          │  │ hollow_silksong.zip · 42 KB │       │
│  └─────────────────────────────┘  └─────────────────────────────┘       │
│  ─────────────────────────────────────────────────────────────────────  │
│  Auto sync · Sincroniza ao abrir e fechar o jogo        [ ◉ Ligado ]    │
│  (se pendente Steam: aviso + [Fechar Steam e aplicar])                  │
├─────────────────────────────────────────────────────────────────────────┤
│ ▸ Ambiente Windows e compatibilidade   ● Ativo · Proton Experimental    │
├───────────────────────────────────────────────┬─────────────────────────┤
│ Linha do tempo · 5 versões                    │ Política deste jogo     │
│ [Versão atual / Fixadas / Restaurar / Baixar] │ Retenção (1–500)        │
│ (Em /games/local/:slug: estado vazio          │ (SwitchProfilePicker    │
│  convidativo para criar a 1ª versão)          │  se Nativo/Recomp)      │
└───────────────────────────────────────────────┴─────────────────────────┘
Menu ⋯: Baixar do servidor (sobrescrever local)… · Testar pasta de save ·
        Abrir pasta local · Atualizar capa/banner · ─── · Apagar todos…
```

*(Em `1100×700`, as colunas `Este PC / Servidor` e `Linha do tempo / Política` empilham verticalmente mantendo 100% da funcionalidade — `layout.md › Size classes`.)*

### 3.3 Nova página **Este PC** (`/pc-sync`)

```text
┌─────────────────────────────────────────────────────────────────────────┐
│ SINCRONIZAÇÃO                                                           │
│ Este PC                         [Verificar pastas] [Sincronizar saves]  │
│ Engine nativa ativa · 9 jogos               [+ Adicionar jogo (verde)]  │
├─────────────────────────────────────────────────────────────────────────┤
│ [ Geral ]  [ Prefixos (24) ]            ● Steam fechada · 2 bibliotecas │
├─────────────────────────────────────────────────────────────────────────┤
│ (Condicional) Alerta de saúde Proton / Fila segura da Steam             │
│ Novos jogos detectados em MemCardLibrary  [Auto-importar]               │
│ Atalhos .desktop (Menu + Área de Trabalho · limpar órfãos)              │
│ ▸ Preferências de Nativos / Recompilados (perfil padrão, pastas manuais)│
│ ▸ Atividade recente (últimos eventos de sync / jogo ativo)              │
│ ▸ Detalhes técnicos e monitoramento em segundo plano (watcher)          │
└─────────────────────────────────────────────────────────────────────────┘
```

---

## 4. Frames no Figma (Portão 2)

Arquivo: `Memcard-Design` (`GH2eiwTa44dfWUQpGHKZR1`)  
Nova página: **`Sync por Jogo & Este PC · Apple HIG`**

1. **`00 · Especificações HIG & Componentes`** — regras de ouro, paleta/contraste e componentes locais reutilizáveis (`StatusBadge`, `Button`, `ToggleSwitch`).
2. **`01 · Detalhe do Jogo — Sincronizado & Auto Sync (1440px)`** — Hero limpo com `Sincronizar` neutro, menu `⋯` anotado, Card de Sincronização com `Auto sync`, Prefixo retrátil, Linha do tempo e Política.
3. **`02 · Detalhe do Jogo — Só neste PC & Pendente Steam (1440px)`** — `/games/local/:slug` sem 1º save no servidor, CTA verde `Sincronizar`, `Auto sync` em estado *Pendente fechar Steam* + `Fechar Steam e aplicar`, Linha do tempo vazia convidativa.
4. **`03 · Este PC — Geral (1440px)`** — sidebar enxuta (sem `Biblioteca Steam` / sem SRM), cabeçalho com 3 ações, 2 abas (`Geral` e `Prefixos 24`), fila Steam, detectados, `.desktop` e 3 acordiões retráteis.
5. **`04 · Jogos — Catálogo Unificado (1440px)`** — grade 5 colunas com jogos do servidor + card local com badge `Aguardando 1º save`.

---

## 5. Roteiro de Implementação (após aprovação explícita no Figma)

### Fase A — Remoção completa do SRM (Backend Rust + Frontend)
- **Rust (`desktop/src-tauri/`):**
  - Remover comandos de parser SRM em `commands/srm.rs`, `lib.rs` e `infrastructure/local/srm_parsers.rs`: `srm_list_parsers`, `srm_preview_parser_diff`, `srm_apply_parser`, `storage_srm_suggestions`.
  - Renomear o seletor genérico `srm_pick_directory` → `local_pick_directory`.
  - Extrair helpers nativos Steam/Proton/atalhos `.desktop` de `srm.rs` para módulo Steam nativo, removendo `is_srm_running`, `srm_user_data_dirs`, `find_srm_default_proton`, `remap_broken_tools_in_srm` e fallback `sgdb_has_srm_key`.
  - Remover `resources/srm-memcard-preset.json` e `resources/srm-memcard-recomp-preset.json` de `tauri.conf.json`.
- **Frontend (`desktop/src/`):**
  - Remover `SteamSrmPage.tsx`, `SrmParsersEditor`, mocks/testes exclusivos do SRM e diálogos `SRM_RUNNING` em `tauriClient.ts` / `dialogs/`.
  - Limpar textos `"SRM"` em `ProtonToolPicker.tsx`, `GamePrefixCard.tsx`, `PrefixAssignSheet.tsx`, `PrefixesHubPanel.tsx`, `SettingsPage.tsx` e `IntegrationsPage.tsx`.

### Fase B — Detalhe do Jogo unificado (`Auto sync` + `Sincronizar` + jogos locais)
- Evoluir `SaveOriginComparisonCard.tsx` (e CSS) para incluir a faixa de **Auto sync** (`ToggleSwitch`, status *Ativo* / *Pendente fechar Steam* + *Fechar Steam e aplicar* / *Erro*).
- Atualizar `GameDetailPage.tsx` e `HeroMoreMenu`:
  - Adicionar botão **`Sincronizar`** no Hero (Windows/Proton e Nativos/Recompilados), verde-lima apenas quando pendente / só no local.
  - Remover botão duplicado `Carregar no local` do Hero e concentrar *"Baixar do servidor (sobrescrever local)…"* e *"Testar pasta de save"* no menu `⋯` (com `ConfirmDialog` e feedback inline do teste).
  - Suportar rota `/games/local/:slug` em `router.tsx` para jogos em `pcAgent.games` ou `switchAgent.games` ainda sem ID no servidor.

### Fase C — Catálogo unificado em `Jogos`
- Atualizar `GamesPage.tsx` para mesclar jogos locais de `backend.pcAgent.games` e `backend.switchAgent.games` sem correspondência no servidor, exibindo badge **`Aguardando 1º save`**, integrando aos filtros `PC` / `Pendentes` e navegando para `/games/local/:slug`.

### Fase D — Nova página **Este PC** e navegação
- Atualizar `navigation.ts` (`Jogos no PC` + `Biblioteca Steam` → **`Este PC`** em `/pc-sync`), `router.tsx` (redirecionar `/steam-srm`, `/steam-srm/closed` e `/switch-sync` → `/pc-sync`) e links em `ThisPcReadinessCard.tsx`, `IntegrationsPage.tsx` e `DiskLibraryCard.tsx`.
- Refatorar `PcSyncPage.tsx` para **Este PC** com 2 abas (`Geral` e `Prefixos`), consolidando status Steam/engine nativa, `PendingSteamQueueCard`, `DetectedGamesBanner`, `AutoDesktopLaunchersPanel`, alerta de saúde Proton e `AdvancedDetails` para *Preferências de Nativos / Recompilados*, *Atividade recente* e *Detalhes técnicos & Watcher*.

### Fase E — Testes, build e AppImage (regra do projeto)
- Atualizar e executar `npm test` e `npm run build` em `desktop/`, e `cargo test` em `desktop/src-tauri/`.
- Recompilar e gerar o AppImage atualizado via `make appimage` (ou `appimage/build.sh`), informando o caminho final em `appimage/` (ou avisando imediatamente caso `cargo` / `webkit2gtk-4.1` esteja ausente).
