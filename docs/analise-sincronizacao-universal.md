# MemCard · O que falta para continuar o jogo em outro aparelho

Análise de 29/12/2026 sobre o commit `81139df`. Inclui servidor Django, agentes Python 1.3.10 e 2.6.0, desktop Linux e Android 1.2.1. O foco é o progresso do jogador ao trocar de aparelho. A avaliação da interface é baseada nos fluxos e textos do código. As reproduções usam dados sintéticos e não estimam a frequência dos problemas em produção.

> **Atualização de 30/12/2026.** O [plano de entrega](../plan/roadmap-universal.md) registra as correções posteriores, os testes de regressão e o consumo observado. O parecer abaixo documenta o comportamento da revisão original.

## Parecer

O MemCard já tem boas peças para backup pessoal, recuperação e automação por jogo. Eu o manteria em piloto para sincronização entre aparelhos. **Hoje, dois clientes podem discordar sobre qual versão usar, ambos indicar sucesso e um deles remover o arquivo do outro.** Isso precisa ser corrigido antes de tornar a automação mais abrangente ou silenciosa.

**Precaução imediata.** Suspender os envios do agente PC para pastas `/pc/<jogo>/` que também recebem ZIPs Android ou de terceiros. Preservar cópias independentes dos arquivos ativos, banco e snapshots. A opção de pausa da bandeja não interrompe todos os caminhos de envio. Não há evidência nesta análise de que um save pessoal tenha sido perdido.

O teste de produto que eu usaria é simples. Jogar no aparelho A, fechar, abrir no B e continuar do mesmo ponto sem abrir o MemCard. Repetir com B sem rede, com A ainda aberto e com o servidor reiniciando. Se não houver informação suficiente, conservar as duas histórias e dizer o que falta para continuar com segurança.

### O que aproveitar das referências

- A [Steam Cloud](https://partner.steamgames.com/doc/features/cloud?l=english&language=english) organiza a sincronização em torno da sessão. A sincronização dinâmica durante suspensão exige cooperação do jogo. No MemCard, suspensão deve manter a sessão protegida até haver suporte comprovado para aquele título.
- O [PlayStation Plus no PS5](https://www.playstation.com/pt-br/support/subscriptions/ps5-ps-plus-cloud-storage/) deixa consultar a situação do save pelo próprio jogo e distingue capacidades entre títulos de PS4 e PS5. Isso é um bom modelo para explicar diferenças de suporte sem expor protocolos.
- A [Nintendo](https://pt-americas-support.nintendo.com/app/answers/detail/a_id/25221/p/989/c/973) distingue cópia automática e download automático no aparelho de destino. Um aparelho capaz de enviar backups pode ter limitações para restaurá-los antes da abertura.

## 1. O que funciona e onde termina a garantia

| Área | Base que vale preservar | Limite atual |
|---|---|---|
| Servidor | Pareamento, catálogo, histórico, deduplicação por conteúdo, retenção, verificação, backup pré-restauração e auditoria | WebDAV recebe gravações diretamente. O scanner observa o resultado depois. Uma gravação pode substituir outra entre duas varreduras. |
| PC com Linux e Proton/Wine | Ludusavi, caminhos personalizados, integração com launchers, preparação antes de jogar e envio ao sair | O fluxo de saída pode desconsiderar o conflito da entrada. Jogos Windows executados via Proton não equivalem a um cliente Windows nativo. |
| Nativos, recompilados e emuladores de Switch | Descoberta, mapeamento de arquivos, perfis JKSV, cópia local de segurança e proteção por processo | A direção fixa de sincronização pode reverter progresso offline. Exportar pelo JKSV no console é uma etapa externa. |
| Android | Pareamento, descoberta, acesso por diferentes provedores, fila Room, comparação em três vias, cópias locais e observação de sessões via Shizuku | A abertura normal só consulta metadados. O atalho e o encerramento têm caminhos forçados. O agendamento periódico não respeita integralmente o modo manual. |
| RetroArch e clientes WebDAV | Integração nativa, detecção de sobreposição no desktop e proteção no Android quando a configuração é identificada | O cliente externo controla quando lê e escreve. WebDAV por si só não dá controle sobre a abertura do jogo. |
| iPhone e outros portáteis | Uso por clientes compatíveis | Não encontrei no repositório um agente iOS equivalente ao Android. A cobertura depende do emulador e do acesso ao save. |

As cópias Python distribuídas com o desktop têm o mesmo SHA-256 das fontes no painel nesta revisão. Os problemas abaixo afetam a lógica compartilhada. O [guia de clientes](clients.md) ainda agrupa Android e iPhone como clientes manuais. O [plano de desempenho inicial](cloud-experience-baseline.md) descreve versões antigas dos agentes. As conclusões aqui vêm do código atual.

## 2. Falhas que reproduzi

### P0 · O PC pode remover o ZIP do Android

Na mesma pasta temporária coloquei `Demo_28-12-2026_10-00-00.zip` e `Android - mobile - 20261229T223000Z.zip`. Usei o backend real do agente com rclone sobre disco local. A seleção automática retornou o primeiro arquivo. Após `push_game_dir`, ficaram o ZIP antigo do PC e o novo do PC. O ZIP Android foi excluído. O teste exercitou a listagem e a limpeza reais, sem depender de um servidor WebDAV.

O [adaptador Android](../android/app/src/main/java/com/memcard/android/sync/adapters/LudusaviPcZipAdapter.kt#L27) escolhe pelo horário de modificação e usa o prefixo Android. O [agente PC](../panel/saves/client_scripts/pc_save_sync.py#L3316) filtra pelo formato de data no nome e a [limpeza de legado](../panel/saves/client_scripts/pc_save_sync.py#L3358) preserva apenas os ZIPs reconhecidos na raiz. O [envio](../panel/saves/client_scripts/pc_save_sync.py#L3583) valida o próprio ZIP e chama essa limpeza. O [parser](../panel/saves/services/parser.py#L730) aceita ZIPs na pasta PC e atribui origem PC. O histórico pode, portanto, enxergar uma versão que o agente ignora.

**Impacto.** A exclusão afeta o arquivo remoto ativo. Um snapshot prévio pode salvar o conteúdo, se o scanner já o capturou. O problema foi demonstrado em `/pc/`, sem inferir o mesmo comportamento em `/android/`. Seis dos 22 presets Android incluídos apontam para PC, entre eles Stardew Valley, Balatro e Terraria.

**Correção imediata.** Retirar a limpeza automática do caminho de envio. Migrar somente arquivos de legado identificados e verificados, com inventário e opção de reversão. Preservar formatos desconhecidos. Tratar o conteúdo Android como candidato que ainda precisa de validação de layout. Aceitar qualquer ZIP sem essa validação abriria outro risco.

### P0 · O PC detecta conflito e depois envia mesmo assim

Usei o [wrapper real](../panel/saves/client_scripts/pc_save_sync.py#L6076) com dois saves válidos e distintos, política padrão de perguntar, sem base anterior e com os simuladores de Ludusavi e armazenamento dos [testes do projeto](../panel/saves/tests_pc_sync_restore.py). O processo fictício terminou sem alterar o save.

| Momento | Resultado observado |
|---|---|
| Antes de abrir | `sync → conflict` |
| Execução | O processo abriu e saiu sem alterações. |
| Ao fechar | `push → pushed`, com um envio ao backend simulado. |

A saída [pede um envio](../panel/saves/client_scripts/pc_save_sync.py#L6240) que passa por verificações de integridade, mas [pula a decisão de divergência](../panel/saves/client_scripts/pc_save_sync.py#L5748). O resultado pode virar a nova versão preferida mesmo sem progresso novo. Um ZIP anterior pode continuar no histórico.

**Correção imediata.** Persistir a revisão da entrada e o resultado da verificação. Se houver conflito, permitir jogar com uma cópia local isolada e bloquear a promoção automática. Na saída, conferir se houve mudança local e se a nuvem ainda tem a mesma base. Nunca restaurar sobre uma sessão aberta.

### P0 · O recompilado pode voltar ao save antigo depois de jogar offline

Preparei um ZIP remoto igual à última versão sincronizada e deixei apenas o arquivo local com progresso novo. Chamei `sync_game` em modo `pull`, como faz a [abertura do wrapper](../panel/saves/client_scripts/switch_pc_sync.py#L5887). O resultado foi `pulled` e o arquivo ativo voltou aos bytes antigos. O agente preservou o progresso novo no backup local. A [regra](../panel/saves/client_scripts/switch_pc_sync.py#L1968) interrompe o pull quando os dois lados mudaram, mas continua quando só o local mudou. O envio tem o risco simétrico quando só o remoto mudou.

**Correção imediata.** Na abertura, usar a comparação com a última versão comum. Se apenas o local mudou, mantê-lo. Na saída, enviar apenas alterações desta sessão, após revalidar a base. Distinguir o acionamento automático de uma restauração deliberada pelo jogador.

### P0 · Uma versão aceita pelo scanner pode falhar na restauração

Em um banco Django temporário, alterei um arquivo fictício de `progress v1` para `progress v2` exatamente entre o cálculo do hash e o arquivamento. A varredura respondeu `ok` e criou uma versão. O hash registrado começou em `d5493f6fd200` e o conteúdo arquivado em `723ba626020e`. A restauração corretamente se recusou a aplicar a versão.

O [arquivador](../panel/saves/services/archive.py#L73) recalcula o hash se a fonte muda, mas devolve somente o caminho. O [scanner](../panel/saves/services/scanner.py#L929) usa na linha do banco o hash da leitura anterior. O bloqueio entre scanners não impede que outro cliente escreva.

**Correção imediata.** Copiar uma vez para um temporário enquanto calcula o hash, validar a estabilidade da origem, arquivar os mesmos bytes e gravar o hash e tamanho efetivos na transação. Se a fonte mudou durante a captura, descartar a tentativa e reagendar. Verificar também as versões já existentes com divergências e nunca alterar o hash registrado sem identificar qual conteúdo deveria estar ali.

### P1 · As duas filas perdem um jogo distinto quando lotam

Enfileirei 65 identificadores diferentes em cada fila padrão e retirei todos após o tempo de espera. As duas entregaram 64, sem o último. A fila [PC](../panel/saves/client_scripts/pc_save_sync.py#L6500) e a de [recompilados](../panel/saves/client_scripts/switch_pc_sync.py#L5011) atualizam o horário de outro jogo ao atingir o limite. Um evento posterior pode recuperar o trabalho. Não há garantia de que esse evento ocorrerá.

Manter a fila curta em memória e gravar a pendência em disco por jogo. Em caso de saturação, reconciliar os jogos pendentes. Os dois laços também removem o contador de falhas ao reenfileirar e depois o consultam para calcular a próxima espera. Testar falhas consecutivas sem eventos extras para garantir que o intervalo realmente cresce.

## 3. O que a leitura do código revelou

Os cenários desta seção são riscos deduzidos das implementações. Não executei sessões reais entre um celular e um PC.

### O modo automático precisa obedecer às mesmas regras em todas as entradas

- **Android ao abrir e fechar.** O [observador de sessão](../android/app/src/main/java/com/memcard/android/automation/SessionSyncCoordinator.kt#L33) avisa se encontrou algo mais novo quando o aplicativo já está em primeiro plano. Ao receber um evento de segundo plano ou saída, aguarda nove segundos e pede envio forçado. O [atalho](../android/app/src/main/java/com/memcard/android/automation/GameWrapperShortcutActivity.kt#L24) força download e abre o jogo mesmo se a operação falhar. Essas direções [precedem a comparação em três vias](../android/app/src/main/java/com/memcard/android/sync/SyncEngine.kt#L220). Sair para a tela inicial não comprova que o jogo terminou de escrever.
- **Modo manual.** O [trabalho periódico](../android/app/src/main/java/com/memcard/android/automation/PeriodicReconcileWorker.kt#L36), agendado por padrão a cada seis horas, sincroniza jogos habilitados PUBLIC e SAF, inclusive os marcados como manuais. Também pode repetir um jogo que acabou de sair da fila, usando o cadastro lido antes. A fila precisa revalidar jogo ativo, consentimento, permissões e revisão antes de agir.
- **Offline.** O Android persiste adiamentos por rede e Shizuku. Uma exceção durante uma transferência pode terminar apenas no log. Repetir um `push` ou `pull` forçado horas depois pode aplicar uma decisão vencida. No PC, o encerramento offline preserva o save local, mas não encontrei uma fila durável de reenvio do wrapper. O [watcher exclui jogos com wrapper](../panel/saves/client_scripts/pc_save_sync.py#L6805). O próximo disparo pode depender de nova abertura.
- **Exclusão.** PC e recompilados leem marcadores de exclusão. O [motor Android](../android/app/src/main/java/com/memcard/android/sync/SyncEngine.kt#L230) pode reenviar uma cópia antiga quando não encontra versão remota. Separar “nunca existiu”, “foi apagado”, “sem permissão” e “consulta incompleta”. Ausência de um arquivo não deve autorizar exclusão ou recriação automática.
- **Restauração.** A [timeline Android](../android/app/src/main/java/com/memcard/android/ui/games/GameTimelineScreen.kt#L389) restaura pelo ID no servidor, depois baixa a mais recente da pasta. Uma publicação concorrente pode mudar a escolha. Já o [backup local restaurado](../android/app/src/main/java/com/memcard/android/sync/SyncEngine.kt#L338) substitui o hash da última sincronização antes de publicar. Com a mesma tag remota, a próxima comparação pode declarar tudo atualizado. Manter separados a versão comum e o estado local desejado.
- **Vários arquivos.** O Android escreve arquivo por arquivo e calcula o resultado sobre a extração. O [agente de recompilados](../panel/saves/client_scripts/switch_pc_sync.py#L1463) remove arquivos ausentes do pacote antes de terminar as escritas. Se faltar espaço no meio, o jogo pode encontrar uma mistura de versões. Preparar e verificar o conjunto completo, registrar o plano, aplicar com recuperação após interrupção e reler os destinos antes de confirmar.

### Identificar o jogo e identificar saves intercambiáveis são tarefas diferentes

O [catálogo](../panel/saves/models.py#L29) já conhece plataforma, chave canônica, aliases e versões. O que falta é um vínculo explícito entre uma instalação e um conjunto de progresso compatível. Dois exemplos mostram a diferença.

1. **Terraria.** O [preset](../android/app/src/main/assets/android-presets.json#L339) lista `Players` e `Worlds`. A [descoberta](../android/app/src/main/java/com/memcard/android/domain/usecase/DiscoverGamesUseCase.kt#L78) para na primeira pasta válida. Um personagem pode estar protegido enquanto o mundo fica de fora. Cadastrar duas entradas também não resolve sozinho, pois a [consulta por pacote](../android/app/src/main/java/com/memcard/android/data/db/Daos.kt#L29) retorna uma só. O esquema deve distinguir raízes complementares de alternativas de instalação.
2. **RetroArch.** A [adição por descoberta](../android/app/src/main/java/com/memcard/android/ui/games/GamesScreen.kt#L283) monta o destino pelo título, resultando em `retroarch/RetroArch` para o preset incluído. O adaptador espera a estrutura de saves do emulador. Os adaptadores [RetroArch](../android/app/src/main/java/com/memcard/android/sync/adapters/RetroArchDirectAdapter.kt#L13) e [standalone](../android/app/src/main/java/com/memcard/android/sync/adapters/StandaloneDirectAdapter.kt#L10) enviam caminhos com subpastas, mas a [listagem WebDAV](../android/app/src/main/java/com/memcard/android/data/network/WebDavClient.kt#L67) usa profundidade 1 e o download descarta diretórios. Validar a ida e volta de uma árvore real, incluindo dois arquivos com mesmo nome em subpastas distintas.

Há outros limites importantes. O adaptador Ludusavi pode reduzir caminhos sem mapeamento ao nome do arquivo, causando colisões entre slots. O [adaptador JKSV Android](../android/app/src/main/java/com/memcard/android/sync/adapters/JksvRecompZipAdapter.kt#L24) seleciona o ZIP mais recente da pasta sem repetir o filtro de perfil e backups automáticos do desktop. O [comparador por título](../android/app/src/main/java/com/memcard/android/domain/usecase/RemoteGameMatcher.kt#L10) pode associar a timeline à primeira edição homônima.

**Regra proposta.** Exibir uma capa por jogo e manter vínculos independentes por jogador, edição compatível, formato e conjunto de arquivos. Usar identificadores de loja, pacote, Title ID, serial ou ROM como evidências. Nome semelhante gera uma sugestão. Só um perfil testado habilita troca automática. Preservar arquivos auxiliares necessários, tratar cartões compartilhados como uma unidade e deixar save states separados por núcleo e versão. Conversões devem criar uma cópia reversível e conservar o original.

### A interface às vezes promete mais do que o motor sabe

| Onde | Comportamento atual | Mudança |
|---|---|---|
| [Bandeja](../desktop/src-tauri/src/infrastructure/local/tray.rs#L76) | Começa em “Em dia”. “Sincronizar agora” chama só o agente PC. “Pausar monitoramento” altera a detecção fora do wrapper. | Iniciar em “Verificando”. Aplicar comandos globais aos executores gerenciados ou explicitar o alcance. |
| [Monitor desktop](../desktop/src-tauri/src/infrastructure/local/activity_monitor.rs#L786) | Ao detectar saída, descarta o resultado da sincronização e escreve “Em dia”. Também usa esse texto quando o arquivo de estado não pode ser lido. | Mostrar o resultado real, com horário da última confirmação e pendências. |
| [Visão geral](../desktop/src/features/overview/OverviewPage.tsx#L496) | “Sincronizar pendentes” pode forçar download ou envio com base na comparação da tela. Alguns estados usam horários. Falha parcial de consulta pode deixar comparações antigas ou ausentes. | O motor deve recalcular a decisão na hora de executar. Uma consulta parcial gera “Verificação incompleta”. |
| [Conflitos](../desktop/src/features/conflicts/ConflictsPage.tsx#L440) | Há confirmação manual de convergência. A [API](../panel/saves/api_v1_writes.py#L778) registra o estado sem exigir a revisão aplicada por dispositivo. | Mostrar “Escolha salva” e quais aparelhos ainda precisam baixar. O cliente confirma depois de validar o conteúdo. |
| [Detalhe Android](../android/app/src/main/java/com/memcard/android/ui/games/GameDetailScreen.kt#L239) | Exibe Push, Pull e Auto sync. Uma mensagem de falha também pode receber a cor de sucesso. | Dar destaque a “Continuar” ou “Sincronizar agora”. Reservar transferências forçadas para recuperação, com cópia de segurança. |

O [agente PC](../panel/saves/client_scripts/pc_save_sync.py#L7309) também pode terminar com código zero em modo normal quando houve conflito, operação bloqueada ou indisponibilidade. Padronizar uma resposta estruturada por jogo. Terminar o processo sem erro e confirmar a sincronização são eventos distintos.

## 4. Arquitetura recomendada

Preservaria Django, WebDAV, Tauri, os agentes e o Android. Unificaria primeiro o protocolo e os testes de decisão. Uma reescrita em uma linguagem só pode esperar até haver medições que a justifiquem.

### Uma revisão confirmada por conjunto de saves

1. **Identidade.** Criar um ID estável para o conjunto de progresso e vincular a ele jogos locais, perfil, formato, versão do adaptador e arquivos obrigatórios. Um conjunto pode incluir vários slots interdependentes.
2. **Consulta leve.** Antes de abrir, consultar apenas a revisão atual, o dispositivo de origem e um manifesto de caminhos lógicos, tamanhos e hashes. Guardar a última revisão confirmada por aparelho. O hash do ZIP identifica o pacote e o manifesto identifica o conteúdo, inclusive quando dois compactadores produzem ZIPs diferentes.
3. **Publicação.** O cliente envia o pacote para uma área temporária com um identificador único da operação e a revisão da qual partiu. O servidor valida, cria uma versão imutável e só avança a revisão atual se a base ainda coincidir. Tentar novamente a mesma operação devolve o mesmo resultado. Se outro dispositivo publicou antes, preservar os dois candidatos.
4. **Aplicação.** Baixar pelo ID escolhido, verificar conteúdo e espaço, criar cópia de segurança e aplicar apenas com o jogo fechado. Confirmar ao servidor depois de verificar os arquivos locais. Restaurar uma versão antiga cria uma nova revisão apontando para aquele conteúdo.
5. **Compatibilidade.** Introduzir o protocolo por jogo, começando por dois clientes controlados. Para WebDAV externo, importar gravações estáveis como candidatas e fornecer a versão compatível no caminho esperado pelo emulador. Evitar dois escritores na mesma pasta. Enquanto um cliente puder sobrescrever o arquivo diretamente, declarar o suporte como limitado.
6. **Recuperação.** Uma fila local persistente por conjunto guarda a base, a alteração pendente e as tentativas. Conexão restabelecida, reinício e saída do jogo disparam reavaliação. Um único executor por conjunto evita sobreposição entre atalho, tarefa agendada, interface e monitor. Uma preferência de pausa precisa valer também para o trabalho já enfileirado.

### A mesma tabela de decisão para todos os clientes

| Situação em relação à última base comum | Decisão automática |
|---|---|
| Nenhum lado mudou | Confirmar metadados e encerrar sem transferência do save. |
| Só o aparelho mudou | Preservar o local e publicar se a base remota ainda for a esperada. |
| Só a nuvem mudou | Baixar antes de abrir, ou aguardar o encerramento se já estiver jogando. |
| Ambos mudaram e o conteúdo é igual | Atualizar a base sem perguntar nem duplicar o pacote. |
| Ambos mudaram de forma diferente ou primeiro vínculo com dados diferentes | Preservar as duas versões, explicar a origem e solicitar uma escolha. |
| Sem rede e há cópia local | Permitir jogar, registrar a base e avisar que o progresso ainda está só neste aparelho. |
| Sem rede e sem cópia local, ou pasta inacessível | Explicar a limitação antes de iniciar. Evitar apresentar um jogo novo como continuação. |
| Exclusão remota explícita e alteração local pendente | Preservar a cópia local e pedir decisão antes de recriar ou remover. |
| Jogo ativo, suspenso ou estado incerto | Adiar aplicação. Não substituir o save pela mera passagem de alguns segundos. |

## 5. Como deixar a experiência leve

Em uma sessão sintética sem alteração, com save de 4 MiB, rclone real em disco local, Ludusavi simulado e processo de jogo fictício, o wrapper baixou o mesmo ZIP **duas vezes, 4.195.754 bytes por vez**. A entrada levou 545 ms e a saída 511 ms nessa execução. Os dois resultados foram `up_to_date`. É uma amostra local que demonstra trabalho repetido. Não mede latência de internet, tempo de um jogo real ou consumo de bateria.

| Caminho | Custo identificado | Primeiro ajuste |
|---|---|---|
| PC | [Captura local e download](../panel/saves/client_scripts/pc_save_sync.py#L5560) antes da comparação. Um envio ainda baixa o ZIP para verificação. | Consultar a revisão primeiro. Manter índice local por arquivo, recalcular apenas itens suspeitos e validar no servidor o hash recebido. Manter verificação completa periódica fora da sessão. |
| Recompilados | [Carrega os arquivos inteiros em memória](../panel/saves/client_scripts/switch_pc_sync.py#L1320) e pode manter simultaneamente o conteúdo remoto. | Ler e compactar em blocos, limitar concorrência, tamanho descompactado e arquivos por pacote. |
| Android | [Copia e calcula hash](../android/app/src/main/java/com/memcard/android/sync/SyncEngine.kt#L188) antes de conhecer a versão remota. Pode reler os arquivos para validação, ZIP e índice. Usa o horário da cópia temporária na política de mais recente. | Usar o índice Room e o horário original. Calcular hashes enquanto copia, evitar preparar dados inalterados e limitar memória. Não decidir conflitos automaticamente por horário. |
| Desktop | [Consulta processos a cada 5 s](../desktop/src-tauri/src/infrastructure/local/activity_monitor.rs#L483) e verifica bibliotecas com limiar de 12 s. A [Visão geral](../desktop/src/features/overview/OverviewPage.tsx#L118) pode consultar até 20 páginas de 100 jogos e compará-los localmente. A atualização periódica já pausa quando a página fica oculta. | Usar eventos de sessão como sinal principal, consultar mudanças desde a última revisão e priorizar jogos instalados. Reduzir verificações ociosas e medir o app minimizado. |
| Servidor | O [observador recebe caminhos alterados](../panel/saves/management/commands/watch_saves.py#L169), mas chama uma [varredura da raiz](../panel/saves/services/scanner.py#L815). O cache já poupa hashes de arquivos intactos, mas ainda percorre a árvore. | Indexar os caminhos afetados, agrupar eventos e reservar varredura integral para reconciliação ou perda de eventos. |

**Cuidado com os números existentes.** Os relatórios de [PC](benchmarks/phase3-pc-load.md) e [recompilados](benchmarks/phase4-switch-load.md) são inconclusivos. No [ensaio de carga](../scripts/benchmark-watcher.py#L500), o contador de leituras durante gameplay recebe zero diretamente nos dois casos. A [CPU ociosa](../scripts/benchmark-watcher.py#L408) mede um laço isolado de espera. Esses resultados não demonstram o consumo do conjunto desktop, agentes e processos filhos.

Manteria o monitoramento contínuo opcional. Usaria os limites já propostos no projeto de CPU ociosa de até 0,5% de um núcleo, aumento do tempo de quadro p95 de até 2% e p99 de até 3%, além de zero leitura de conteúdo de saves pelo MemCard durante gameplay nos fluxos controlados. Medir em PC e portátil, com a mesma cena, vários ciclos, app visível e minimizado. Incluir memória residente, bytes de disco e rede, subprocessos, tempo adicional de abertura e tempo entre fechar em A e poder continuar em B. No Android, medir bateria e despertares em repouso com e sem observador.

## 6. Interface que eu entregaria

**Primeiro uso.** Parear por QR ou URL, detectar instalações e mostrar uma única revisão das sugestões. Por exemplo, “12 jogos encontrados. 9 prontos para sincronizar, 2 precisam de acesso e 1 já usa outra nuvem”. Permitir ativação em grupo dos compatíveis. Para jogos sem save, preparar a observação antes da primeira partida. Explicar o motivo de cada permissão apenas quando necessária.

**Dia a dia.** Manter o launcher habitual onde houver integração confiável. No Android, oferecer o atalho para garantir a verificação prévia quando o sistema permitir. Explicar quando o fluxo normal só consegue avisar após a abertura. Se a verificação demorar, oferecer “Aguardar” e “Jogar com a cópia local” quando esta existir. Uma sessão local iniciada sem confirmação fica protegida contra publicação cega.

**Navegação.** Concentrar o uso diário em Jogos, Pendências e Ajustes. Mostrar “Continuar” e os últimos jogos na própria biblioteca. A página de cada título apresenta origem, última confirmação, cobertura e histórico. Mover instalação de ferramentas, prefixos, credenciais, diagnóstico, armazenamento e manutenção para opções avançadas ou para o painel administrativo. O jogo continua acessível mesmo que o painel web esteja fechado.

**Estados que ajudam a decidir.** “Pronto para jogar”, “Só neste aparelho”, “Atualizando”, “Precisa da sua escolha” e “Não foi possível verificar”. Mostrar separadamente o tipo de suporte de cada jogo, por exemplo “Automático”, “Ao abrir pelo MemCard”, “Somente backup” ou “Manual”. Silenciar sucessos rotineiros, agrupar avisos e reservar interrupções para riscos reais. Evitar exigir que o usuário confirme tecnicamente se houve convergência.

**Conflito.** Mostrar dispositivo, data local, imagem quando disponível, tamanho e progresso somente se o formato permitir lê-lo. Usar “Continuar do PC” e “Continuar do celular”, preservar a outra versão e oferecer “Desfazer”. Se outro aparelho alterar o save enquanto essa tela estiver aberta, atualizar as opções antes de executar.

## 7. Ordem de implementação e critérios de saída

| Ordem | Entrega | Critério verificável |
|---|---|---|
| 1 · Conter riscos | Desligar limpeza destrutiva de legado, corrigir os wrappers e as direções forçadas, proteger o modo manual, impedir promoção durante conflito e capturar snapshots consistentes. | Os cenários da seção 2 tornam-se testes de regressão. Nenhum arquivo desconhecido desaparece. Nenhuma versão inconsistente recebe sucesso. |
| 2 · Tornar a troca confiável | Revisão por conjunto, publicação condicional, fila durável, exclusão explícita, confirmação por dispositivo e recuperação de conjuntos com vários arquivos. | Dois aparelhos partindo da mesma base não sobrescrevem silenciosamente a alteração um do outro. Desligar durante cada etapa e repetir a requisição não duplica a versão. |
| 3 · Validar compatibilidade | Um percurso Linux ↔ Linux, um Linux ↔ Android com formato comprovado e um RetroArch com subpastas e um único responsável por escrever. | Abrir o jogo de verdade após A → B → A e validar o progresso carregado, todos os slots, o perfil e os arquivos auxiliares. Repetir com relógios diferentes e interrupção de rede. |
| 4 · Reduzir custo e simplificar | Consulta incremental, menos cópias, processamento em blocos, ações globais coerentes e interface centrada no jogo. | Sem mudança, zero transferência do conteúdo do save. Sem confirmação, nenhum indicador verde. O caminho normal dispensa abrir o MemCard depois do pareamento. |
| 5 · Ampliar alcance | Adicionar perfis, clientes nativos e conversores conforme a demanda. Publicar uma matriz de versões e limitações testadas. | Cada novo perfil inclui arquivos de teste, validação de ida e volta, reversão, medição e instruções para coexistir com outra nuvem. |

Antes de liberar a automação por padrão, também testaria suspensão e retomada, processo filho que permanece após o launcher fechar, cartão removido, perda de permissão, disco cheio, pasta sem acesso, dois perfis no mesmo emulador, servidor fora do ar após receber um envio e resolução de conflito por um terceiro dispositivo. Validaria uma restauração a partir de backup independente do servidor inteiro.

## 8. Evidência e limites

| Verificação nesta análise | Resultado |
|---|---|
| Desktop React, Vitest | 235 testes passaram em 30 arquivos. |
| Rust, biblioteca e integrações locais | 177 unitários e 21 de integração passaram com sockets locais disponíveis. |
| Android, Gradle `testReleaseUnitTest` | 26 passaram. A imagem local não tinha o Build Tools 34 solicitado. Usei o 35 em uma cópia temporária, sem modificar o aplicativo do projeto. |
| Django, `manage.py test saves` | 276 executados no diretório de trabalho com dados temporários, 19 falhas e 2 erros. Em exportação limpa do commit com HOME isolado, 14 falhas e 1 erro em 276. |
| Ensaios dirigidos | Seleção e limpeza com rclone local, custo de sessão sem mudanças, conflito no wrapper, reversão offline, saturação das filas e alteração durante o arquivamento. |

As falhas Django incluem expectativas de HTML anteriores à reformulação da tela Conectar, teste de monitor com objeto simulado incompleto, configuração padrão de descoberta, diagnóstico WebDAV e links de documentação. A execução exportada também falhou em uma asserção que exige a presença de `.git`. Falhas de descoberta e de prefixos variaram com o ambiente. Os totais não equivalem a defeitos independentes de produção. Isolar HOME, configurações XDG e bibliotecas nos testes, atualizar os contratos de interface e incluir Android e um percurso entre clientes na integração contínua.

Não executei o fluxo contra a instância pessoal, um console físico, uma sessão real de jogo, um aparelho Android ou uma captura de desempenho da GPU. Não avaliei visualmente telas renderizadas nem fiz teste de usabilidade com jogadores. A análise cobre o código da revisão informada. Nenhuma correção funcional foi aplicada.
