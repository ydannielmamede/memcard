# Diálogos de Feedback, Status e Filtros (Wave 2)

Figma: arquivo `ErLKUiRggvPIDUJjZeUaYu` — frames de 480 px (`2:3155` a `2:3323`).  
Implementação: `desktop/src/features/dialogs/feedbackDialogs.ts`, extensões aditivas em `types.ts`, `DialogHost.tsx` e `DialogHost.module.css`.  
Testes: `desktop/src/features/dialogs/__tests__/FeedbackDialogs.test.tsx`.

## Arquitetura comum

- Card modal `480px` reutilizando integralmente o `DialogHost` da Wave 1 (`padding: 20px 22px`, `gap: 12px`, `border: 1px solid var(--border-default)`, `border-radius: 12px`, `box-shadow: 0 12px 32px 0 #00000073`).
- Badge de escopo (`No servidor`, `No PC local`, `MemCard · Simulação`, `Dentro do Steam ROM Manager`): sempre em `var(--surface-selection)` + `var(--text-accent)` (idêntico ao Figma em todos os 21 frames, inclusive diálogos de erro, aviso e restrição).
- Título: Inter Bold `23px / 33px` (`var(--text-primary)`) com glifos Unicode literais (`✓`, `×`, `△`, `⛨`) no próprio título, exatamente como no Figma.
- Corpo:
  - Parágrafo único: `description` (`13px / 19px`, `var(--text-secondary)`).
  - Múltiplas linhas (`2:3255` e `2:3323`): bloco `lines` com `tone: "secondary"` (`13px / 19px`, `var(--text-secondary)`, `gap: 0`).
- Rodapé: botões alinhados à direita (`gap: 8px`, `8px 14px`, raio `8px`, `12px` SemiBold).
  - CTAs primários (`Ver fila`, `Ir à visão geral`, `Confirmar SRM fechado`, `Abrir Hollow Knight`): tom `accent`.
  - CTAs de filtro (`Filtrar por PC`, `Mostrar favoritos`, `Mostrar atividade de hoje`): tom `default` (conforme Figma).
- Registro completo: **42 / 42** diálogos registrados (`21` de ação em `actionDialogs.ts` + `21` de feedback/filtro em `feedbackDialogs.ts`).

## Assets

Nenhum SVG ou imagem raster foi retornado pelo Figma para estes 21 diálogos; todos os símbolos (`✓`, `×`, `△`, `⛨`, `·`) são glifos Unicode literais no texto.

## Catálogo (21 diálogos)

| Node ID | Título | Escopo | Tom semântico | Corpo | Ações (`figmaName` → efeito) |
|---|---|---|---|---|---|
| `2:3155` | ✓ Varredura solicitada | No servidor | `success` | A tarefa foi incluída na fila. Acompanhe o progresso em Armazenamento e tarefas. | `Voltar` (`@close` → close), `Ver fila` (`@go-storage` → `/storage`, accent) |
| `2:3165` | ✓ Aplicação confirmada | MemCard · Simulação | `success` | Você concluiu a etapa de revisão. Neste protótipo, nenhuma ação é executada no computador ou servidor. | `Fechar` (`@close` → close) |
| `2:3173` | ✓ Conexão verificada | No servidor | `success` | API v1.8.4 · HTTPS válido · Rafa Lima · Administrador. Escopos disponíveis: readonly, scan e agent. | `Voltar` (`@close` → close), `Ir à visão geral` (`@go-home` → `/overview`, accent) |
| `2:3183` | × Token inválido | No servidor | `error` | O servidor rejeitou a credencial. Gere ou copie um token válido e teste novamente. Nenhum segredo aparece neste aviso. | `Fechar` (`@close` → close) |
| `2:3191` | × Servidor incompatível | No servidor | `error` | A API encontrada é v0.9. O cliente precisa de v1.8 ou superior. Atualize o servidor, depois teste novamente. | `Fechar` (`@close` → close) |
| `2:3199` | △ Rede local sem HTTPS | No servidor | `warning` | A conexão não é criptografada. Configure HTTPS no servidor antes de enviar um token real. | `Fechar` (`@close` → close) |
| `2:3207` | Visualização de token | No PC local | `info` | Exemplo de valor fictício: mc_exemplo_sem_acesso. Um token real só deve ser revelado sob demanda e nunca é incluído em erros. | `Fechar` (`@close` → close) |
| `2:3215` | △ Cofre do sistema não encontrado | No PC local | `warning` | Use uma senha mestra para proteger os segredos locais ou habilite o cofre do Linux antes de continuar. | `Fechar` (`@close` → close) |
| `2:3223` | ⛨ Ação restrita | No servidor | `restricted` | Seu papel é Somente leitura. Solicite a um administrador a mudança ou a execução da ação. | `Fechar` (`@close` → close) |
| `2:3231` | ⛨ Restauração desabilitada | No servidor | `restricted` | A política segura bloqueia a substituição do save ativo. Baixe uma cópia para testar. | `Fechar` (`@close` → close) |
| `2:3239` | ⛨ Ação desabilitada | No servidor | `restricted` | A sessão não está ativa. Reconecte-se antes de enviar comandos ao servidor. | `Fechar` (`@close` → close) |
| `2:3247` | × Agente local com falha | No PC local | `error` | O agente não conseguiu ler a pasta de Stardew Valley. Verifique as permissões da pasta; os saves continuam intactos. | `Fechar` (`@close` → close) |
| `2:3255` | ✓ Detecção concluída | No PC local | `success` | `lines` (secondary): `Steam: ~/.local/share/Steam` / `SRM: ~/.local/bin/steam-rom-manager` | `Fechar` (`@close` → close) |
| `2:3263` | ⛨ Feche o SRM antes de continuar | No PC local | `restricted` | O parser e os atalhos ficam bloqueados enquanto o SRM estiver aberto. Feche o SRM e verifique novamente. | `Voltar` (`@close` → close), `Confirmar SRM fechado` (`@go-srmready` → `/steam-srm/closed`, accent) |
| `2:3273` | Abrir o Steam ROM Manager | Dentro do Steam ROM Manager | `info` | No aplicativo, abra o parser MemCard e use Parse e Save to Steam manualmente. O protótipo não abre aplicativos externos. | `Fechar` (`@close` → close) |
| `2:3281` | Prévia da retenção | No servidor | `info` | Isto afetaria 142 versões e liberaria 3,2 GB. Saves ativos, versões fixadas e snapshots ficam intactos. A simulação não remove arquivos. | `Fechar` (`@close` → close) |
| `2:3289` | Filtrar por plataforma | No servidor | `default` | Plataformas disponíveis: PC, Switch, N64, RetroArch e Android. | `Fechar` (`@close` → close), `Filtrar por PC` (`Aplicar filtro` → `/games/platform-pc`, default) |
| `2:3297` | Favoritos | No servidor | `default` | Consulte os jogos marcados como favoritos. Nenhum save será alterado. | `Fechar` (`@close` → close), `Mostrar favoritos` (`Aplicar filtro` → `/games/favorites`, default) |
| `2:3305` | Filtrar por atividade | No servidor | `default` | Opções de atividade: hoje, últimos 7 dias e sem atividade recente. | `Fechar` (`@close` → close), `Mostrar atividade de hoje` (`Aplicar filtro` → `/games/today`, default) |
| `2:3313` | Buscar jogo | No servidor | `default` | Exemplo: Hollow Knight. A busca consulta apenas o catálogo. | `Voltar` (`@close` → close), `Abrir Hollow Knight` (`@go-detail` → `/games/hollow-knight`, accent) |
| `2:3323` | △ Celeste · Slot 1 | No servidor | `warning` | `lines` (secondary): `Aurora · 19 dez, 12:30 · 28 KB` / `Switch da sala · 19 dez, 12:54 · 29 KB` / `Use a comparação para decidir; nenhum save será modificado automaticamente.` | `Fechar` (`@close` → close) |

## Valores sem variável em `tokens.css`

Nenhum novo valor literal foi adicionado. Os 3 já documentados na Wave 1 (`DialogHost.module.css`) permanecem:
- Card `border-radius: 12px`
- Card `box-shadow: 0 12px 32px 0 #00000073`
- Backdrop scrim `rgba(0, 0, 0, 0.55)`

## Alterações aditivas em arquivos compartilhados da pasta `dialogs/`

- `types.ts`: adicionada prop opcional `tone?: "primary" | "secondary"` no bloco `{ kind: "lines" }`.
- `DialogHost.tsx` / `DialogHost.module.css`: classe `.lineItemSecondary` (`color: var(--text-secondary)`) aplicada apenas quando `block.tone === "secondary"`. Nenhuma mudança de comportamento ou estilo nos 21 diálogos da Wave 1.

## Pendências

- **Glifo `⛨`**: no Figma (Linux/fallback), o caractere Unicode `⛨` renderiza como escudo com cruz; em sistemas com fontes diferentes o glifo pode variar levemente. Mantido literal conforme o design.
- **Tom semântico vs. visual do badge**: `DialogSpec.tone` está preenchido com o tom semântico (`success`/`error`/`warning`/`restricted`/`info`/`default`), porém `DialogHost` mantém intencionalmente o estilo do Figma (`surface-selection` + `text-accent` no badge `Escopo`, `text-primary` no título).
