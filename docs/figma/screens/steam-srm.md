# Biblioteca Steam (SRM)

Figma:
- Arquivo atual **`Memcard-Design`** (`GH2eiwTa44dfWUQpGHKZR1`), página **`Melhorias Desktop · Apple HIG`** (`53:2`), frame aprovado **`55:90` (`Biblioteca Steam · Refinada (Apple HIG)`, `1440×1250`)** — evolução direta do frame `3:265`.
- Frames legados de referência (modo mock/não-Tauri): `2:470` (`/steam-srm`) e `2:2270` (`/steam-srm/closed`).

Rotas: `/steam-srm` (`variant="default"`) e `/steam-srm/closed` (`variant="srm-closed"`).
Implementação: `desktop/src/features/steam-srm/{SteamSrmPage.tsx,SteamSrmPage.module.css}`, `components/{SrmParsersEditor,SetupStepRow,PublishResultsTable}.tsx`, `mocks/steamSrmData.ts`, `__tests__/SteamSrmPage.test.tsx`.

## Fluxo único em runtime Tauri (Frame `55:90` · Apple HIG)

1. **Cabeçalho e KPI:** título `Biblioteca Steam`, card `PASTAS CONFIGURADAS` com caminho `userConfigurations.json` e **CTA Lime primário #1** (`+ Escolher e adicionar pasta`).
2. **Faixa discreta de estado do backend:** ponto de status do SRM (`SRM fechado · pronto para gravar` / `SRM aberto — feche para aplicar` / `SRM não encontrado`), botão `Importar de MemCardLibrary` quando há sugestões das bibliotecas locais, seletor `userData` quando há múltiplos perfis e `Verificar novamente`.
3. **Pastas adicionadas (`SrmParsersEditor`):** cards de parser com ícone de pasta, título editável, caminho monospace, ações `Alterar pasta` + `Remover`, **`SegmentedControl`** (**`Windows (Proton)`** \| **`Nativos / Recompilados`**) e callout verde `✓ Parser pronto para exportar` (ou alerta de validação/Flatpak).
4. **Revisão de diff inline:** botão neutro `Revisar alterações` e **CTA Lime primário #2** `Aplicar parsers` (exibido apenas quando há alterações pendentes no diff), console monospace colorido (`+`, `~`, `-`, `=`) e caminho de backup.
5. **Atalhos `.desktop`:** tabela `JOGO` \| `APPID / RUNGAMEID` \| `ÍCONE` (`Local` / `Ausente`) \| `DESTINO` \| `AÇÃO` com botão `Criar atalhos .desktop` (neutro quando `Aplicar parsers` está ativo em Lime, mantendo o orçamento máximo de 2 CTAs Lime por view).
