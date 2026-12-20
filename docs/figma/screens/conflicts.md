# Conflitos

Arquivo Figma: `ErLKUiRggvPIDUJjZeUaYu` · Implementação: `desktop/src/features/conflicts/`

## Frames implementados

| Node ID | Rota | Variante (`ConflictsPage`) | Componentes usados | Estados / comportamento | Assets próprios | Interações / gatilhos de diálogo | Screenshot local | Status visual |
|---|---|---|---|---|---|---|---|---|
| `2:312` | `/conflicts` | `default` | `PageHeader`, `Panel`, `Button`, `LinkButton`, `Tag`, `ConflictInbox`, `CandidateCard`, `DecisionPanel` | Caixa de entrada (`232px`) com `Hollow Knight` ativo e `Celeste` clicável; alerta `△ Hollow Knight · Slot 1`; 2 cards de candidatos com SHA-256 em 2 linhas e `✓ Integridade verificada`; painel `Decisão manual` com 3 ações. | Nenhum (ícones pertencem ao shell) | `Celeste` (`@celeste`) → `openDialog("2:3323")`; `Baixar para testar` (`@download`) → `openDialog("2:2875")`; `Marcar como resolvido` (`@resolve`) → `openDialog("2:2891")`; `Restaurar` (`@restore`) → `openDialog("2:2907")`; `Ver restauração bloqueada` (`@go-blocked`) → `/conflicts/restore-blocked` | `/tmp/shots/conflicts.png` | Aprovado |
| `2:2125` | `/conflicts/restore-blocked` | `restore-blocked` | Mesmos de `2:312` + banner `role="alert"` | Banner superior `⛨ Restauração bloqueada por configuração segura` (`surface/alert`, sem borda); botão `⛨ Restaurar` em estilo desabilitado (`surface/tag`, `text/secondary`, `aria-disabled="true"`). | Nenhum | `Celeste` → `openDialog("2:3323")`; `Baixar para testar` → `openDialog("2:2875")`; `Marcar como resolvido` → `openDialog("2:2891")`; `⛨ Restaurar` (`@permrestore`) → `openDialog("2:3231")`; `Ver restauração bloqueada` (`@go-conflicts`) → `/conflicts` | `/tmp/shots/conflicts-restore-blocked.png` | Aprovado |

## Adições necessárias no shell (não editadas na Wave 1)

1. **`desktop/src/layouts/topbarStates.ts` e `desktop/src/app/router.tsx`**:
   - Nenhuma adição necessária: ambos os frames (`2:312` e `2:2125`) correspondem exatamente a `topbarStates.connected` (`✓ Conectado`, `Dados atualizados há 2 min`, `@status` clicável para `/connect`).
2. **`desktop/src/styles/tokens.css`**:
   - Nenhum token novo necessário.
3. **Observação sobre `Tag` (`desktop/src/components/ui/Tag.module.css`)**:
   - No Figma, as etiquetas desta tela usam `padding: 5px 8px` enquanto `Tag` compartilhado usa `padding: 4px 8px` (diferença de 1px vertical). Mantido o componente compartilhado sem alteração.

## Divergências restantes (P0–P3)

- **P0/P1/P2 (conteúdo da página)**: nenhuma divergência encontrada após comparação visual em `1440×900`.
- **P3 (glifo Unicode)**: `⛨` renderiza com a fonte de fallback Linux no Chromium (mesmo caractere do Figma).
- **P3 (shell — fora do escopo desta pasta)**: rodapé da Sidebar renderiza o botão adicional `Janela de 1100 × 700` (comportamento global existente do `AppShell`).

## Observações de interação e UX

- Em `2:2125`, `@permrestore` (`⛨ Restaurar`) possui `ON_CLICK` e `ON_HOVER` → `2:3231` no protótipo Figma. Na implementação web/desktop, apenas `onClick` abre o diálogo modal para evitar que passar o mouse acidentalmente trave o foco ou bloqueie a tela.
- Em `2:2125`, o botão `@go-conflicts` mantém exatamente o texto literal do Figma (`"Ver restauração bloqueada"`), embora navegue de volta para `/conflicts`. Vale confirmar com o design se o rótulo deve ser ajustado para algo como `"Voltar ao modo normal"`.
- `@resolve` (`2:312`/`2:2125`) e `@restore` (`2:312`) são marcados como `CONDITIONAL` no Figma; foram conectados aos diálogos principais do inventário (`2:2891` e `2:2907`). Caso o modo somente leitura global seja introduzido depois, esses gatilhos deverão abrir `2:3223` (`Ação restrita`).

## Pendências

- Implementar os 5 diálogos referenciados (`2:3323`, `2:2875`, `2:2891`, `2:2907`, `2:3231`) no agente de diálogos (`features/dialogs/`).
- Validar tema claro (`[data-theme="light"]`) e janela compacta após a integração final.
