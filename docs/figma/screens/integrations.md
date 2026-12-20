# Outras integrações (`2:549`)

| Campo | Detalhe |
| --- | --- |
| **Node ID → Rota** | `2:549` → `/integrations` |
| **Componente** | `desktop/src/features/integrations/IntegrationsPage.tsx` |
| **Mocks** | `desktop/src/features/integrations/mocks/integrationsData.ts` |
| **Estilos** | `desktop/src/features/integrations/IntegrationsPage.module.css` (somente tokens de `tokens.css`) |
| **Componentes compartilhados usados** | `PageHeader`, `Panel`, `Tag` (`success`, `neutral`), `Button`, `LinkButton`, `useDialog` |
| **Estados** | Único estado (`default`): painel `Conexões opcionais` com 3 linhas (`RetroArch`, `WebDAV`, `Android`) |
| **Assets exportados** | Nenhum asset único no conteúdo da página (todos os SVGs do frame pertencem à Sidebar/Topbar já implementadas em `src/layouts/`) |
| **Interações / Gatilhos** | `RetroArch` → `Consultar` (`@go-games`): `<LinkButton to="/games">`. `WebDAV` → `Configurar` (`@webdav`): `openDialog("2:3043")` (no modo somente leitura do protótipo Figma, a condicional `VariableID:2:4767` abre `2:3223`). `Android` → `Consultar` (`@go-security`): `<LinkButton to="/settings">`. |
| **Validação visual** | Aprovado — screenshot local `/tmp/shots/integrations.png` (1440×900) comparado com `media_0.png` de `2:549`. |
| **Divergências / Pendências** | **P3**: Ação de linha (`--surface-selection` / `--text-accent`, padding `4px 8px`) aplicada via classe local `.selectionAction` sobre `Button`/`LinkButton` para não alterar `components/ui/Button.tsx` (pode virar variante `tone="selection"` compartilhada se outras telas precisarem). **Shell**: `Topbar` `@profile` é condicional no protótipo (`2:4791`), não cabeado nesta fatia. Sem suporte dinâmico ao modo somente leitura global nesta rota (depende de estado compartilhado de papel). |
