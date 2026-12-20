# Inventário de componentes — MemCard Desktop

Componentes compartilhados e padrões recorrentes extraídos do arquivo Figma `ErLKUiRggvPIDUJjZeUaYu` e implementados em `desktop/src/`.

## Layout / Shell (`desktop/src/layouts/`)

| Componente | Arquivo | Finalidade e variantes | Tokens / dimensões principais | Telas |
|---|---|---|---|---|
| `AppShell` | `src/layouts/AppShell.tsx` | Estrutura da janela desktop (`Sidebar` + `Topbar` + área rolável) e `DialogProvider` dentro do `RouterProvider`. Lê `session` e `profileLabel` via `useMatches()`. | `--sidebar-width` (`256px` / `224px`), `--topbar-height` (`64px`), `--page-padding` (`24px 32px` / `20px`), `gap: 16px` | Todas (26/26) |
| `Sidebar` | `src/layouts/Sidebar.tsx` | Navegação lateral fixa em grupos (`CATÁLOGO`, `INTEGRAÇÕES`, `SISTEMA`), badge de conflitos (`2`), alternância de tema e modo compacto `1100×700`/`1440×900`. Ícones via `mask-image` com `currentColor`. | `--surface-sidebar`, `--surface-selection`, `--border-selection`, `--border-default`, `min-height: 24px` no rodapé | Todas (26/26) |
| `Topbar` | `src/layouts/Topbar.tsx` | Barra superior com URL do servidor, tag de estado de sessão (clicável ou estática nos fluxos Connect), frescor dos dados e rótulo de papel/perfil (`Administrador` ou `Somente leitura`). | `--surface-topbar`, `--topbar-padding-x`, `--topbar-gap`, `--border-default`, `min-height: 24px` no link de status | Todas (26/26) |

## Primitivos de UI (`desktop/src/components/ui/`)

| Componente | Arquivo | Variantes / props | Estados | Tokens / dimensões | Telas onde aparece |
|---|---|---|---|---|---|
| `Button` / `LinkButton` | `src/components/ui/Button.tsx` | `tone`: `"default" \| "warning" \| "accent"` | default, disabled (`opacity: 0.5`), focus-visible global | `--surface-button`, `--surface-warning-action`, `--surface-accent`, `--text-on-accent`, `--radius-sm` (`6px`), `11px` SemiBold, `min-height: 24px` (warning) | Todas exceto detalhe sem ação |
| `Tag` | `src/components/ui/Tag.tsx` | `tone`: `"neutral" \| "success" \| "warning" \| "panel" \| "selection"` | estático | `--surface-tag`/`success`/`warning`/`panel`/`selection`, `--radius-sm` (`6px`), `padding: 4px 8px`, `11px` SemiBold | Todas (26/26) |
| `Panel` | `src/components/ui/Panel.tsx` | `className?` | estático | `--surface-panel`, `--border-default` (`1px`), `--radius-lg` (`10px`), `padding: 16px`, `gap: 6px` | Todas (26/26) |
| `PageHeader` | `src/components/ui/PageHeader.tsx` | `eyebrow`, `title`, `subtitle?` | estático | eyebrow JetBrains Mono `10px/14px` (`white-space: pre`), título Inter Bold `32px/44px`, subtítulo `13px/18px` | Todas (26/26) |

## Modal / Diálogos (`desktop/src/features/dialogs/`)

| Componente | Arquivo | Variantes / capacidades | Acessibilidade | Tokens / dimensões | Cobertura |
|---|---|---|---|---|---|
| `DialogHost` | `src/features/dialogs/DialogHost.tsx` | 42 specs (`21` em `actionDialogs.ts` + `21` em `feedbackDialogs.ts`): badge de escopo, eyebrow, título, descrição, blocos (`section`, `lines` primary/secondary, `mono`, `keyValue`, `bullets`, `code`, `callout`, `searchPreview`, `text`), confirmação forte (`Hollow Knight`), ações `close` / `openDialog` / `navigate`. | `role="dialog"`, `aria-modal="true"`, `aria-labelledby`, `aria-describedby`, `Escape`, clique no backdrop, foco preso (`Tab`/`Shift+Tab`), restauração de foco, `key={openId}` | `480px`, `padding: 20px 22px`, `--radius-xl` (`12px`), `--shadow-dialog`, `--surface-scrim`, `--border-focus` | 42/42 diálogos |

## Componentes de feature reutilizados dentro de cada área

- **Overview (`src/features/overview/components/`)**: `ConnectionBanner`, `ServerHeroCard`, `ScannerAlertBanner`, `OperationsRow`, `DevicesAndStorageRow`, `ConnectionStatesRow`, `ProgressBar`.
- **Connect (`src/features/connect/components/`)**: `CredentialsPanel`, `DiagnosticsPanel`, `SecretStoragePanel`.
- **Conflicts (`src/features/conflicts/components/`)**: `ConflictInbox`, `CandidateCard`, `DecisionPanel`.
- **Games (`src/features/games/components/`)**: `GamesToolbar`, `GameCard`, `GamesTable`, `SafeLibraryNotice`, `VersionTimeline`.
- **PC Sync (`src/features/pc-sync/components/`)**: `AgentCard`, `ConfiguredGamesCard`, `AutomationCard`.
- **Steam e SRM (`src/features/steam-srm/components/`)**: `SetupStepRow`, `PublishResultsTable`.
- **Storage (`src/features/storage/components/`)**: `TaskQueuePanel`, `RetentionPanel`, `SpaceTypesPanel`.
- **Settings (`src/features/settings/components/`)**: `SessionRolePanel`, `ApiTokensPanel`, `DevicesPrefsRow`, `ActionHistoryPanel`.
