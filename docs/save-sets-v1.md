# Conjuntos de saves · protocolo v1 em piloto

O servidor mantém um histórico separado por conta, jogo, jogador, perfil e formato. A rota nova é opcional. Clientes anteriores continuam usando seus próprios arquivos. Não apontar dois mecanismos de escrita para a mesma pasta durante o piloto.

## Vínculo

Usar um token de aparelho pareado com conta ativa. A conta e o aparelho vêm do token. A leitura aceita os escopos `readonly`, `write` ou `admin`. Publicar ou confirmar exige escrita. Publicar exige também `ALLOW_RESTORE=True`. O envio de conteúdo requer a migração `0026_save_set_revisions`.

A rota base é `/api/v1/games/{game_id}/save-sets/{player}/{profile}/{format}/`. Usar identificadores estáveis em minúsculas, com letras ASCII, dígitos, hífen ou sublinhado, iniciados por letra ou número. Os formatos reconhecidos são `raw-v1`, `retroarch-sram-v1` e `jksv-v1`. O adaptador ainda precisa verificar se o jogo e suas versões aceitam o mesmo conteúdo.

Um GET retorna `schema`, `set`, `device`, `uploads_enabled` e `head`. No primeiro acesso, `head` vale `null`. Um cliente deve suspender o envio automático se a rota estiver indisponível ou se o servidor não reconhecer o formato. Guardar o vínculo e o endereço do servidor junto à última base aplicada.

## Publicação

POST na rota base com `multipart/form-data`. O campo textual `manifest` contém o JSON. O arquivo `payload` contém os bytes concatenados na ordem crescente de raiz e caminho, comparados por ponto de código Unicode. Abaixo, o arquivo da raiz `meta` contém a letra ASCII a e o da raiz `slots` contém a letra ASCII b. O corpo binário é `ab`, sem quebra de linha.

```json
{
  "schema": 1,
  "operation": "3bf4ebec-4f5e-43e5-bc30-027335adf2c6",
  "base": null,
  "roots": ["meta", "slots"],
  "files": [
    {"root": "meta", "path": "index", "size": 1, "sha256": "ca978112ca1bbdcafac231b39a23dc4da786eff8147c4e72b9807785afee48bb"},
    {"root": "slots", "path": "1/save", "size": 1, "sha256": "3e23e8160039594a33894f6564e1b1348bbd7a0088d42c4acb73eeaed59c009d"}
  ],
  "deleted": []
}
```

Cada manifesto descreve o conjunto completo. Indicar em `base` o UUID da revisão de origem. Para remover um arquivo, registrar exatamente sua raiz e caminho em `deleted` e omiti-lo de `files`. Uma remoção total requer uma base válida e todas as exclusões explícitas. Uma leitura incompleta deve interromper a operação.

- O limite inicial é de 16 raízes, 512 entradas entre arquivos e exclusões, 256 KiB de manifesto e 64 MiB de conteúdo. Caminhos relativos usam barras, Unicode NFC e até 32 componentes. Nomes ambíguos ou repetidos são rejeitados.
- Antes do envio, guardar a operação, o manifesto e o conteúdo estável. Em falha de rede ou HTTP 503, reenviar os mesmos dados com o mesmo UUID. A chave é específica para o conjunto e o aparelho.
- HTTP 200 retorna o recibo da revisão aceita. HTTP 409 com `base_changed` traz o recibo da proposta preservada. HTTP 409 com `operation_reused` indica reutilização do UUID com outro manifesto. HTTP 400 indica entrada inválida.
- `head_at_decision` registra a revisão ativa no momento da decisão. Uma repetição devolve o mesmo recibo mesmo após outra publicação. Consultar a revisão atual antes de declarar que o aparelho está em dia.

## Recuperação e confirmação

GET em `revisions/?page=1` lista recibos de publicações e conflitos. GET em `revisions/{uuid}/` traz manifesto, recibo e confirmação local. GET em `revisions/{uuid}/payload/` baixa os bytes da revisão escolhida, inclusive de uma proposta em conflito.

Verificar tamanhos e hashes, preparar o conjunto fora das pastas ativas, aplicar com proteção da sessão e reler os arquivos. O identificador de conteúdo é o SHA-256 do JSON de `files` e `roots` ordenados, com chaves ordenadas, UTF-8, sem espaços e sem escapar caracteres não ASCII. Para remoção total, usar `deleted`. A referência é `content_id` em `panel/saves/client_scripts/memcard_sets/contract.py`.

POST em `revisions/{uuid}/confirm/` com JSON contendo somente `content_id` registra a declaração do aparelho. Conferir localmente o conteúdo antes de confirmar. O servidor rejeita divergência e propostas que nunca foram publicadas. Uma confirmação antiga não confirma a revisão mais recente.

## Armazenamento e reversão

O servidor valida os bytes em arquivo temporário e mantém cada revisão completa em blocos de 256 KiB no banco, junto ao manifesto e recibo. A transação também atualiza a referência ativa. O custo de armazenamento cresce com todas as versões, inclusive conflitos. A limpeza dos snapshots legados não remove estes blocos. Para reverter o piloto, suspender publicações, preservar o banco em backup e restaurar a revisão desejada em pasta separada. Reverter a migração apagaria o histórico do piloto.

## Piloto Linux

O adaptador interno `saves.client_scripts.memcard_sets.linux.LinuxSaveSet` usa o formato `raw-v1`. O ensaio em `scripts/test-live-django.py` cria duas instalações temporárias com dois diretórios de saves cada. A partir da raiz, executar `panel/.venv/bin/python scripts/test-live-django.py` em ambiente de desenvolvimento com o desktop Rust disponível. O script não precisa dos tokens de uma instância pessoal.

O piloto exige pastas dedicadas. Todos os arquivos regulares dessas pastas entram no conjunto. O cliente permite HTTPS ou HTTP de loopback, recusa redirecionamentos e registra o destino, o vínculo, o aparelho e as raízes na primeira verificação. Uma instalação deve manter sua própria pasta de estado, fora das raízes. Trocas de perfil ou dispositivo interrompem a operação.

O método `run_session` recebe uma função que deve esperar o fim do jogo. Mantém o bloqueio entre clientes participantes enquanto a função roda. Uma alteração após a captura impede a confirmação, e uma divergência impede o início automático da partida. Um erro na troca de arquivos tenta restaurar o backup. Se sobrar `restore.json`, preservar a pasta de estado, interromper os escritores e conferir a cópia apontada em `backup` antes de voltar a jogar.

Este adaptador ainda não está ligado aos atalhos distribuídos ou ao agendamento Android. Ele não coordena jogos iniciados por fora, não propaga exclusões automaticamente e mantém os backups locais. Uma nova chamada retoma a comparação após falha de rede. O reprocessamento agendado pelas filas dos agentes permanece pendente.

### Agentes Linux vinculados ao desktop

O desktop instala o pacote Python `memcard_sets` junto dos dois agentes. No piloto, use um jogo de teste já configurado com pastas dedicadas, uma cópia independente e o monitor parado durante a vinculação. O painel precisa de HTTPS, gravação habilitada, conta pareada e token de escrita por aparelho no cofre do desktop. O acesso ao cofre depende de `secret-tool` na sessão gráfica. O fluxo de teste HTTP em loopback usa credenciais descartáveis.

```sh
memcard-pc-sync --config pc.json --game "Pilot" --bind-set 12 --set-player demo --set-profile teste --set-format raw-v1
memcard-switch-sync --config switch.json --game "Pilot" --bind-set 12 --set-player demo --set-profile teste --set-format raw-v1
```

Execute um comando em cada instalação, com o ID correto do jogo no painel. Cada agente usa seu próprio diretório de estado. Vincular consulta a identidade remota. A próxima sincronização compara o progresso e pode transferir o conjunto inteiro. O protocolo substitui o caminho WebDAV apenas para o jogo vinculado. Não misture produtores antigos nas mesmas pastas. Os nomes de formato identificam bytes já compatíveis, sem conversão. O agente Switch aqui é o processo Linux para uma pasta local de emulador ou recompilado. O console físico não participa deste teste.

O atalho deve esperar pelo processo real até o fim da partida. Mudanças de jogo, conta, dispositivo, servidor, perfil ou pasta exigem revisão. Preserve o diretório de estado, a fila, o histórico e os backups ao diagnosticar erros. Não apague o vínculo para resolver uma divergência. O modo manual do PC impede o reenvio automático. A integração em `scripts/test-live-django.py` substitui apenas o acesso ao perfil e ao cofre por credenciais descartáveis para este percurso.

### Escolha e reversão no piloto Linux

Em **Pendências**, abra **Comparar progresso** para o jogo vinculado. Confira jogador, perfil, aparelho, tamanho e data de cada cópia. A data da nuvem é a de publicação. O agente valida a versão exibida e o conteúdo local novamente ao confirmar. Durante a recuperação, mantenha os jogos fechados em todos os aparelhos.

As duas escolhas preservam uma alternativa independente na pasta de estado. Para voltar, compare novamente e use **Desfazer escolha** antes de jogar ou publicar outra versão. A reversão publica uma nova revisão, conservando o histórico. A confirmação da ação se refere ao aparelho atual. Sincronize o segundo aparelho para conferir a aplicação nele.

A operação exige os mesmos caminhos nas duas versões. Se algum slot estiver ausente, preserve o histórico e os backups para recuperação assistida. Uma alteração concorrente invalida a comparação. A interface de linha de comando oferece `--review-set` e `--choose-set local|remote|undo --review-id ID` para o mesmo fluxo.
