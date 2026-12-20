# Mapa de navegação — MemCard Desktop

Extraído de `get_interaction_context` no arquivo Figma `ErLKUiRggvPIDUJjZeUaYu` e refletido em `desktop/src/app/router.tsx`, `src/layouts/navigation.ts` e `src/features/dialogs/{actionDialogs,feedbackDialogs}.ts`.

## Fluxo principal (Mermaid)

```mermaid
flowchart LR
  subgraph Shell["Sidebar persistente"]
    N0["/connect"]
    N1["/overview"]
    N2["/games"]
    N3["/conflicts"]
    N4["/pc-sync"]
    N5["/steam-srm"]
    N6["/integrations"]
    N7["/storage"]
    N8["/settings"]
  end

  N1 -->|/overview/offline| OV_OFF["Modo offline"]
  N1 -->|/overview/expired| OV_EXP["Sessão expirada"]
  N1 -->|openDialog 2:2810| D_SCAN["Verificar agora"]
  D_SCAN -->|Aplicar| D_SCANRES["2:3155 Varredura solicitada"]
  D_SCANRES -->|Ver fila| N7

  N0 -->|Testar conexão| C_ING["/connect/connecting"]
  C_ING -->|AFTER_DELAY 3s| C_OK["/connect/connected"]
  C_OK -->|Ir à visão geral| N1

  N2 -->|Tabela| G_TAB["/games/table"]
  N2 -->|2:3289 Filtrar por PC| G_PC["/games/platform-pc"]
  N2 -->|2:3297 Favoritos| G_FAV["/games/favorites"]
  N2 -->|2:3305 Atividade hoje| G_DAY["/games/today"]
  N2 -->|Card / Linha| G_DET["/games/:slug"]
  G_DET -->|2:2995 Fixar| D_DONE["2:3165 Aplicação confirmada"]

  N3 -->|Ver restauração bloqueada| CF_BLK["/conflicts/restore-blocked"]
  CF_BLK -->|2:3231 Restaurar| D_RES["Restauração desabilitada"]
  N3 -->|2:2875 / 2:2891 / 2:2907| D_DONE

  N4 -->|Abrir fila de conflitos| N3
  N4 -->|2:2826 / 2:2842 / 2:2858 / 2:3059-2:3139| D_DONE

  N5 -->|Verificar novamente| SRM_OK["/steam-srm/closed"]
  N5 -->|2:3263 Feche o SRM| SRM_OK
  SRM_OK -->|2:2927 / 2:2943 / 2:2959| D_DONE

  N6 -->|Consultar RetroArch| N2
  N6 -->|Consultar Android| N8
  N6 -->|2:3043 WebDAV| D_DONE

  N7 -->|2:2975 Revisar limpeza| D_DONE
  N8 -->|Ver como somente leitura| S_RO["/settings/read-only"]
  S_RO -->|2:3223 Ação restrita| D_LOCK["Ação restrita"]
```

## Conexões explícitas vs. inferidas / decisões de UX

| Origem | Ação | Destino | Tipo |
|---|---|---|---|
| Sidebar (`nav0`–`nav8`) | Clique no item | Rotas principais `/connect`..`/settings` | Explícita (Figma) |
| Topbar `@status` | Clique fora de `/connect*` | `/connect` (estático nos 3 frames Connect) | Explícita (Figma) |
| `/overview` | `Verificar agora` → `Aplicar` → `Ver fila` | `2:2810` → `2:3155` → `/storage` | Explícita (Figma) |
| `/connect` | `Testar conexão` → delay 3000ms | `/connect/connecting` → `/connect/connected` | Explícita (`AFTER_DELAY`) |
| `/games` | Toolbar `⌕` / filtros / `☷ Tabela` | Diálogos `2:3313`, `2:3289`, `2:3297`, `2:3305` → rotas variantes | Explícita (Figma) |
| `/games/:slug` | `← Voltar aos jogos` / `◇ Fixar` | `/games` / `2:2995` (ou `2:3223` em `readOnly`) | Explícita (Figma) |
| `/conflicts` | `Celeste` / ações / `Ver restauração bloqueada` | `2:3323`, `2:2875`, `2:2891`, `2:2907` / `/conflicts/restore-blocked` | Explícita (Figma) |
| `/pc-sync` | `Scan` / `Sync` / `Atualizar` / `Ver falha` / `Automações` | `2:2826`, `2:2842`, `2:2858`, `2:3247`, `2:3059`–`2:3139` | Explícita (Figma) |
| `/steam-srm` | `Detectar` / `Verificar novamente` / `Parser` / `Abrir SRM` / `Atalhos` / `Publicar` | `2:3255`, `/steam-srm/closed`, `2:3263`/`2:2927`, `2:3273`, `2:2943`, `2:2959` | Explícita (Figma) |
| `/integrations` | `Consultar` (RetroArch/Android) / `Configurar` (WebDAV) | `/games`, `/settings`, `2:3043` | Explícita (Figma) |
| `/storage` | `Simular retenção` / `Revisar limpeza` | `2:3281`, `2:2975` | Explícita (Figma) |
| `/settings` | `Ver como somente leitura` / `Revogar` / `Preferências` | `/settings/read-only`, `2:3011`, `2:3027` (em RO: `2:3223`) | Explícita (Figma) |
| Triggers `ON_HOVER` em modais (`@perm`, `@permrestore`, `@permrole`) | Apenas `onClick` abre modal | `2:3239`, `2:3231`, `2:3223` | Adaptação de UX/a11y (evita armadilha de foco em hover) |
| Sidebar rodapé | Alternar tema / modo compacto | `data-theme` / `data-compact` em memória (`memcard.theme` salvo em `localStorage`) | Preferência visual local |
| `/games/slug-inexistente` | Fallback de rota | Painel `Jogo não encontrado` com link `/games` | Fallback local defensivo |
