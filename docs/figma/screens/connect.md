# Conectar ao MemCard

Arquivo Figma: `ErLKUiRggvPIDUJjZeUaYu` · Implementação: `desktop/src/features/connect/`

## Frames implementados

| Node ID | Rota | Variante (`ConnectPage`) | Componentes usados | Estados / comportamento | Assets próprios | Interações / gatilhos de diálogo | Screenshot local | Status visual |
|---|---|---|---|---|---|---|---|---|
| `2:154` | `/connect` | `default` | `PageHeader`, `Panel`, `Button`, `LinkButton`, `Tag`, `CredentialsPanel`, `DiagnosticsPanel`, `SecretStoragePanel` | Campos `URL do servidor` (autoFocus) e `Token de API` editáveis em memória; diagnóstico vazio (`○ Nenhum teste executado...`). | Nenhum (ícones pertencem ao shell) | `Mostrar` (`@showtoken`) → `openDialog("2:3207")`; `Testar conexão` (`@test`) → `/connect/connecting`; `Token inválido` (`@badtoken`) → `openDialog("2:3183")`; `Incompatível` (`@incompatible`) → `openDialog("2:3191")`; `Sem HTTPS` (`@tls`) → `openDialog("2:3199")`; `Ver opção com senha mestra` (`@vault`) → `openDialog("2:3215")` | `/tmp/shots/connect.png` | Aprovado (conteúdo); pendente ajuste de Topbar pelo dono do shell |
| `2:4837` | `/connect/connected` | `connected` | Mesmos de `2:154` | Diagnóstico com `✓ HTTPS válido` e 4 linhas divididas (`Versão da API`, `Usuário identificado`, `Papel`, `Escopos`); exibe segunda ação `Ir à visão geral`. | Nenhum | Mesmos de `2:154` + `Ir à visão geral` (`@go-home`) → `/overview` | `/tmp/shots/connect-connected.png` | Aprovado (conteúdo); pendente ajuste de Topbar pelo dono do shell |
| `2:4974` | `/connect/connecting` | `connecting` | Mesmos de `2:154` | Botão `Testando…` desabilitado em opacidade 1 (`aria-busy="true"`); status `◌ Verificando HTTPS, versão da API e escopos…`; avança automaticamente para `/connect/connected` após `3000ms` (`AFTER_DELAY`). | Nenhum | Mesmos diálogos de `2:154` (exceto `@test` desabilitado); timer → `/connect/connected` | `/tmp/shots/connect-connecting.png` | Aprovado (conteúdo); pendente ajuste de Topbar pelo dono do shell |

## Adições necessárias no shell (não editadas na Wave 1)

O shell (`topbarStates.ts`, `Topbar.tsx`, `Sidebar.tsx`, `router.tsx`) pertence a outro agente nesta onda. Diferenças observadas nos frames de Connect:

1. **`desktop/src/layouts/topbarStates.ts`**:
   - Adicionar estado `disconnected` (para `2:154` / `/connect`):
     - `statusLabel: "○ Desconectado"`
     - `statusTone: "panel"`
     - `freshness: "Dados ainda não atualizados"`
   - Adicionar estado `connecting` (para `2:4974` / `/connect/connecting`):
     - `statusLabel: "◌ Conectando"`
     - `statusTone: "panel"`
     - `freshness: "Dados ainda não atualizados"`
   - Adicionar suporte a frescor `"Dados atualizados há 0 min"` em `2:4837` (`/connect/connected`) — ex.: estado `justConnected` ou override de `freshness` no `handle` da rota.
2. **`desktop/src/app/router.tsx`**:
   - Passar `handle: { session: "disconnected" }` em `path: "connect"`.
   - Passar `handle: { session: "connecting" }` em `path: "connect/connecting"`.
   - Passar `handle: { session: "justConnected" }` (ou `freshness: "Dados atualizados há 0 min"`) em `path: "connect/connected"`.
3. **`desktop/src/layouts/Topbar.tsx`**:
   - Nos 3 frames de Connect (`2:154`, `2:4837`, `2:4974`), `@status` não possui link clicável (`div`, não `<a>`), pois o usuário já está no fluxo de conexão.
4. **`desktop/src/styles/tokens.css`**:
   - Nenhum token novo necessário; todas as cores e fontes utilizadas no conteúdo existem em `tokens.css`.

## Divergências restantes (P0–P3)

- **P0/P1/P2 (conteúdo da página)**: nenhuma divergência encontrada após comparação visual em `1440×900`.
- **P2 (shell — fora do escopo desta pasta)**: Topbar ainda exibe `✓ Conectado` / `Dados atualizados há 2 min` nas três rotas até integração das adições acima em `topbarStates.ts` / `router.tsx`.
- **P3 (shell — fora do escopo desta pasta)**: rodapé da Sidebar renderiza o botão adicional `Janela de 1100 × 700` (comportamento global existente do `AppShell`).

## Pendências

- Implementar os 5 diálogos referenciados (`2:3207`, `2:3183`, `2:3191`, `2:3199`, `2:3215`) no agente de diálogos (`features/dialogs/`).
- Validar tema claro (`[data-theme="light"]`) e janela compacta após a integração do shell e dos diálogos.
- Nota: `get_interaction_context` marca `@nav8` (`Configurações e segurança`) e `@profile` como `CONDITIONAL` no shell global (fora desta pasta).
