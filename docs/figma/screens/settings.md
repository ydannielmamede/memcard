# Configurações e segurança (`2:707`, `2:2478`)

| Campo | Detalhe |
| --- | --- |
| **Node ID → Rota** | `2:707` → `/settings` (`variant="default"`) · `2:2478` → `/settings/read-only` (`variant="read-only"`) |
| **Componente** | `desktop/src/features/settings/SettingsPage.tsx` (`SessionRolePanel`, `ApiTokensPanel`, `DevicesPrefsRow`, `ActionHistoryPanel`) |
| **Mocks** | `desktop/src/features/settings/mocks/settingsData.ts` |
| **Estilos** | `desktop/src/features/settings/SettingsPage.module.css` (somente tokens de `tokens.css`) |
| **Componentes compartilhados usados** | `PageHeader`, `Panel`, `Tag` (`neutral`), `Button`, `LinkButton`, `useDialog` |
| **Estados** | `default` (`Administrador`): ações ativas com `--surface-button`. `read-only` (`Somente leitura`): banner de alerta `--surface-alert`, painel de papel atualizado e ações administrativas com ícone `⛨` em tom restrito (`--surface-tag` / `--text-secondary`). |
| **Assets exportados** | Nenhum asset único no conteúdo da página (todos os SVGs do frame pertencem à Sidebar/Topbar já implementadas em `src/layouts/`) |
| **Interações / Gatilhos** | `Ver como somente leitura` (`@go-readonly`): `<LinkButton to="/settings/read-only">`. `Voltar à visão de Administrador` (`@go-security`): `<LinkButton to="/settings">`. Em `default`: `Revogar` (`@revoke`, 2 tokens) → `openDialog("2:3011")`; `Revisar preferências` (`@prefs`) → `openDialog("2:3027")`. Em `read-only`: `⛨ Revogar` e `⛨ Revisar preferências` (`@permrole`) → `openDialog("2:3223")`. |
| **Validação visual** | Aprovado — screenshots locais `/tmp/shots/settings.png` e `/tmp/shots/settings-read-only.png` (1440×900) comparados com `media_0.png` de `2:707` e `2:2478`. |
| **Divergências / Pendências** | **P1 (shell compartilhado)**: em `/settings/read-only` (`2:2478`), a `Topbar` deve exibir `"Rafa Lima  ·  Somente leitura"` (variável Figma `VariableID:2:4768`), mas `src/layouts/topbarStates.ts` exporta `profileLabel` fixo (`"Rafa Lima  ·  Administrador"`). Recomenda-se suporte a `handle.role` / contexto de papel no `AppShell`/`Topbar`/`router.tsx`. **P2 (registro de diálogo)**: ID `2:3223` (restrição de permissão Somente leitura) ainda não está em `desktop/src/features/dialogs/feedbackDialogs.ts`; `DialogHost` exibe fallback com `data-dialog-id="2:3223"`. **Decisão de UX/a11y**: o Figma mapeia `@permrole` em `ON_CLICK` e `ON_HOVER` para o overlay `2:3223`; implementamos somente `onClick` para evitar abertura acidental de modal/armadilha de foco ao passar o mouse. **Nota de layout**: `Dispositivos conhecidos` e `Preferências` usam `align-items: center` conforme o frame Figma (`2:1722` / `2:2591`). |
