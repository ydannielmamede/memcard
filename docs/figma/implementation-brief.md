# Brief de implementação (para agentes) — MemCard Desktop frontend

Plano mestre: `plan/frontend-desktop.md` (leia as seções 3, 8, 9 e 11). Figma: arquivo `ErLKUiRggvPIDUJjZeUaYu` (MCP `figma_figma`, já autenticado). **Figma é a fonte de verdade.** Nada de APIs/backend/DB: dados mockados determinísticos, estado local em memória.

## Já existe (não recriar)
- Projeto `desktop/` (Tauri 2 + React 19 + TS strict + Vite + CSS Modules). Comandos (rodar em `/home/dannielmamede/memcard/desktop`): `npm run typecheck`, `npm test`, `npm run build`.
- Tokens: `src/styles/tokens.css` (variáveis CSS `--surface-*`, `--text-*`, `--border-*`, `--font-sans/--font-mono`, tema escuro padrão, claro via `[data-theme="light"]`). **Use sempre os tokens**, nunca hex solto, a não ser que o Figma aplique cor sem variável (registre no seu relatório).
- Shell: `src/layouts/{AppShell,Sidebar,Topbar,navigation,topbarStates}` (sidebar 256px + topbar 64px + área rolável com padding 24×32 e gap 16). Páginas renderizam só o conteúdo de `Página` (cabeçalho + conteúdo).
- UI base: `src/components/ui/{Button,LinkButton,Tag,Panel,PageHeader}`.
- Rotas: `src/app/router.tsx` já aponta para os stubs em `src/features/<área>/*Page.tsx` (você substitui o stub; as props `variant` já são passadas pelo router).
- Diálogos: `useDialog().openDialog("<node id do frame de diálogo>")` (`src/app/providers/Dialogs.tsx`). IDs dos diálogos = node IDs Figma (ex.: `"2:2810"`). O agente de diálogos implementa o conteúdo; **você só chama `openDialog` nos gatilhos corretos** (veja `get_interaction_context`: ações `CONDITIONAL`/`OPEN_OVERLAY`/`NAVIGATE_TO`). Lista: `docs/figma/screen-inventory.md`.
- Preferências visuais: `useUiPrefs()` (tema, compacto).
- Screenshots locais: `node desktop/scripts/shot.mjs [--size 1440x900] [--theme dark|light] [--compact] /rota=/tmp/shots/<nome>.png` (sobe o Vite sozinho; rode a partir de `/home/dannielmamede/memcard`; funciona no sandbox). Depois leia o PNG (`read_file`) e compare lado a lado com o screenshot do Figma.

## Método por tela (obrigatório)
1. `get_design_context` do frame (**antes**, carregue a skill: `read_resource skill://figma/figma-design-to-code/SKILL.md`; ao chamar a ferramenta passe `skillNames: "resource:figma-design-to-code"`, `clientFrameworks: "react"`, `clientLanguages: "typescript,css"`, `sessionId: "0d84dd9e-b5be-4cde-9877-202bb366c08f"`, `fileKey: "ErLKUiRggvPIDUJjZeUaYu"`). A saída grande é salva em arquivo — leia com `read_file` (não use `cat`/`grep` com caminhos do `.system_generated`; o screenshot vem como `media_0.png` ao lado). Se vier “sparse”, consulte os nós filhos.
2. `get_interaction_context` do frame: define navegação e gatilhos de diálogo/estado.
3. Assets (SVG/imagens): baixe com `curl -sSfL` da URL temporária para `desktop/src/assets/<área>/…` (nomes claros, sem duplicar). Isso requer rede: rode **só o curl** com `BypassSandbox: true`. Nunca deixe URLs do Figma no código.
4. Traduza o código React+Tailwind do MCP para CSS Modules + tokens; Flexbox/Grid, sem posicionamento absoluto desnecessário; componentes pequenos (<800 linhas por arquivo, funções <50 linhas), props tipadas, sem `any`.
5. Dados em `src/features/<área>/mocks/*.ts` (tipados, determinísticos, com o conteúdo real do Figma — não invente textos).
6. Interações locais: abrir diálogos, alternar abas/filtros, selecionar, buscar/filtrar mocks, estados de loading simulado etc. conforme o protótipo. Acessível por teclado (`button`/`a` reais, `:focus-visible` já global, `aria-*` quando aplicável).
7. Valide: screenshot local no tamanho do frame (1440×900; 1100×700 para frame compacto) vs. screenshot do Figma. Corrija divergências P0/P1/P2 (geometria, tipografia, cores, ícones). Itere até ficar visualmente igual.
8. Teste: ao menos um teste Vitest + React Testing Library por página/variante (renderiza, conteúdo-chave, navegação/gatilho principal). `npm run typecheck && npm test` devem passar.

## Regras de convivência (outros agentes trabalham em paralelo)
- Você é dono **apenas** das suas pastas listadas na sua tarefa. Componentes novos específicos ficam na sua pasta `src/features/<área>/components/`.
- Arquivos compartilhados (`components/ui/*`, `styles/*`, `layouts/*`, `router.tsx`, `navigation.ts`): **só edições pontuais com `edit_file`** (nunca reescrever o arquivo inteiro), apenas aditivas (novas props/variantes/tokens) e compatíveis com os usos existentes. Novo componente reutilizável por várias telas: crie arquivo novo em `components/ui/` com nome único. Se precisar de token novo (cor/variável Figma ausente), acrescente ao fim de `tokens.css` com comentário do nome da variável Figma.
- Não toque nas pastas de outros agentes. Não crie rotas novas além das existentes sem avisar (o orquestrador já mapeou as rotas); se faltar algo, relate no seu resultado final.
- Não rode `git commit/push`. Não instale dependências sem necessidade (se for indispensável, avise).
- Não use `localStorage` exceto o tema já existente.

## Entregáveis do seu relatório final (curto)
- Frames implementados (node ID → rota) e status de validação visual (aprovado/pendente) com caminho dos screenshots locais e divergências restantes (P0–P3).
- Escreva suas notas em `docs/figma/screens/<sua-área>.md` (tabela: node ID, componentes usados, estados, assets exportados + caminho local, interações/gatilhos de diálogo, pendências). Não edite os outros docs de `docs/figma/` (o orquestrador consolida).
- Pendências/ambiguidades e qualquer edição feita em arquivos compartilhados.
