# PC e sincronização

Figma: arquivo `ErLKUiRggvPIDUJjZeUaYu`, frame `2:391` (1440×900).
Rota: `/pc-sync`.
Implementação: `desktop/src/features/pc-sync/{PcSyncPage.tsx,PcSyncPage.module.css}`, `components/{AgentCard,ConfiguredGamesCard,AutomationCard}.tsx`, `mocks/pcSyncData.ts`, `__tests__/PcSyncPage.test.tsx`.

## Resumo do frame

| Node ID | Rota | Componentes usados | Estados | Assets exportados | Interações / gatilhos de diálogo | Pendências |
|---|---|---|---|---|---|---|
| `2:391` | `/pc-sync` | `PageHeader`, `Panel`, `Button`, `LinkButton`, `Tag`, `AgentCard`, `ConfiguredGamesCard`, `AutomationCard` | Único estado (default); todas as 3 automações iniciam como `Desligado` | `desktop/src/assets/pc-sync/toggle-dot.svg` (12×12, círculo `#A8B9BA` do pill `@auto1/@auto2/@auto3`) | Ver tabela abaixo | Aplicação real de `automationEffect` ao confirmar diálogos de automação depende de edição compartilhada em `DialogHost` (fora do escopo desta tarefa). |

## Interações e gatilhos de diálogo

| Gatilho Figma | Elemento UI | Ação / Dialog ID | Observação |
|---|---|---|---|
| `@localscan` (`2:1407`) | Botão `Scan manual` | `openDialog("2:2826")` | Diálogo · Scan manual (`No PC local`) |
| `@sync` (`2:1412`) | Botão `Sincronizar agora` (accent) | `openDialog("2:2842")` | Diálogo · Sincronizar agora (`No PC local`) |
| `@agent` (`2:1417`) | Botão `Atualizar agente` | `openDialog("2:2858")` | Diálogo · Atualizar agente (`No PC local`) |
| `@agentfail` (`2:1422`) | Botão `Ver falha` | `openDialog("2:3247")` | `OPEN_OVERLAY 2:3247` — Diálogo · × Agente local com falha |
| `@go-conflicts` (`2:1449`) | Link `Abrir fila de conflitos` | `LinkButton to="/conflicts"` | Navega para `/conflicts` |
| `@auto1` (`2:1462`) | Pill `Monitoramento de saves: Desligado` | `openDialog("2:3059")` | Diálogo · Ativar monitoramento de saves |
| `@revokeauto1` (`2:1465`) | Botão `Revogar` (Monitoramento) | `openDialog("2:3075")` | Diálogo · Revogar automação (`Monitoramento de saves`) |
| `@auto2` (`2:1474`) | Pill `Descoberta periódica: Desligado` | `openDialog("2:3091")` | Diálogo · Ativar descoberta periódica |
| `@revokeauto2` (`2:1477`) | Botão `Revogar` (Descoberta) | `openDialog("2:3107")` | Diálogo · Revogar automação (`Descoberta periódica`) |
| `@auto3` (`2:1486`) | Pill `Atualização automática do agente: Desligado` | `openDialog("2:3123")` | Diálogo · Ativar atualização automática do agente |
| `@revokeauto3` (`2:1489`) | Botão `Revogar` (Atualização) | `openDialog("2:3139")` | Diálogo · Revogar automação (`Atualização automática do agente`) |

## Notas de validação visual

- Screenshot local: `/tmp/shots/pc-sync.png` (1440×900, tema escuro).
- Sem divergências P0/P1/P2 na área de conteúdo da página em relação ao Figma `2:391`.
- P3 (fora de escopo, shell compartilhado): rodapé da `Sidebar` exibe o botão `Janela de 1100 × 700` que não aparece no frame `2:391`.
- **Mudança compartilhada recomendada (não aplicada):** `actionDialogs.ts` já declara `automationEffect` nos nós `2:3059`, `2:3075`, `2:3091`, `2:3107`, `2:3123` e `2:3139`, mas `DialogHost.tsx` ainda não aplica esse efeito a um estado compartilhado. Quando conectado ao provider/estado compartilhado, os pills `@auto1/@auto2/@auto3` poderão alternar visualmente entre `Desligado` e `Ligado`.
- Nenhuma cor hardcoded nem URL temporária do Figma; 100% dos estilos usam variáveis de `tokens.css`.
