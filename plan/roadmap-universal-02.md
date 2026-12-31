# MemCard universal · segundo ciclo

**Estado em 31/12/2026 · 1A e 1B concluídas. Piloto Linux e Android com recuperação de recibos, importação revisada e desfazer.** Referência do produto em `44e219a`. Este plano detalha as pendências do [primeiro ciclo](roadmap-universal.md) e mantém a [auditoria inicial](../docs/analise-sincronizacao-universal.md) como histórico.

A [matriz de validação](../docs/validacao-universal.md) reúne os percursos testados, os resultados e os limites. As etapas numeradas registram entregas verificadas. Os requisitos mais amplos permanecem abertos quando dependem de outras plataformas ou ensaios físicos.

## Resultado esperado

Depois de parear dois aparelhos e ativar um jogo compatível, o jogador fecha o jogo em A, abre em B e continua do mesmo ponto. Ao voltar para A, encontra o progresso de B. No percurso normal, não abre o MemCard, não escolhe a direção da transferência e não recebe notificações de sucesso.

Se os dois aparelhos avançarem separadamente, o sistema preserva os dois progressos. Se a rede cair, informa qual cópia está disponível. Se a restauração for interrompida, impede a publicação de arquivos misturados.

## Ordem e dependências

| Fase | Entrega | Condição para avançar |
|---|---|---|
| 1. Integridade | Uma revisão por conjunto de saves | Concorrência, repetição e interrupção passam nos testes de cada cliente participante |
| 2. Consumo | Menos memória, leituras e transferências | Orçamentos medidos com os mecanismos de proteção ativos |
| 3. Experiência | Pareamento, ativação e recuperação simples | Pessoas sem conhecimento técnico conseguem concluir os fluxos |
| 4. Validação | Matriz de jogos e aparelhos reais | Cada combinação anunciada tem evidência de continuidade e recuperação |

Registrar cada subfase concluída em commit separado, com testes, evidências e limitações. Iniciar com dados sintéticos. Usar cópias independentes dos saves antes dos ensaios reais. Manter a ativação automática restrita às combinações aprovadas.

## 1. Publicação atômica de conjuntos

No início do ciclo, o Django e o desktop comparavam a base de um arquivo. Um jogo pode depender de vários slots, índices, metadados e pastas. A unidade de sincronização deve incluir tudo o que precisa ser restaurado junto.

### 1A. Identidade e decisões compartilhadas

- [x] Definir o vínculo por conta, jogador, jogo, perfil e formato compatível. Mapear as raízes de cada instalação para caminhos relativos estáveis. Tratar o dispositivo como origem da revisão.
- [x] Definir um manifesto versionado com revisão de origem, identificador da operação, raízes, caminhos, tamanhos, hashes e exclusões explícitas. Recusar colisões, caminhos inválidos e formatos desconhecidos antes de alterar arquivos.
- [x] Criar exemplos de entrada e resultado comuns a Django, Python, Rust e Kotlin. Cobrir primeira ligação, ausência de permissão, pasta vazia, relógios divergentes, edição offline e troca de perfil.

| Situação verificada | Decisão esperada |
|---|---|
| Conteúdo idêntico | Confirmar a revisão sem reenviar conteúdo |
| Só um lado avançou desde a base comum | Propagar a alteração após verificar destino e sessão |
| Os dois lados avançaram para conteúdos diferentes | Preservar ambos e abrir uma pendência |
| Primeira ligação com dois progressos diferentes | Pedir escolha e preservar a alternativa |
| Pasta inacessível, mídia removida ou leitura incompleta | Suspender a operação e conservar a última base |
| Exclusão explícita com progresso local posterior | Conservar o progresso e pedir decisão |

### 1B. Servidor e repetição segura

- [x] Receber os arquivos em área temporária. Conferir o manifesto completo antes de tornar uma revisão visível. Manter os objetos imutáveis e trocar a referência ativa em uma transação condicional à base.
- [x] Registrar o resultado da operação junto com a publicação. Uma repetição da mesma operação e conteúdo devolve o recibo original, mesmo se outra revisão já estiver ativa. Recusar reutilização do identificador com conteúdo diferente.
- [x] Preservar a proposta concorrente quando a base estiver desatualizada. Separar o recibo de publicação da confirmação de aplicação em cada aparelho. Proteger revisões em uso, pendentes ou em conflito contra a limpeza.
- [x] Testar dois envios simultâneos da mesma base, reenvio após perda da resposta e uma terceira publicação antes da repetição. Exigir uma só promoção por base, nenhuma duplicação e nenhuma regressão da revisão ativa.

### 1C. Aplicação nos clientes e convivência com versões antigas

- [x] 1C.1. Validar um adaptador Linux isolado com dois diretórios por instalação e duas instâncias locais em A → B → A.
- [x] 1C.2. Remover dependências externas do adaptador Linux e verificar espaço disponível antes de trocar arquivos.
- [x] 1C.3. Vincular por jogo os agentes Linux gerenciados e verificar sessão e fila com o Django real.
- [x] 1C.4. Retomar uma aplicação interrompida nas pastas dedicadas do Linux.
- [x] 1C.5. Proteger o caminho WebDAV do Android contra escolha vencida e gravação interrompida.
- [x] 1C.6. Interpretar e transferir uma raiz de conjuntos v1 pelo cliente Kotlin.
- [x] 1C.7. Vincular Android em pasta pública dedicada ao protocolo v1 e exercitar Linux → Kotlin → Linux.
- [x] 1C.8. Preservar progresso divergente ao mudar o prefixo Wine ou Proton.
- [x] 1C.9. Recuperar uma publicação v1 sem resposta após avanço por outro aparelho. Validar os tipos de arquivo do RetroArch nos dois clientes e no servidor.
- [x] 1C.10. Importar uma pasta externa extraída ou montada no Linux com revisão, integridade, verificação da base e reversão.
- [x] 1C.11. Simular download interrompido e perda da resposta de confirmação em duas raízes. Conferir os bytes e o número de revisões após a retomada.
- [ ] Integrar primeiro dois clientes Linux, depois Android, RetroArch e recompilados. Reutilizar as filas persistentes. Revalidar vínculo, sessão, permissão e base quando um trabalho sair da fila.
- [ ] Preparar a revisão inteira fora das pastas ativas. Verificar espaço e alterações locais, manter backup e registrar as etapas de aplicação. Em múltiplas raízes, bloquear o acesso pelo atalho durante a troca e recuperar ou reverter antes de liberar a sessão.
- [ ] Confirmar a aplicação somente após reler e validar todos os arquivos. Quando o sistema não puder impedir a abertura durante uma troca parcial, limitar o modo oferecido à capacidade comprovada.
- [ ] Negociar suporte ao protocolo. Tratar entradas WebDAV externas e clientes antigos como candidatos à importação. Manter leitura do histórico e impedir que uma gravação externa promova uma revisão parcial.
- [ ] Interromper cada etapa de envio, publicação, aplicação e confirmação. Após reiniciar, aceitar somente o conjunto anterior completo, o novo completo ou uma pendência que bloqueie o uso do conjunto parcial.

## 2. Memória e desempenho

Referência do primeiro ciclo em Linux, com inotify, um jogo inativo e destino local. O PC registrou 46,36 MB de RSS e 0,050% de um núcleo. O agente de recompilados registrou 44,90 MB e 0,017%. A medição de memória excluiu os filhos. Uso em rede, bateria e impacto durante partidas continuam em aberto.

- [x] 2A.1. Medir repouso e reduzir a memória dos dois monitores Linux com destino local.
- [x] 2A.2. Repetir três rodadas por cenário com 1 e 100 jogos, disco e WebDAV, inotify e varredura. Registrar os filhos e uma amostra separada do desktop.
- [x] 2B.1. Evitar processos por consulta ausente em bibliotecas locais de recompilados.
- [x] 2B.2. Medir WebDAV local e eliminar sondagens de manutenção desativadas.
- [x] 2B.3. Medir os filhos na partida e reduzir o custo residente das consultas periódicas WebDAV.
- [x] 2B.4. Agrupar a descoberta inicial de pastas WebDAV vazias no agente de recompilados, com retorno ao fluxo individual em caso de dúvida.
- [x] 2C.1. Evitar releitura de conteúdo em revisões Linux já confirmadas e estáveis.
- [x] 2C.2. Observar o arquivo de teste com inotify durante uma sessão simulada no PC e três tentativas concorrentes.
- [x] 2C.3. Medir o trecho do atalho até a chamada do jogo e a transferência de 64 KiB a 8 MiB entre agentes no mesmo computador.
- [ ] **2A. Medir antes de alterar.** Repetir `scripts/benchmark-agent-idle.py` em janelas iguais, com pelo menos três rodadas por cenário. Separar agente, desktop minimizado, processos filhos e total. Comparar um jogo e biblioteca grande, disco local e WebDAV, inotify e varredura de reserva.
- [ ] **2B. Reduzir o custo residente.** Identificar memória do interpretador, módulos, índices, observadores e filas. Comparar carregamento sob demanda, trabalho pesado em processos temporários e reaproveitamento do monitor existente. Escolher pela medição do conjunto e pela latência de abertura.
- [ ] **2C. Reduzir o trabalho por sincronização.** Consultar revisões antes de preparar ZIPs. Processar arquivos em blocos, limitar operações simultâneas e indexar caminhos alterados. Invalidar o índice quando a evidência de conteúdo ficar inconclusiva. Preservar a conferência de integridade.

| Indicador | Critério de aceitação |
|---|---|
| Repouso | Pico de RSS observado de até 30 MB por agente e CPU média de até 0,5% de um núcleo com filhos incluídos |
| Sem mudanças, com revisão verificável | Zero bytes de conteúdo de saves transferidos. Contabilizar metadados separadamente |
| Abertura em rede local, save atualizado | Latência adicional p95 abaixo de 500 ms |
| Durante sessão controlada | Zero leitura de conteúdo dos saves pelo MemCard, incluindo filhos |
| Tempo de quadro com a mesma cena | Aumento de até 2% no p95 e 3% no p99 frente ao jogo sem MemCard |
| Android | Medir bateria, despertares e dados com e sem observador. Definir o limite antes do ensaio de aprovação e registrar a variação entre rodadas |

Medir também o tempo entre fechar em A e ficar disponível em B por tamanho de save. Tratar medições ausentes como inconclusivas. Uma redução de memória do agente que apenas transfira o custo para outro processo exige nova avaliação.

## 3. Interface e primeiro uso

- [x] 3A.1. Oferecer seleção em lote de atalhos locais na tela Jogos e revisar o modo manual a cada item.
- [x] 3A.2. Vincular uma pasta dedicada ao protocolo de conjuntos pelo desktop, com revisão do perfil e do formato.
- [x] 3A.3. Revisar de 1 a 16 pastas no PC e bloquear caminho omitido, ordem divergente, sobreposição com outro agente gerenciado ou nuvem ativa informada pelo Heroic.
- [ ] **3A. Parear e ativar.** Oferecer QR ou URL, detectar instalações, explicar permissões quando necessárias e agrupar jogos prontos, jogos que precisam de acesso e jogos com outra nuvem ativa. Permitir ativação em lote dos compatíveis e respeitar o modo manual.
- [x] 3B.1. Reunir fila e conflitos em Pendências, destacar Jogos e Ajustes e manter as ferramentas disponíveis.
- [ ] **3B. Simplificar o uso diário.** Organizar desktop e Android em Jogos, Pendências e Ajustes. Manter ferramentas avançadas acessíveis. Indicar por jogo o modo disponível, a origem do progresso e a última confirmação. Explicar quando o monitor precisa estar ativo ou o jogo precisa ser aberto pelo atalho.
- [x] 3C.1. Comparar as versões vinculadas, revalidar a escolha e desfazer pelos agentes Linux.
- [x] 3C.2. Desfazer no Android com uma cópia privada verificada e condicionada à revisão ou à operação do aparelho.
- [x] 3C.3. Exibir origem e confirmação de conjuntos no desktop e revalidar o candidato externo no momento da escolha.
- [ ] **3C. Resolver exceções.** Apresentar as versões por aparelho, perfil e horário. Oferecer ações como “Continuar do PC”, “Continuar do celular” e “Desfazer”. Revalidar a revisão no momento da escolha. Diferenciar cópia local disponível, envio pendente, escolha registrada e aplicação confirmada.
- [ ] **3D. Testar a compreensão.** Observar pessoas usando o produto pela primeira vez. Medir tempo, erros, pedidos de ajuda e entendimento sobre qual save será usado. Testar teclado, leitor de tela, texto ampliado e telas pequenas.

**Meta proposta para o piloto.** Pelo menos quatro de cinco participantes conseguem parear e ativar um jogo compatível em até três minutos, sem orientação. Todos devem conseguir identificar uma divergência e recuperar a versão anterior sem perder progresso. Após a configuração, exigir zero interação com o MemCard no percurso normal.

## 4. Validação em aparelhos reais

### 4A. Matriz mínima do piloto

| Percurso | O que demonstrar dentro do jogo |
|---|---|
| Linux ↔ portátil Linux | Fechar pelo launcher, suspender, retomar e continuar o mesmo slot |
| Linux ↔ Android com formato compartilhado | Abrir progresso salvo na outra ponta e lidar com perda de acesso à pasta |
| RetroArch entre dois aparelhos | Preservar núcleo, formato, subpastas e slots homônimos |
| Recompilado ↔ origem JKSV compatível | Trocar de perfil sem misturar jogadores e preservar metadados necessários |

Registrar jogo, versão, formato, sistema, dispositivo, adaptador, método de abertura e modo de sincronização. Usar um marco verificável dentro do jogo, como uma fase ou item obtido. Classificar cada combinação como automática, assistida por atalho, somente backup, manual ou ainda sem validação.

### 4B. Roteiro por combinação

Os ensaios em loopback e na JVM são pré-requisitos. Cada item abaixo exige evidência no aparelho com o jogo e a versão propostos.

- [ ] Criar uma cópia independente e provar a restauração antes do ensaio. Completar A → B → A com progresso diferente em cada etapa e sem intervenção no fluxo normal.
- [ ] Repetir com B offline, retorno da rede, resposta perdida, reinício do servidor, suspensão e encerramento do monitor. Conferir a retomada sem publicação duplicada.
- [ ] Avançar em A e B separadamente. Escolher uma versão, conferir a confirmação nas duas pontas, desfazer e recuperar a alternativa.
- [ ] Exercitar dois perfis, disco cheio, permissão revogada, mídia removida e interrupção no meio de uma restauração. Conferir a ausência de mistura de arquivos ou exclusão por engano.
- [ ] Medir os indicadores da fase 2 durante uso real. Guardar resultados reproduzíveis sem distribuir saves pessoais, credenciais ou caminhos privados.

### 4C. Liberação e reversão

- [x] 4C.1. Pausar e retomar a publicação por conjunto sem interromper o histórico ou as rotas legadas.
- [x] 4C.2. Recuperar uma revisão confirmada em diretório privado sem substituir a revisão ativa.
- [x] Rodar as suítes Django, Rust, React e Android, a integração com Django real e os testes de concorrência e recuperação. Para mudanças do desktop, gerar o AppImage com `make appimage` e validar o pacote em ambiente limpo.
- [x] 4C.3. Registrar a matriz de compatibilidade, os limites observados e a verificação do pacote.
- [x] 4C.4. Pausar o servidor de teste, exportar a revisão inicial após o avanço dos dois clientes, restaurá-la por importação revisada e desfazer. Conferir o conteúdo dos dois slots nos dois clientes a cada etapa.
- [ ] Habilitar gradualmente por combinação aprovada. Manter as demais no modo mais seguro já verificado.
- [ ] Ensaiar a reversão. Suspender novas promoções, conservar a fila e as versões imutáveis, restaurar uma revisão confirmada e conferir o progresso dentro do jogo antes de retomar.

**Critério de encerramento.** Qualquer perda silenciosa, mistura de perfis, alteração sem base válida ou falso sucesso bloqueia a liberação da combinação afetada. O ciclo só recebe avaliação excelente quando houver evidência de integridade, consumo, facilidade de uso e continuidade real para o escopo anunciado.

## Evidências

- **1A** · 23 decisões compartilhadas passaram em Python, Rust e Kotlin. Cinco testes do contrato em Django, 202 testes Rust e 33 testes JVM passaram, assim como lintRelease. A integração com Django real é separada. A política é isolada dos fluxos legados até a integração de cada cliente. Os identificadores de formato representam famílias de dados e exigem compatibilidade validada por jogo.

- **1B** · Servidor e contrato implementados para o piloto. A [documentação da API](../docs/save-sets-v1.md) descreve os limites e a separação de WebDAV. Os testes HTTP em SQLite e PostgreSQL 17 preservaram os dois conjuntos na disputa e mantiveram os recibos após outra publicação. Uma falha no segundo bloco reverteu a transação. Os dados ficam no banco em blocos de 256 KiB, sem limpeza automática. Avaliar uso de disco antes de ampliar a adesão.

- **1C.1** · Seis testes locais e o percurso HTTP com Django passaram. O piloto preservou dois arquivos homônimos em raízes diferentes, retomou a comparação após resposta perdida e reteve a divergência offline. O teste de interrupção bloqueou o uso de arquivos misturados. O [adaptador interno](../docs/save-sets-v1.md#piloto-linux) usa dados sintéticos sob bloqueio cooperativo. Ainda falta integrar os agentes distribuídos, as filas e o Android.

### Validação da primeira entrega

Em 30/12/2026, a suíte completa do painel passou com 327 testes em SQLite. O percurso A → B → A e a disputa HTTP passaram em SQLite e em PostgreSQL 17, com bancos temporários. Em PostgreSQL passaram também 14 testes direcionados. Durante a verificação, a tarefa local de segundo plano passou a aguardar a confirmação da transação. O teste de reversão confirmou que uma tarefa cancelada não inicia.

O desktop passou em 202 testes Rust e na integração com Django real, executada separadamente. O Android passou em 33 testes JVM e lintRelease. O comando `make appimage` gerou `appimage/MemCard Desktop_0.1.0_amd64.AppImage` de 140,91 MiB. SHA-256 `dcdf6ebac5fb20ae05597340804876fc417d16a507c3fd05ec81838da1eb8018`. O teste em ambiente limpo conferiu os dois agentes distribuídos e as ferramentas incluídas.

**Histórico da entrega 1C.1.** O primeiro AppImage usava os agentes PC 1.3.21 e Switch 2.6.10. A política em Rust e Kotlin foi verificada isoladamente. O adaptador Linux está no repositório e foi exercitado com duas instalações simuladas na mesma máquina. A migração 0026 foi aplicada somente em bancos de teste. O objetivo seguinte era ligar a fila e o atalho a um vínculo de teste explícito, com verificação de espaço e de interrupções antes de ampliar o piloto.

### Resultados das etapas seguintes

- **1C.2** · 19 testes do contrato, API e Linux passaram. O teste HTTP com Django manteve as duas raízes e a repetição segura. Falta de espaço simulada interrompeu a operação antes do backup e da alteração local.

- **1C.3** · PC → agente Switch → PC passou com dois tokens temporários e duas revisões. O reenvio foi impedido após desativar a automação e a troca de aparelho foi recusada. O instalador distribui os módulos e o uso continua optativo. O cofre e processos de jogos foram simulados.

- **1C.4** · Oito testes Linux passaram. Uma troca concluída é conferida e preservada. Uma troca parcial com arquivos reconhecidos reverte pelo backup verificado na sincronização seguinte. Se houver edição externa ou backup danificado, o marcador continua bloqueando. O atalho bloqueia enquanto houver marcador, sincronize com o jogo fechado para recuperar.

- **2A.1** · Em três janelas de 10 s por agente e um jogo, os picos com inotify caíram de 46,52 para 29,74 MB no PC e de 44,86 para 29,67 MB nos recompilados. CPU máxima entre janelas de 0,199% e 0,100% de um núcleo. Com varredura, 29,60 e 29,57 MB. Amostragem a cada 250 ms com RSS dos filhos diretos separado. Ainda faltam rede, desktop minimizado, carga real e teste prolongado. Passaram 97 testes.

- **2B.1** · Em 100 jogos com diretórios locais vazios, a mediana até o primeiro estado do monitor Switch caiu de 20,028 para 0,501 s. Em três janelas de 10 s, RSS máximo de 29,74 MB no PC e 29,72 no Switch entre inotify e varredura. Os 45 testes passaram. A medida é de inicialização do monitor em disco local, sem equivalência com latência de abertura de jogo ou WebDAV.

- **3A.1** · A seleção de atalhos .desktop, Lutris e não Steam exige confirmação sobre outra nuvem. A verificação local rejeita pastas inacessíveis, mudança de perfil configurado e nomes ambíguos. O resultado diferencia atalho ativo, Steam aberta e falta de confirmação. Foram 244 testes React e 204 Rust. Detecção automática de outras nuvens e pareamento físico seguem em aberto.

- **1C.5** · Os 36 testes JVM e lint de release passaram. O Android verifica a escolha com os dois identificadores de conteúdo disponíveis, relê o destino depois de gravar e só libera uma troca interrompida com conjunto completo ou restauração assistida. As verificações WebDAV dependem dos metadados do servidor e precedem a integração dos conjuntos v1 em 1C.6 e 1C.7.

- **3B.1** · O desktop soma a fila local e os conflitos no indicador. Android mostra o motivo por jogo e diferencia os aparelhos ao escolher. Os testes React passaram nos 244 casos, e o Android passou em 36 testes JVM e lint de release. A observação de usuários reais continua pendente.

- **2C.1** · A identificação inclui boot, filesystem local conhecido, dispositivo, inode, caminho, tamanho, mtime e ctime em ns. A transferência e a confirmação nova continuam verificando conteúdo. Em 25 comparações de dois slots com Django local, p95 de 14,02 ms e zero bytes de conteúdo de save transferidos. A medição exclui abertura do jogo e cofre.

- **3C.1** · A integração real com Django recusou escolha vencida, escolheu ambos os lados e desfez cada decisão com confirmação nas duas instalações. O perfil de teste foi lido de SQLite temporário com cofre simulado. React passou em 247 testes e Rust em 205. A reversão exige conjuntos com os mesmos caminhos e nenhuma mudança desde a decisão.

- **3A.2** · Em Jogos → Opções, o usuário escolhe a pasta já configurada. O agente recusa um caminho que mudou desde a confirmação. Teste HTTP com Django, 206 testes Rust, 247 React e novo teste da confirmação passaram. A adesão continua explícita.

- **1C.6** · O cliente Kotlin verificou o identificador de conteúdo da amostra Python, baixou os bytes em blocos e rejeitou redirecionamento, caminhos inválidos e conteúdo divergente. A suíte JVM com 38 casos e lint de release passou antes da integração da tela.

- **1C.7** · O Django temporário recebeu duas revisões, com confirmação e verificação de bytes no retorno ao Linux. O aplicativo inclui fila, leitura após aplicação, perfil fixo e recusa de estados de emulação no formato SRAM. A integração exercitou transporte e vínculo na JVM. O ciclo pela interface, permissões, callbacks e consumo do aparelho ainda exigem Android real.

- **2B.2** · WebDAV em loopback, um jogo vazio, três janelas de 10 s. Sem manutenção, os picos dos agentes caíram de 34,76 e 36,44 para 29,93 e 29,70 MB. Com manutenção ativa a pilha HTTP ainda ocupou 34,75 e 34,72 MB.

- **1C.8** · Se o prefixo ativo estiver vazio, o agente PC interrompe a restauração quando existe uma cópia divergente em outro prefixo. Uma cópia idêntica continua permitindo a primeira partida. Testes isolam HOME e os caminhos Steam.

- **2B.3** · Linux com curl do sistema, WebDAV local, manutenção ativa, três rodadas de 10 s. Picos de 29,45 MB no PC e 29,72 MB no agente Switch. CPU máxima entre as médias de 0,10% e 0,399% de um núcleo. O Switch com filhos chegou a 42,39 MB na janela e 112,73 MB na inicialização. Sem curl, os agentes mantêm a consulta Python.

- **4C.1** · A lista SAVE_SET_PUBLISH_KEYS limita novas publicações. A pausa e o retorno passaram na API e na fila do agente PC com Django local. A mudança depende da recarga da configuração de todos os processos.

- **4C.2** · O comando export_save_set conferiu duas raízes com nomes de arquivo iguais e reteve a revisão seguinte. Os testes recusaram vínculo diferente, ausência de confirmação e conteúdo alterado, truncado ou excedente. A validação dentro do jogo permanece em aberto.

### Verificação do piloto em 30/12/2026

**4C.3** · [Matriz e instruções de reprodução](../docs/validacao-universal.md). As suítes passaram com 341 testes Django em SQLite, 206 Rust e mais um teste Rust com Django real, 248 React e 41 Android na JVM. A checagem de tipos do desktop e o lint de release Android passaram. A integração local percorreu Linux → Kotlin → Linux em duas revisões. Foram 25 comparações sem mudanças com p95 de 15,35 ms e zero bytes de conteúdo de save transferidos.

O comando `make appimage` gerou `appimage/MemCard Desktop_0.1.0_amd64.AppImage` de 140,94 MiB. SHA-256 `9be4886817a7eef745b8afc7da6fe7eac4a6fe8610e435dec8b5884ee24f3469`. O ensaio com ambiente limpo conferiu os agentes PC 1.3.27 e Switch 2.6.17, o manifesto, os seis módulos de conjuntos, rclone e Ludusavi.

O piloto continua opcional. A ativação em outras plataformas, a importação de gravações legadas, as interrupções em todas as etapas, as medições durante partidas, a avaliação por usuários e a validação em aparelhos físicos permanecem abertas. Os testes usaram bancos temporários.

### Verificação do piloto em 31/12/2026

O protocolo v1 permanece opcional por jogo. Esta rodada usou bancos descartáveis, pastas sintéticas e credenciais temporárias, sem migração de saves reais.

| Verificação | Resultado |
|---|---|
| Django com SQLite | 366 testes aprovados |
| Desktop | 218 testes Rust e uma integração adicional com o Django local. Tipagem e 262 testes React aprovados |
| Android | 43 testes na JVM e lint de release aprovados. A integração com o Django executou duas revisões Linux → Kotlin → Linux |
| Sessão, fila e retomada | Perda do recibo com avanço remoto, importação e desfazer, falha de download, confirmação perdida e três tentativas concorrentes durante a sessão simulada |
| Desempenho | 25 comparações sem alteração em loopback, p95 de 13,96 ms. Em 25 chamadas do atalho com o save atualizado, p95 de 16,18 ms até chamar o processo simulado, sem transferência de conteúdo. A [matriz](../docs/validacao-universal.md) registra memória, CPU e inicialização em ensaios separados |
| Distribuição | AppImage de 141,00 MiB com agentes PC 1.3.33 e recompilados 2.6.22. SHA-256 e execução das ferramentas e agentes em ambiente limpo aprovados |

O AppImage gerado em `appimage/MemCard Desktop_0.1.0_amd64.AppImage` tem SHA-256 `dde16b63dfdde914045e51e08f71a48e23c556048150142c098342ec650d3ebe`. O código embarcado corresponde a `bdb99f4`. As medições de tempo anteriores a essa compilação continuam associadas às versões indicadas na tabela de medições.

O APK de teste local em `android/releases/pilot/memcard-universal-debug.apk` tem SHA-256 `bd76e3d105f3aad17461a3690c5e458a654568c614e03d09c36cb162b73e79fa`. O SDK validou a assinatura de depuração e o identificador separado `com.memcard.android.debug`. Para o piloto, use uma cópia independente em pasta exclusiva e um pareamento de teste. A compilação de depuração não foi publicada no painel. A chave é temporária e outra compilação pode exigir nova instalação.

### Condições para ampliar o piloto

1. Completar a matriz em dois aparelhos com jogo, núcleo, versão e formato identificados. Conferir uma restauração independente e o progresso dentro do jogo nas duas direções.
2. Repetir o protocolo de falhas com suspensão, perda de acesso, armazenamento cheio e mídia removida, incluindo dois perfis e a reversão da liberação. Terminar a cobertura de interrupções em cada etapa no Android.
3. Medir a abertura na LAN, o desktop minimizado, os tempos de quadro no PC e no portátil e a bateria no Android. Validar o primeiro uso, a acessibilidade e os fluxos em lote.
4. Concluir a integração com os demais clientes e formatos, a indexação das mudanças e a redução do trabalho em segundo plano. Os clientes nativos Windows e macOS e a avaliação de iOS e consoles continuam no [primeiro ciclo](roadmap-universal.md).
