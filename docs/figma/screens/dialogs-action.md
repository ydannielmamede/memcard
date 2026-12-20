# Diálogos de Ação e Confirmação (Wave 1)

Figma: arquivo `ErLKUiRggvPIDUJjZeUaYu` — frames de 480 px (`2:2810` a `2:3139`).  
Implementação: `desktop/src/features/dialogs/{types,actionDialogs,feedbackDialogs,registry,DialogHost}.ts(x)` e `DialogHost.module.css`.

## Arquitetura comum

- Card modal `480px` (`max-width: calc(100vw - 32px)`), `padding: 20px 22px`, `gap: 12px`, `border: 1px solid var(--border-default)`, `border-radius: 12px`, `box-shadow: 0 12px 32px 0 #00000073`.
- Badge de escopo (`No servidor` / `No PC local`): `var(--surface-selection)` + `var(--text-accent)`, `6px` radius, Inter SemiBold `11px / 16px`.
- Eyebrow mono: `PRÉ-VISUALIZAÇÃO  /  NADA APLICADO` (JetBrains Mono `10px / 14px`, `var(--text-accent)`).
- Título: Inter Bold `23px / 33px` (`var(--text-primary)`).
- Seções padrão: rótulo `11px / 16px` SemiBold (`var(--text-secondary)`) + valor `13px / 19px` Regular (`var(--text-primary)`).
- Rodapé: alinhado à direita, `gap: 8px`, botões `Cancelar` (`@close`) e `Aplicar` (accent ou disabled `@strong`).
- Acessibilidade: `role="dialog"`, `aria-modal="true"`, `aria-labelledby`, tecla `Escape` fecha, clique no backdrop fecha, armadilha de foco `Tab`/`Shift+Tab`, foco inicial no input (quando presente) ou primeiro botão seguro (`Cancelar`), restauração de foco ao gatilho ao fechar.

## Assets

Nenhum arquivo SVG ou imagem foi retornado pelo Figma para estes 21 diálogos; todos os símbolos (`△`, `→`, `·`, `+`, `~`, `=`) são glifos Unicode literais no texto.

## Catálogo (21 diálogos)

| Node ID | Título | Escopo | Estrutura do corpo | Ação `Aplicar` (`figmaName` → transição) | Efeito de automação (metadado) |
|---|---|---|---|---|---|
| `2:2810` | Verificar agora | No servidor | ALVOS AFETADOS / MUDANÇAS / BACKUP | `@swap-scanresult` → `2:3155` | — |
| `2:2826` | Scan manual | No PC local | ALVOS AFETADOS / MUDANÇAS / BACKUP | `@swap-done` → `2:3165` | — |
| `2:2842` | Sincronizar agora | No PC local | ALVOS AFETADOS / MUDANÇAS / BACKUP | `@swap-done` → `2:3165` | — |
| `2:2858` | Atualizar agente | No PC local | ALVOS / MUDANÇAS / BACKUP + bloco mono `Checksum SHA-256` | `@swap-done` → `2:3165` | — |
| `2:2875` | Baixar para testar | No PC local | ALVOS AFETADOS / MUDANÇAS / BACKUP | `@swap-done` → `2:3165` | — |
| `2:2891` | Marcar como resolvido | No servidor | ALVOS AFETADOS / MUDANÇAS / BACKUP | `@swap-done` → `2:3165` | — |
| `2:2907` | Restaurar save ativo | No servidor | ALVOS / MUDANÇAS / BACKUP + confirmação forte (`Hollow Knight`) | `@strong` → `2:3165` (clique ou `Enter` quando confirmado) | — |
| `2:2927` | Revisar diff do parser | No PC local | ALVOS / MUDANÇAS (3 linhas `+`, `~`, `=`) / BACKUP | `@swap-done` → `2:3165` | — |
| `2:2943` | Criar atalhos .desktop | No PC local | ALVOS AFETADOS / MUDANÇAS / BACKUP | `@swap-done` → `2:3165` | — |
| `2:2959` | Confirmar publicação | No PC local | ALVOS AFETADOS / MUDANÇAS / BACKUP | `@swap-done` → `2:3165` | — |
| `2:2975` | Revisar limpeza | No servidor | ALVOS / MUDANÇAS / BACKUP + confirmação forte (`Hollow Knight`) | `@strong` → `2:3165` (clique ou `Enter` quando confirmado) | — |
| `2:2995` | Fixar versão | No servidor | ALVOS AFETADOS / MUDANÇAS / BACKUP | `@swap-done` → `2:3165` | — |
| `2:3011` | Revogar acesso do token | No servidor | ALVOS AFETADOS / MUDANÇAS / BACKUP | `@swap-done` → `2:3165` | — |
| `2:3027` | Revisar preferências | No servidor | ALVOS AFETADOS / MUDANÇAS / BACKUP | `@swap-done` → `2:3165` | — |
| `2:3043` | Configurar WebDAV | No servidor | ALVOS AFETADOS / MUDANÇAS / BACKUP | `@swap-done` → `2:3165` | — |
| `2:3059` | Ativar monitoramento de saves | No PC local | ALVOS AFETADOS / MUDANÇAS / BACKUP | `@apply-auto1` → `2:3165` | `saveMonitoring: true` |
| `2:3075` | Revogar automação | No PC local | ALVOS (`Monitoramento de saves`) / MUDANÇAS / BACKUP | `@apply-revokeauto1` → `2:3165` | `saveMonitoring: false` |
| `2:3091` | Ativar descoberta periódica | No PC local | ALVOS AFETADOS / MUDANÇAS / BACKUP | `@apply-auto2` → `2:3165` | `periodicDiscovery: true` |
| `2:3107` | Revogar automação | No PC local | ALVOS (`Descoberta periódica`) / MUDANÇAS / BACKUP | `@apply-revokeauto2` → `2:3165` | `periodicDiscovery: false` |
| `2:3123` | Ativar atualização automática do agente | No PC local | ALVOS AFETADOS / MUDANÇAS / BACKUP | `@apply-auto3` → `2:3165` | `agentAutoUpdate: true` |
| `2:3139` | Revogar automação | No PC local | ALVOS (`Atualização automática do agente`) / MUDANÇAS / BACKUP | `@apply-revokeauto3` → `2:3165` | `agentAutoUpdate: false` |

## Valores do Figma sem token dedicado em `tokens.css`

- **Card border-radius**: `12px` (`tokens.css` define `--radius-sm: 6px`, `--radius-md: 8px`, `--radius-lg: 10px`).
- **Card shadow**: `0px 12px 32px 0px #00000073` (não existe token de sombra em `tokens.css`).
- **Backdrop scrim**: `rgba(0, 0, 0, 0.55)` (frames isolados do Figma não incluem layer de scrim).

## Pendências / Notas

- **Confirmação forte (`2:2907`, `2:2975`)**: o copy exato do Figma `"Use Backspace para reiniciar a confirmação."` foi mantido, porém o `<input>` real aceita edição normal de texto (Backspace apaga um caractere por vez em vez de limpar toda a string como no protótipo de variáveis do Figma).
- **Destinos Wave 2 (`2:3155`, `2:3165`)**: os botões `Aplicar` disparam `onOpen("2:3155")` ou `onOpen("2:3165")`; até que a Wave 2 popule `feedbackDialogs.ts`, o `DialogHost` exibe o fallback seguro mostrando o ID e botão `Fechar`.
- **Variáveis de automação (`2:3059`–`2:3139`)**: os efeitos `SET_VARIABLE` do protótipo do Figma (`VariableID:2:3553..3558`) estão documentados via `automationEffect` em cada `DialogSpec`, prontos para integração com estado compartilhado da página de Configurações/Automações caso desejado posteriormente.
- **Botões do diálogo**: `DialogHost` usa classes próprias (`8px 14px`, raio `8px`, `12px` SemiBold) pois o componente base `src/components/ui/Button.tsx` usa `7px 10px`, raio `6px`, `11px` SemiBold.
