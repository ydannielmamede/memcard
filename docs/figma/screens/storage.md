# Armazenamento e tarefas (`2:628`)

| Campo | Detalhe |
| --- | --- |
| **Node ID → Rota** | `2:628` → `/storage` |
| **Componente** | `desktop/src/features/storage/StoragePage.tsx` (`TaskQueuePanel`, `RetentionPanel`, `SpaceTypesPanel`) |
| **Mocks** | `desktop/src/features/storage/mocks/storageData.ts` |
| **Estilos** | `desktop/src/features/storage/StoragePage.module.css` (somente tokens de `tokens.css`) |
| **Componentes compartilhados usados** | `PageHeader`, `Panel`, `Tag` (`neutral`), `Button` (`default`, `accent`), `useDialog` |
| **Estados** | Único estado (`default`): `Fila de tarefas` (4 linhas + barra de progresso), `Retenção de versões` (`3,2 GB`, superfície `--surface-server`), `O que ocupa espaço` (5 tipos de dados) |
| **Assets exportados** | Nenhum asset único no conteúdo da página (todos os SVGs do frame pertencem à Sidebar/Topbar já implementadas em `src/layouts/`) |
| **Interações / Gatilhos** | `Simular retenção` (`@simulate`): `openDialog("2:3281")`. `Revisar limpeza` (`@clean`): `openDialog("2:2975")` (condicional `VariableID:2:4767` para `2:3223` no protótipo Figma). |
| **Validação visual** | Aprovado — screenshot local `/tmp/shots/storage.png` (1440×900) comparado com `media_0.png` de `2:628`. |
| **Divergências / Pendências** | **P2 (registro de diálogo)**: ID `2:3281` (`Simular retenção`) ainda não está registrado em `desktop/src/features/dialogs/feedbackDialogs.ts`; `DialogHost` exibe fallback com `data-dialog-id="2:3281"` até a integração dos diálogos de feedback. **P3 (Figma)**: a barra de progresso de `Snapshot do catálogo` tem texto `64%`, mas no frame Figma (`2:1651`) a largura é fixa `384px` (~35,4% do trilho de `1086px`); mantivemos `width: 384px; max-width: 100%` para fidelidade visual exata e `aria-valuenow={64}`. **P3**: `Topbar` `@profile` é condicional no protótipo (`2:4794`), fora do escopo desta fatia. |
