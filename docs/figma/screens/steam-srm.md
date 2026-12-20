# Steam e SRM

Figma: arquivo `ErLKUiRggvPIDUJjZeUaYu`, frames `2:470` (default / SRM aberto) e `2:2270` (SRM fechado), ambos 1440×900.
Rotas: `/steam-srm` (`variant="default"`) e `/steam-srm/closed` (`variant="srm-closed"`).
Implementação: `desktop/src/features/steam-srm/{SteamSrmPage.tsx,SteamSrmPage.module.css}`, `components/{SetupStepRow,PublishResultsTable}.tsx`, `mocks/steamSrmData.ts`, `__tests__/SteamSrmPage.test.tsx`.

## Resumo dos frames

| Node ID | Rota | Componentes usados | Estados | Assets exportados | Interações / gatilhos de diálogo | Pendências |
|---|---|---|---|---|---|---|
| `2:470` | `/steam-srm` | `PageHeader`, `Panel`, `Button`, `LinkButton`, `Tag`, `SetupStepRow`, `PublishResultsTable` | `variant="default"` (Etapa 02 `△ Bloqueada`, Etapa 03 `○ Pendente`) | Nenhum asset exclusivo da página (apenas ícones do shell) | `@detect` → `2:3255`, `@go-srmready` → `/steam-srm/closed`, `@parser` → `2:3263` (bloqueio SRM aberto), `@opensrm` → `2:3273`, `@desktop` → `2:2943`, `@publish` → `2:2959` | Confirmar se no protótipo `@desktop`/`@publish` também devem abrir `2:3263` quando SRM está aberto (atualmente abrem `2:2943` e `2:2959` diretamente para permitir inspeção de ambos os diálogos). |
| `2:2270` | `/steam-srm/closed` | Mesmos componentes | `variant="srm-closed"` (Etapa 02 `✓ Concluída`, Etapa 03 `◌ Em andamento`) | Nenhum asset exclusivo da página (apenas ícones do shell) | `@detect` → `2:3255`, `@go-steam` → `/steam-srm`, `@parser` → `2:2927` (diff do parser liberado), `@opensrm` → `2:3273`, `@desktop` → `2:2943`, `@publish` → `2:2959` | Nenhuma. |

## Diferenças exatas entre variantes

- **Etapa 02 (`Feche o SRM antes de continuar`)**:
  - `default` (`2:470`): tag `△ Bloqueada` (`warning`), descrição `"O SRM está aberto. Feche-o para evitar que ele sobrescreva as mudanças e depois verifique novamente."`, link `Verificar novamente` → `/steam-srm/closed`.
  - `srm-closed` (`2:2270`): tag `✓ Concluída` (`success`), descrição `"SRM fechado. Agora é possível revisar o diff e criar uma cópia de segurança do parser."`, link `Verificar novamente` → `/steam-srm`.
- **Etapa 03 (`Criar ou atualizar o parser MemCard`)**:
  - `default` (`2:470`): tag `○ Pendente` (`neutral`), botão `Revisar diff do parser` abre `2:3263` (`⛨ Feche o SRM antes de continuar`).
  - `srm-closed` (`2:2270`): tag `◌ Em andamento` (`neutral`), botão `Revisar diff do parser` abre `2:2927` (`Revisar diff do parser`).

## Detalhe tipográfico da tabela (Etapa 06)

- Grade `184px 110px 132px minmax(0, 1fr)` com `gap: 12px`, fiel ao Figma.
- Linhas 1–3 usam `JetBrains Mono` na coluna `DESTINO E GESTÃO`; linha 4 (`Stardew Valley` — `"Atalho anterior mantido · gerenciado pelo MemCard"`) usa `Inter Regular`, exatamente como nos nós `2:1606` e `2:2462`.
- Cores de status da origem do ícone: `△ Ausente` (`--text-warning`), `× Erro de rede` (`--text-error`).

## Notas de validação visual

- Screenshots locais: `/tmp/shots/steam-srm.png` e `/tmp/shots/steam-srm-closed.png` (1440×900, tema escuro).
- Sem divergências P0/P1/P2 na área de conteúdo da página em relação aos frames Figma `2:470` e `2:2270`.
- P3 (fiel ao Figma): em 1440×900, a parte inferior da Etapa 07 fica próxima à borda da área de rolagem, exatamente como nos screenshots do Figma; a página continua rolável (`overflow-y: auto`).
- P3 (fora de escopo, shell compartilhado): rodapé da `Sidebar` exibe o botão `Janela de 1100 × 700`.
- Nenhuma cor hardcoded nem URL temporária do Figma; 100% dos estilos usam variáveis de `tokens.css`.
