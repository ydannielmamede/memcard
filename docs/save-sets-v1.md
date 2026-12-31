# Conjuntos de saves · protocolo v1 em piloto

O servidor mantém um histórico separado por conta, jogo, jogador, perfil e formato. A rota nova é opcional. Clientes anteriores continuam usando seus próprios arquivos. Não apontar dois mecanismos de escrita para a mesma pasta durante o piloto.

## Vínculo

Usar um token de aparelho pareado com conta ativa. A conta e o aparelho vêm do token. A leitura aceita os escopos `readonly`, `write` ou `admin`. Publicar ou confirmar exige escrita. Publicar exige também `ALLOW_RESTORE=True`. O envio de conteúdo requer a migração `0026_save_set_revisions`.

A rota base é `/api/v1/games/{game_id}/save-sets/{player}/{profile}/{format}/`. Usar identificadores estáveis em minúsculas, com letras ASCII, dígitos, hífen ou sublinhado, iniciados por letra ou número. Os formatos reconhecidos são `raw-v1`, `retroarch-sram-v1` e `jksv-v1`. O adaptador ainda precisa verificar se o jogo e suas versões aceitam o mesmo conteúdo.

Um GET retorna `schema`, `set`, `device`, `uploads_enabled` e `head`. No primeiro acesso, `head` vale `null`. Um cliente deve suspender o envio automático se a rota estiver indisponível ou se o servidor não reconhecer o formato. Guardar o vínculo e o endereço do servidor junto à última base aplicada.

### Recuperar uma resposta perdida

Quando o GET anuncia `operation-receipt-v1` em `capabilities`, a consulta `?operation=<uuid>` também devolve `operation_receipt`. A resposta é nula se o identificador não pertence a esse aparelho e conjunto. O cliente confere operação, conteúdo, aparelho, conjunto e aceitação. Uma publicação recuperada serve de base comum para comparar a cópia local com a revisão atual. Uma confirmação continua exigindo a verificação dos arquivos. O horário `confirmed_at` é exclusivo do aparelho autenticado.

No formato `retroarch-sram-v1`, cada caminho deve terminar em `.srm`, `.sav` ou `.rtc`. Pastas `states` e arquivos com `.state` no nome são recusados mesmo com uma dessas extensões. Use o mesmo núcleo, versão e região nas duas pontas.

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

### Pausar e recuperar uma revisão confirmada

O operador pode limitar a publicação v1 por conjunto com `SAVE_SET_PUBLISH_KEYS`. O padrão `*` mantém os vínculos elegíveis quando `ALLOW_RESTORE=True`. Para liberar apenas os conjuntos testados, use os valores exatos do campo `set` do GET, separados por vírgulas. A chave identifica conta, jogo, jogador, perfil e formato. A lista vale para todos os aparelhos autorizados desse conjunto.

1. Feche os jogos, pause os monitores e preserve a fila, as pastas de estado e os backups. Interrompa outros escritores, inclusive os legados. Aguarde o término de envios em curso.
2. Defina `SAVE_SET_PUBLISH_KEYS=` com valor vazio e recarregue a configuração em todas as instâncias. Confira `uploads_enabled=false` e a revisão ativa. Downloads e histórico HTTP continuam disponíveis. O comando não altera o WebDAV. O cliente Kotlin exige a publicação habilitada para sincronizar.
3. Faça uma cópia do banco. Escolha uma revisão já publicada e confirmada por algum aparelho. Em ambiente administrativo, a partir de `panel/`, use uma pasta privada existente fora das pastas de jogo e de sincronização.

```sh
.venv/bin/python manage.py export_save_set "$SET" "$REVISION" "$DESTINO"
```

4. O comando cria uma subpasta exclusiva, confere o manifesto e relê cada arquivo. Reserve espaço para o pacote temporário e os arquivos finais. Use apenas o diretório `saves` indicado ao final. Uma pasta `.partial` representa uma operação interrompida. A exportação não move a referência ativa do servidor.
5. Abra a cópia em um perfil de teste isolado e confira o progresso dentro do jogo. Revise alterações locais pendentes antes de retomar. Para publicar uma escolha, use a comparação do cliente com os jogos fechados. Reative apenas os conjuntos conferidos e verifique o recibo em cada aparelho.

## Piloto Linux

O adaptador interno `saves.client_scripts.memcard_sets.linux.LinuxSaveSet` usa o formato `raw-v1`. O ensaio em `scripts/test-live-django.py` cria duas instalações temporárias com dois diretórios de saves cada. A partir da raiz, executar `panel/.venv/bin/python scripts/test-live-django.py` em ambiente de desenvolvimento com o desktop Rust disponível. O script não precisa dos tokens de uma instância pessoal.

O piloto exige pastas dedicadas. Todos os arquivos regulares dessas pastas entram no conjunto. O cliente permite HTTPS ou HTTP de loopback, recusa redirecionamentos e registra o destino, o vínculo, o aparelho e as raízes na primeira verificação. Uma instalação deve manter sua própria pasta de estado, fora das raízes. Trocas de perfil ou dispositivo interrompem a operação.

O método `run_session` recebe uma função que deve esperar o fim do jogo. Mantém o bloqueio entre clientes participantes enquanto a função roda. Uma alteração após a captura impede a confirmação, e uma divergência impede o início automático da partida. Um erro na troca de arquivos tenta restaurar o backup. Se sobrar `restore.json`, preservar a pasta de estado, interromper os escritores e conferir a cópia apontada em `backup` antes de voltar a jogar.

Os agentes gerenciados usam o adaptador com os atalhos e as filas locais. Um jogo iniciado por fora pode ignorar o bloqueio. O adaptador mantém os backups locais e não propaga exclusões automaticamente. Depois de uma interrupção, sincronize novamente com o jogo fechado. Uma troca parcial reconhecida pode ser revertida pelo backup conferido. Uma edição externa ou um backup incompleto exigem revisão.

### Agentes Linux vinculados ao desktop

O desktop instala o pacote Python `memcard_sets` junto dos dois agentes. No piloto, use um jogo de teste já configurado com pastas dedicadas, uma cópia independente e o monitor parado durante a vinculação. O painel precisa de HTTPS, gravação habilitada, conta pareada e token de escrita por aparelho no cofre do desktop. O acesso ao cofre depende de `secret-tool` na sessão gráfica. O fluxo de teste HTTP em loopback usa credenciais descartáveis.

```sh
memcard-pc-sync --config pc.json --game "Pilot" --bind-set 12 --set-player demo --set-profile teste --set-format raw-v1
memcard-switch-sync --config switch.json --game "Pilot" --bind-set 12 --set-player demo --set-profile teste --set-format raw-v1
```

Execute um comando em cada instalação, com o ID correto do jogo no painel. Cada agente usa seu próprio diretório de estado. Vincular consulta a identidade remota. A próxima sincronização compara o progresso e pode transferir o conjunto inteiro. O protocolo substitui o caminho WebDAV apenas para o jogo vinculado. Não misture produtores antigos nas mesmas pastas. Os nomes de formato identificam bytes já compatíveis, sem conversão. O agente Switch aqui é o processo Linux para uma pasta local de emulador ou recompilado. O console físico não participa deste teste.

O atalho deve esperar pelo processo real até o fim da partida. Mudanças de jogo, conta, dispositivo, servidor, perfil ou pasta exigem revisão. Preserve o diretório de estado, a fila, o histórico e os backups ao diagnosticar erros. Não apague o vínculo para resolver uma divergência. O modo manual do PC impede o reenvio automático. A integração em `scripts/test-live-django.py` lê um perfil SQLite temporário. Ela simula o acesso ao cofre e a execução do jogo.

### Escolha e reversão no piloto Linux

Em **Pendências**, abra **Comparar progresso** para o jogo vinculado. Confira jogador, perfil, aparelho, tamanho e data de cada cópia. A data da nuvem é a de publicação. O agente valida a versão exibida e o conteúdo local novamente ao confirmar. Durante a recuperação, mantenha os jogos fechados em todos os aparelhos.

As duas escolhas preservam uma alternativa independente na pasta de estado. Para voltar, compare novamente e use **Desfazer escolha** antes de jogar ou publicar outra versão. A reversão publica uma nova revisão, conservando o histórico. A confirmação da ação se refere ao aparelho atual. Sincronize o segundo aparelho para conferir a aplicação nele.

A operação exige os mesmos caminhos nas duas versões. Se algum slot estiver ausente, preserve o histórico e os backups para recuperação assistida. Uma alteração concorrente invalida a comparação. A interface de linha de comando oferece `--review-set` e `--choose-set local|remote|undo --review-id ID` para o mesmo fluxo.

### Ativação pela interface e Android

1. Pareie cada instalação com a mesma conta. Use um token de escrita próprio de cada aparelho. Confirme o jogo no servidor e preserve uma cópia independente em cada ponta.
2. No desktop, abra **Jogos → Opções → Vincular progresso entre aparelhos**. Confira as pastas exclusivas e o formato. Para dois PCs Linux, o vínculo aceita de 1 a 16 pastas configuradas, na mesma ordem em cada PC (`main`, `extra1`, `extra2` e assim por diante). O Android e o agente de recompilados aceitam uma única pasta. A interface passa um `--bind-root` por pasta e o agente recusa mudanças de ordem, ausência ou sobreposição ao confirmar. A revisão também bloqueia a sobreposição com uma pasta habilitada no arquivo de configuração padrão do outro agente gerenciado. No PC, o Heroic precisa indicar que a instalação está disponível e com a sincronização da loja desativada para os jogos que ele gerencia. Ative o atalho que aguarda o processo do jogo e mantenha o monitor ativo para novas tentativas.
3. No Android, abra o jogo habilitado e escolha **Vincular progresso entre aparelhos**. A opção exige uma pasta pública acessível e um jogo associado no servidor. O aplicativo escolhe `retroarch-sram-v1` para RetroArch, `jksv-v1` para JKSV e `raw-v1` nos demais casos. Escolha o mesmo formato no desktop.
4. Confirme os mesmos identificadores de jogador e perfil nas duas pontas. Use um perfil distinto por jogador e por combinação incompatível de jogo, versão ou núcleo. O formato de SRAM exclui estados do emulador.
5. Com os jogos fechados, sincronize a instalação que contém o progresso desejado e depois confira a segunda. Se ambas já tiverem progresso diferente, examine **Pendências**. Os dados WebDAV antigos continuam separados. SAF, Shizuku e root continuam no fluxo legado.

O protocolo admite até 512 arquivos e 64 MiB de dados por revisão. Consulte a [matriz de validação](validacao-universal.md) para os limites dos ensaios e os comandos de reprodução.

### Importar um save de outra origem no Linux

Em **Pendências**, compare o progresso do jogo vinculado. Quando a cópia local e a revisão confirmada coincidirem, use **Importar uma cópia externa**. Selecione uma pasta local extraída ou um WebDAV montado, separado dos saves e da pasta de estado. Pause gravações nessa origem. O conteúdo deve usar o mesmo formato e os mesmos caminhos do conjunto confirmado. Para várias raízes, selecione a pasta que contém uma subpasta por raiz, com os nomes do vínculo.

Confira a quantidade de arquivos diferentes, o jogo e o perfil antes de importar. O agente compara novamente os arquivos e a revisão na confirmação. Uma mudança invalida a escolha. O histórico preserva a revisão anterior e **Desfazer escolha** fica disponível enquanto a nova revisão continuar confirmada e o progresso estiver intacto. A pasta externa fica fora da sincronização automática. A conferência não detecta inconsistências internas do formato do jogo.

Os dois agentes aceitam `--game "Nome" --review-set --import-from /pasta` e, após conferir a comparação, `--game "Nome" --choose-set import --import-from /pasta --review-id ID`. Execute com o jogo fechado. O comando espera o identificador da comparação e recusa um vínculo sem base confirmada.

### Desfazer uma escolha no Android

Para conjuntos v1 com os mesmos caminhos, o Android conserva a outra versão em um arquivo privado e verifica o conteúdo antes de aceitar a escolha. Em **Jogos**, abra o jogo e use **Desfazer escolha de progresso**. O aplicativo exige a mesma revisão confirmada, o mesmo conteúdo local e o jogo fechado. A ação prepara um backup e sincroniza de novo a partir da base conferida. Se o servidor avançar durante a troca, a comparação normal protege a nova versão. Uma restauração de backup offline continua sendo uma ação separada.
