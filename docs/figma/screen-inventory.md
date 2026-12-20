# Inventário de telas — Memcard Desktop PC Design

Arquivo: `ErLKUiRggvPIDUJjZeUaYu` · Página única: `0:1 "Page 1"` · Gerado de `get_metadata` (72 nós de nível 1) e consolidado após implementação e validação visual (Playwright + Tauri 2/WebKitGTK no Linux).

## Telas e estados de tela cheia (26/26 — Validadas)

| # | Node ID | Frame | Dimensão | Categoria | Rota / mecanismo | Layout | Navegação principal | Componentes compartilhados | Estados | Status |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | `2:75` | Visão geral | 1440×900 | Tela principal | `/overview` | Sidebar 256 + Topbar 64 + Hero + Alerta + Grid 3 cols + Grid 2 cols | → `/connect`, `/storage`, `/conflicts`, `/pc-sync`, `/overview/offline`, `/overview/expired`, diálogo `2:2810` | `AppShell`, `Sidebar`, `Topbar`, `PageHeader`, `Panel`, `Button`, `LinkButton`, `Tag` | Conectado (`✓ Conectado`), padrão escuro | Validado |
| 2 | `2:154` | Conectar ao MemCard | 1440×900 | Tela principal | `/connect` | Sidebar + Topbar (`○ Desconectado`) + Grid 2 cols (Credenciais + Diagnóstico) + Painel Segredos | → `/connect/connecting`, diálogos `2:3207`, `2:3183`, `2:3191`, `2:3199`, `2:3215` | `AppShell`, `Sidebar`, `Topbar`, `PageHeader`, `Panel`, `Button`, `LinkButton`, `Tag` | Desconectado, campos editáveis, token mascarado | Validado |
| 3 | `2:233` | Jogos | 1440×900 | Tela principal | `/games` | Sidebar + Topbar + Toolbar de busca/filtros + Grid 4 cards + Aviso biblioteca | → `/games/table`, `/games/:slug`, diálogos `2:3313`, `2:3289`, `2:3297`, `2:3305` | `AppShell`, `Sidebar`, `Topbar`, `PageHeader`, `Panel`, `Tag` | Grade, busca local, estado vazio | Validado |
| 4 | `2:312` | Conflitos | 1440×900 | Tela principal | `/conflicts` | Sidebar + Topbar + Inbox 232px + Alerta + 2 cards candidatos + Painel decisão | → `/conflicts/restore-blocked`, diálogos `2:3323`, `2:2875`, `2:2891`, `2:2907` | `AppShell`, `Sidebar`, `Topbar`, `PageHeader`, `Panel`, `Button`, `LinkButton`, `Tag` | 2 pendentes, hashes SHA-256 | Validado |
| 5 | `2:391` | PC e sincronização | 1440×900 | Tela principal | `/pc-sync` | Sidebar + Topbar + Hero agente + Tabela jogos + Card automações | → `/conflicts`, diálogos `2:2826`, `2:2842`, `2:2858`, `2:3247`, `2:3059`–`2:3139` | `AppShell`, `Sidebar`, `Topbar`, `PageHeader`, `Panel`, `Button`, `LinkButton`, `Tag` | Atualização disponível, automações desligadas | Validado |
| 6 | `2:470` | Steam e SRM | 1440×900 | Tela principal | `/steam-srm` | Sidebar + Topbar + Lista de 7 etapas (Etapa 06 com tabela) | → `/steam-srm/closed`, diálogos `2:3255`, `2:3263`, `2:3273`, `2:2943`, `2:2959` | `AppShell`, `Sidebar`, `Topbar`, `PageHeader`, `Panel`, `Button`, `LinkButton`, `Tag` | SRM aberto (Etapa 02 `△ Bloqueada`) | Validado |
| 7 | `2:549` | Outras integrações | 1440×900 | Tela principal | `/integrations` | Sidebar + Topbar + Painel `Conexões opcionais` (3 linhas) | → `/games`, `/settings`, diálogo `2:3043` | `AppShell`, `Sidebar`, `Topbar`, `PageHeader`, `Panel`, `Button`, `LinkButton`, `Tag` | Padrão (RetroArch, WebDAV, Android) | Validado |
| 8 | `2:628` | Armazenamento e tarefas | 1440×900 | Tela principal | `/storage` | Sidebar + Topbar + Tabela Fila + Barra progresso + Retenção + Espaço | → diálogos `2:3281`, `2:2975` | `AppShell`, `Sidebar`, `Topbar`, `PageHeader`, `Panel`, `Button`, `Tag` | Snapshot 64% (barra sincronizada com `aria-valuenow`) | Validado |
| 9 | `2:707` | Configurações e segurança | 1440×900 | Tela principal | `/settings` | Sidebar + Topbar + Papel + Tokens API + Grid 2 cols + Histórico | → `/settings/read-only`, diálogos `2:3011`, `2:3027` | `AppShell`, `Sidebar`, `Topbar`, `PageHeader`, `Panel`, `Button`, `LinkButton`, `Tag` | Administrador | Validado |
| 10 | `2:786` | Hollow Knight | 1440×900 | Estado/variante | `/games/hollow-knight` | Sidebar + Topbar + Cabeçalho + Voltar + Card resumo + Timeline 3 versões | → `/games`, diálogo `2:2995` (ou `2:3223` em `readOnly`) | `AppShell`, `Sidebar`, `Topbar`, `PageHeader`, `Panel`, `LinkButton`, `Tag` | Detalhe com ação `◇ Fixar` | Validado |
| 11 | `2:865` | Jogos · Tabela | 1440×900 | Estado/variante | `/games/table` | Sidebar + Topbar + Toolbar + Tabela 4 colunas | → `/games`, `/games/:slug`, diálogos filtros/busca | `AppShell`, `Sidebar`, `Topbar`, `PageHeader`, `Panel` | Visualização em tabela | Validado |
| 12 | `2:1761` | Visão geral · Modo offline | 1440×900 | Estado/variante | `/overview/offline` | Mesmo de `2:75` + banner offline | → `/connect`, `/overview/expired`, diálogo `2:3239` | Mesmos de `2:75` + `ConnectionBanner` | `○ Desconectado`, dados há 12 min, `○ Cache local` | Validado |
| 13 | `2:1943` | Visão geral · Sessão expirada | 1440×900 | Estado/variante | `/overview/expired` | Mesmo de `2:75` + banner expirado | → `/connect`, `/overview/offline`, diálogo `2:3239` | Mesmos de `2:75` + `ConnectionBanner` | `△ Sessão expirada`, `○ Acesso expirado` | Validado |
| 14 | `2:2125` | Conflitos · Restauração bloqueada | 1440×900 | Estado/variante | `/conflicts/restore-blocked` | Mesmo de `2:312` + banner alerta `role="alert"` | → `/conflicts`, diálogos `2:3323`, `2:2875`, `2:2891`, `2:3231` | Mesmos de `2:312` | Botão `⛨ Restaurar` restrito (`aria-disabled="true"`) | Validado |
| 15 | `2:2270` | Steam e SRM · SRM fechado | 1440×900 | Estado/variante | `/steam-srm/closed` | Mesmo de `2:470` | → `/steam-srm`, diálogos `2:3255`, `2:2927`, `2:3273`, `2:2943`, `2:2959` | Mesmos de `2:470` | Etapa 02 `✓ Concluída`, Etapa 03 `◌ Em andamento` | Validado |
| 16 | `2:2478` | Configurações e segurança · Somente leitura | 1440×900 | Estado/variante | `/settings/read-only` | Mesmo de `2:707` + alerta + Topbar `Somente leitura` | → `/settings`, diálogo `2:3223` | Mesmos de `2:707` | Ações `⛨` restritas (`aria-disabled="true"`) | Validado |
| 17 | `2:2633` | Visão geral · 1100 × 700 | 1100×700 | Estado/variante | `/overview` (`data-compact="true"`) | Sidebar 224 + Topbar compacta + Padding 20 + SVG compacto | Alterna para 1440×900 | Mesmos de `2:75` | Compacto (sem clipping em `Configurações e segurança`) | Validado |
| 18 | `2:3358` | Visão geral · Tema claro | 1440×900 | Estado/variante | `/overview` (`data-theme="light"`) | Mesmo de `2:75` com paleta clara | Alterna para tema escuro | Mesmos de `2:75` + ícones claros | Tema claro (`Tema claro`) | Validado |
| 19 | `2:3979` | Celeste | 1440×900 | Estado/variante | `/games/celeste` | Mesmo de `2:786` | → `/games` | Mesmos de `2:786` | 16 versões catalogadas | Validado |
| 20 | `2:4110` | Zelda: Ocarina of Time | 1440×900 | Estado/variante | `/games/zelda-ocarina-of-time` | Mesmo de `2:786` | → `/games` | Mesmos de `2:786` | 12 versões catalogadas | Validado |
| 21 | `2:4241` | Stardew Valley | 1440×900 | Estado/variante | `/games/stardew-valley` | Mesmo de `2:786` | → `/games` | Mesmos de `2:786` | 32 versões catalogadas | Validado |
| 22 | `2:4372` | Jogos · Plataforma PC | 1440×900 | Estado/variante | `/games/platform-pc` | Mesmo de `2:233` com filtro `✓ PC` | → `/games`, `/games/table`, `/games/:slug` | Mesmos de `2:233` | 3 jogos PC | Validado |
| 23 | `2:4504` | Jogos · Favoritos | 1440×900 | Estado/variante | `/games/favorites` | Mesmo de `2:233` com filtro `★ Favoritos` | → `/games`, `/games/table`, `/games/:slug` | Mesmos de `2:233` | 2 jogos favoritos | Validado |
| 24 | `2:4635` | Jogos · Atividade de hoje | 1440×900 | Estado/variante | `/games/today` | Mesmo de `2:233` com filtro `✓ Hoje` | → `/games`, `/games/table`, `/games/:slug` | Mesmos de `2:233` | 3 jogos ativos hoje | Validado |
| 25 | `2:4837` | Conectar ao MemCard · Conectado | 1440×900 | Estado/variante | `/connect/connected` | Mesmo de `2:154` + diagnóstico preenchido | → `/connect/connecting`, `/overview` | Mesmos de `2:154` | `✓ Conectado`, `Dados atualizados há 0 min` | Validado |
| 26 | `2:4974` | Conectar ao MemCard · Conectando | 1440×900 | Estado/variante | `/connect/connecting` | Mesmo de `2:154` + botão `Testando…` | Auto-avança (3000ms) → `/connect/connected` | Mesmos de `2:154` | `◌ Conectando`, `aria-busy="true"` | Validado |

## Diálogos / feedback modais (42/42 — Implementados e testados; registro completo 42/42)

Implementados em `desktop/src/features/dialogs/{DialogHost.tsx,actionDialogs.ts,feedbackDialogs.ts,registry.ts}`. Ver detalhes em [`screens/dialogs-action.md`](screens/dialogs-action.md) e [`screens/dialogs-feedback.md`](screens/dialogs-feedback.md).

### Ação e confirmação (21)

| # | Node ID | Frame | Dimensão | Status |
|---|---|---|---|---|
| 1 | `2:2810` | Diálogo · Verificar agora | 480×359 | Validado |
| 2 | `2:2826` | Diálogo · Scan manual | 480×378 | Validado |
| 3 | `2:2842` | Diálogo · Sincronizar agora | 480×378 | Validado |
| 4 | `2:2858` | Diálogo · Atualizar agente | 480×422 | Validado |
| 5 | `2:2875` | Diálogo · Baixar para testar | 480×397 | Validado |
| 6 | `2:2891` | Diálogo · Marcar como resolvido | 480×378 | Validado |
| 7 | `2:2907` | Diálogo · Restaurar save ativo | 480×465 | Validado |
| 8 | `2:2927` | Diálogo · Revisar diff do parser | 480×397 | Validado |
| 9 | `2:2943` | Diálogo · Criar atalhos .desktop | 480×378 | Validado |
| 10 | `2:2959` | Diálogo · Confirmar publicação | 480×378 | Validado |
| 11 | `2:2975` | Diálogo · Revisar limpeza | 480×503 | Validado |
| 12 | `2:2995` | Diálogo · Fixar versão | 480×359 | Validado |
| 13 | `2:3011` | Diálogo · Revogar acesso do token | 480×378 | Validado |
| 14 | `2:3027` | Diálogo · Revisar preferências | 480×378 | Validado |
| 15 | `2:3043` | Diálogo · Configurar WebDAV | 480×378 | Validado |
| 16 | `2:3059` | Diálogo · Ativar monitoramento de saves | 480×378 | Validado |
| 17 | `2:3075` | Diálogo · Revogar automação (Monitoramento) | 480×359 | Validado |
| 18 | `2:3091` | Diálogo · Ativar descoberta periódica | 480×378 | Validado |
| 19 | `2:3107` | Diálogo · Revogar automação (Descoberta) | 480×359 | Validado |
| 20 | `2:3123` | Diálogo · Ativar atualização automática do agente | 480×411 | Validado |
| 21 | `2:3139` | Diálogo · Revogar automação (Atualização) | 480×359 | Validado |

### Feedback, status e filtros (21)

| # | Node ID | Frame | Dimensão | Status |
|---|---|---|---|---|
| 22 | `2:3155` | Diálogo · ✓ Varredura solicitada | 480×206 | Validado |
| 23 | `2:3165` | Diálogo · ✓ Aplicação confirmada | 480×206 | Validado |
| 24 | `2:3173` | Diálogo · ✓ Conexão verificada | 480×206 | Validado |
| 25 | `2:3183` | Diálogo · × Token inválido | 480×206 | Validado |
| 26 | `2:3191` | Diálogo · × Servidor incompatível | 480×206 | Validado |
| 27 | `2:3199` | Diálogo · △ Rede local sem HTTPS | 480×206 | Validado |
| 28 | `2:3207` | Diálogo · Visualização de token | 480×206 | Validado |
| 29 | `2:3215` | Diálogo · △ Cofre do sistema não encontrado | 480×206 | Validado |
| 30 | `2:3223` | Diálogo · ⛨ Ação restrita | 480×206 | Validado |
| 31 | `2:3231` | Diálogo · ⛨ Restauração desabilitada | 480×206 | Validado |
| 32 | `2:3239` | Diálogo · ⛨ Ação desabilitada | 480×206 | Validado |
| 33 | `2:3247` | Diálogo · × Agente local com falha | 480×206 | Validado |
| 34 | `2:3255` | Diálogo · ✓ Detecção concluída | 480×206 | Validado |
| 35 | `2:3263` | Diálogo · ⛨ Feche o SRM antes de continuar | 480×206 | Validado |
| 36 | `2:3273` | Diálogo · Abrir o Steam ROM Manager | 480×206 | Validado |
| 37 | `2:3281` | Diálogo · Prévia da retenção | 480×206 | Validado |
| 38 | `2:3289` | Diálogo · Filtrar por plataforma | 480×187 | Validado |
| 39 | `2:3297` | Diálogo · Favoritos | 480×206 | Validado |
| 40 | `2:3305` | Diálogo · Filtrar por atividade | 480×187 | Validado |
| 41 | `2:3313` | Diálogo · Buscar jogo | 480×187 | Validado |
| 42 | `2:3323` | Diálogo · △ Celeste · Slot 1 | 480×244 | Validado |

## Analisados e excluídos (4)

| Node ID | Frame | Motivo |
|---|---|---|
| `2:3559` | `@confirmed` 70×33 | Botão "Aplicar" solto no canvas (variante de ação dos diálogos "Revisar preferências"); não é tela. Reproduzido dentro dos diálogos. |
| `2:3574` | `@confirmed` 70×33 | Botão "Aplicar" solto no canvas (variante de ação dos diálogos "Revisar preferências"); não é tela. Reproduzido dentro dos diálogos. |
| `23:2` | texto "a" 7×15 | Texto órfão no canvas, sem conteúdo de design. |
| `23:3` | texto "a" 7×15 | Texto órfão no canvas, sem conteúdo de design. |
