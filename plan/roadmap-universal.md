# MemCard universal · plano de entrega

Referência inicial em [auditoria de 29/12/2026](../docs/analise-sincronizacao-universal.md), revisão 81139df. O objetivo é fechar o jogo em A e continuar em B sem abrir o MemCard, preservando cada progresso mesmo quando a rede cai.

## Situação em 31/12/2026

**Recomendação atual · piloto controlado.** Os cenários críticos reproduzidos na auditoria têm regressões automatizadas. O envio manual no desktop ganhou comparação por arquivo com o Django. A garantia ainda depende de todos os escritores respeitarem o protocolo. Agentes WebDAV, versões antigas, dispositivos móveis e gravações externas podem produzir versões concorrentes.

| Área | Evidência disponível | Falta para considerar excelente |
|---|---|---|
| Preservação | Testes de exclusão, conflito, captura instável e restauração interrompida | Recuperar conjuntos após queda real, inclusive com armazenamento cheio ou removido |
| Continuidade | Dois estados locais e rclone real em A → B → A, monitor reiniciado e perfil trocado | Confirmar a continuação dentro do jogo em aparelhos distintos, incluindo Android e perfis diferentes |
| Automação | Fila persistente, base por aparelho, atalhos e vínculo v1 explícito por jogo | Validar retomada após suspensão e perda de acesso em hardware real |
| Facilidade | Conexão e status simplificados, sucessos rotineiros silenciosos nos agentes novos | Medir o primeiro uso, reduzir passos para ativar vários jogos e testar a recuperação de conflitos sem suporte |
| Consumo | CPU até 0,20% por agente nas janelas de 5 s e pico de 30,01 MB em repouso | Reduzir consumo do desktop e medir em partida, com portátil e bateria |

**Estado do protocolo.** A publicação condicional por conjunto já funciona no piloto v1. O [segundo ciclo](roadmap-universal-02.md) detalha as entregas e os critérios de abertura. A [matriz de validação](../docs/validacao-universal.md) distingue simulações de partidas em hardware real. Permanecem pendentes a validação física, as medições durante o jogo, a revisão de primeiro uso e os clientes nativos adicionais.

## Regras de entrega

Cada fase tem um commit local com código, testes de regressão e evidência de validação. Separar subfases quando os clientes puderem ser lançados independentemente. Manter os formatos legados legíveis, preservar os arquivos originais e só promover um formato novo após testar a ida e volta. Usar dados sintéticos até a validação assistida com jogos reais. Distribuir clientes compatíveis antes de ativar mudanças de protocolo. Para reverter, manter as versões gravadas, desativar a função nova e permitir a recuperação pelo histórico.

## 1 · Proteger o progresso

- [x] 1A. Remover limpeza destrutiva e migração implícita no envio. Validar pacotes de outros dispositivos e impedir promoção de layout ambíguo. Exercitar rclone em diretório temporário.
- [x] 1B. Proteger sessões do PC e recompilados. Preservar conflitos e progresso offline, sem forçar uma direção no encerramento. Confirmar que uma nuvem alterada durante a partida não perde sua versão.
- [x] 1C. Garantir consistência entre arquivo, snapshot, índice e banco. Reproduzir mudança de bytes durante a captura e confirmar que a próxima varredura recupera o trabalho.
- [x] 1D. Impedir que atalho, observador e agendamento Android contornem a comparação, o modo manual ou o estado da sessão. Testar restauração offline e falha de rede.
- [x] 1E. Eliminar falso sucesso na bandeja e na visão geral. Reavaliar operações em lote no motor. Cobrir falhas parciais e status desconhecido.
- [x] 1F. Preservar progresso e cópias de segurança diante de uma exclusão remota em PC e recompilados.
- [x] 1G. Validar destinos e conteúdo de restauração nos recompilados. Reverter falhas de escrita e bloquear o envio de conjuntos parciais após interrupção.

## 2 · Contrato de sincronização

- [x] 2A. Fila durável nos monitores PC e recompilados. Testar 65 jogos, falhas consecutivas e reinício.
- [x] 2B. Recuperar a base v1 pelo recibo da operação do aparelho, inclusive após publicação de outra revisão entre uma resposta perdida e a repetição. Coberto em Python e Kotlin.
- [x] Identidade v1 por jogador, formato, perfil e conjunto de arquivos. Casos comuns de decisão para Python e Kotlin, incluindo primeira ligação, exclusão e colisão de nomes.
- [x] Revisões imutáveis no servidor, manifesto de caminhos e hashes, publicação condicional à base e confirmação por aparelho. Repetir o envio após perda de resposta. Em disputa entre A e B preservar as duas versões.
- [x] Vínculo v1 por jogo no Linux e no Android, importação revisada de uma pasta externa pelo desktop e recuperação de troca interrompida nas raízes dedicadas Linux.
- [ ] Completar a validação da publicação e recuperação nos demais clientes controlados. Manter WebDAV externo como origem de candidatos. Recuperar conjuntos interrompidos sem misturar arquivos.
- [x] 2C. Publicar um arquivo pela API e pelo painel com comparação da base e confirmação pelo conteúdo.
- [x] 2D. Usar a base revisada no envio manual do desktop e validar o recibo do servidor.
- [x] 2E. Reler a base do PC sob bloqueio e mesclar somente o jogo sincronizado entre processos.
- [x] 2F. Permitir que processos externos incluam trabalho na fila sem tomar o lugar do monitor.
- [x] 2G. Reagendar falhas do atalho PC com verificação de pasta, destino e ativação. Evitar a gravação de configuração antiga depois de jogar.
- [x] 2H. Retomar sessões dos recompilados somente no perfil e pasta de origem. Resguardar progresso local pendente durante troca de perfil.
- [x] 2I. Confirmar bytes do ZIP enviado pelos recompilados e conferir a repetição após resposta perdida nos dois agentes.

## 3 · Automação e interface

- [x] 3A. Conservar três destinos de conexão e reunir ferramentas avançadas em uma seção opcional. Separar presença no servidor de confirmação do cliente.
- [x] 3B. Usar padrões silenciosos e conservadores em novos agentes e manter escolhas explícitas.
- [x] Conferir pastas do outro agente gerenciado, proteger a escolha em caso de nuvem Heroic ativa e oferecer desfazer no Android e no Linux.
- [ ] Parear, mostrar jogos detectados e permitir ativação conjunta dos compatíveis. Uma única autoridade de escrita por pasta. Distinguir manual, somente backup, atalho e automático.
- [ ] Jogos, Pendências e Ajustes como navegação diária. Preservar ferramentas avançadas e rotas existentes. Indicar procedência, última confirmação e cópia local. Sucessos rotineiros silenciosos e conflitos reversíveis.
- [ ] Validar o percurso A → B → A com zero intervenções após parear, queda de rede, suspensão, reinício, dois perfis e perda de permissão.

## 4 · Desempenho

- [x] 4A. Reutilizar o hash remoto em conferências repetidas de ZIPs PC com revisão verificável.
- [x] Medir dois monitores com um e cem jogos, amostrar os filhos e verificar leituras em uma sessão simulada com concorrência.
- [ ] Sem mudanças, nenhuma transferência do conteúdo. Verificar metadados antes de preparar os arquivos e revalidar durante a publicação. Indexar mudanças no servidor e limitar memória por operação.
- [ ] Medir leituras reais e processos filhos. Orçamento inicial de 0,5% de um núcleo em repouso, 30 MB de RAM do agente, p95 de abertura adicional em LAN abaixo de 500 ms, zero leitura de saves durante a sessão controlada e aumento máximo de frametime de 2% no p95 e 3% no p99. Coletar amostras com e sem agente em PC e portátil e medir bateria no Android. Manter monitores opcionais enquanto faltar evidência.
- [x] 4B. Invalidar cache local do RetroArch quando o arquivo mudar mesmo com tamanho e data preservados.
- [x] 4C. Publicar mudanças de status imediatamente e renovar o estado inalterado a cada 30 segundos. Medir os monitores reais em Linux com um jogo temporário.

## 5 · Compatibilidade e lançamento

- [x] 5A. Preservar caminhos aninhados e slots homônimos dos adaptadores Android diretos.
- [x] 5B. Tornar a suíte reproduzível, inclusive o teste Rust com Django temporário.
- [x] 5C. Verificar o pacote Linux e os agentes distribuídos.
- [x] 5D. Recalcular versões, tamanhos e hashes a partir das fontes. Conferir que o AppImage contém exatamente os agentes e o manifesto do painel.
- [ ] Começar com Linux, Android, RetroArch e recompilados. Testar subpastas, múltiplas raízes, slots homônimos, versões e conversões reversíveis. Confirmar o progresso dentro do jogo em cada ponta.
- [ ] Desenvolver clientes nativos Windows e macOS e avaliar acesso permitido no iOS e consoles. Publicar matriz com versões validadas e limitações de cada cliente.
- [x] 5E. Executar as suítes em ambiente isolado, empacotar o desktop e ensaiar a recuperação de uma cópia independente com Django e dois agentes Linux. Registrar resultados e limitações por fase.
- [ ] Repetir a recuperação em aparelhos reais e verificar o progresso dentro do jogo antes da aprovação.

## Registro de validação

- **1A** · 40 testes passaram, incluindo rclone local com ZIP Android, arquivo de terceiro e legado. A migração explícita preserva itens fora do pacote. O layout Android precisa coincidir com uma instalação conhecida.

- **1B** · 59 testes passaram. Incluem divergência prévia, edição concorrente durante a partida, alteração offline de um lado e o relógio simulado do monitor.

- **1C** · 53 testes passaram. A captura instável não avança o índice, a varredura seguinte recupera o save e verify_snapshots identifica referências antigas inconsistentes.

- **1D** · 29 testes JVM e lintRelease passaram em Docker offline. A política de retentativa foi exercitada com timeout simulado e o backup alterado foi rejeitado antes da extração. Ainda falta instrumentação em aparelho para validar Shizuku, suspensão e escrita do provedor.

- **1E** · 238 testes React, typecheck, 199 testes Rust e 35 testes dos agentes passaram. Uma integração Rust com Django externo ficou ignorada. Verificação parcial não libera o selo, a bandeja descreve somente a última operação e ações rápidas reavaliam os saves.

- **1F** · 35 testes aprovados. Duas leituras seguidas de uma exclusão datada em 2099 preservaram o save e o backup ou metadados e impediram o reenvio automático. A exclusão local explícita continua disponível.

- **2A** · 44 testes direcionados aprovados. Os dois monitores entregaram 101 de 101 jogos em lotes de 64 ou menos. Retentativas de 15 a 300 s sobreviveram a reinícios e eventos durante o envio. A fila garante nova tentativa, ainda pode repetir uma publicação não confirmada. O benchmark trata leituras ausentes como desconhecidas. A suíte ampliada encontrou uma divergência anterior de interface na página de conexão.

- **4A** · 47 testes passaram. Duas comparações idênticas baixaram um ZIP no total via rclone local. Trocar o conteúdo sob o mesmo nome e tamanho obrigou nova leitura. WebDAV exige ETag forte, validado com HTTP simulado. A preparação local, a listagem e os pedidos de controle permanecem.

- **3A** · 19 testes passaram com as três opções de conexão, alerta de agente antigo e ferramentas avançadas recolhidas. O catálogo informa presença no servidor e identifica o atalho MemCard. Os testes de interface acompanham o fluxo compacto e verificam os arquivos e instaladores baixados. Validação visual em navegador ainda pendente.

- **3B** · 200 testes Rust aprovados, uma integração externa ignorada. Dos 44 testes Python, 43 passaram diretamente. A asserção sobre as opções de varredura passou na reexecução com a configuração exibida no painel. Novos perfis usam arquivos datados, sem limpeza automática, e pedem decisão na primeira divergência. Instalações com modo fixo e limpeza explícita ainda precisam de migração.

- **5A** · 32 testes JVM e lintRelease passaram. O cenário com dois núcleos e o mesmo nome de slot restaurou os dois conteúdos. O cliente aplica filtros, trata prefixos WebDAV, verifica tamanho e revalida a pasta no download. Uma árvore acima dos limites é recusada. A escrita de vários arquivos ainda não é transacional.

- **5B** · 291 testes Django, 238 React, 200 Rust e 32 JVM passaram. O teste Rust de integração antes ignorado foi executado separadamente e passou com Django real e dados sintéticos via panel/.venv/bin/python scripts/test-live-django.py. A tela simples deixou de carregar scripts, perfis e agentes avançados. A suíte distingue revogação de credencial inválida e simula a chamada HTTP efetivamente usada nos diagnósticos.

- **5C** · make appimage gerou appimage/MemCard Desktop_0.1.0_amd64.AppImage de 140,90 MiB. SHA-256 verificado em SHA256SUMS. O teste scripts/test-appimage-clean-env.sh executou os agentes PC 1.3.17 e Switch 2.6.5, rclone 1.70.3 e Ludusavi 0.31.0 sem depender de ferramentas no PATH do usuário. A janela gráfica não foi exercitada.

- **2C** · 41 testes de servidor e a integração HTTP passaram. Dois envios simultâneos produziram 200 e 409. Repetir o vencedor manteve o arquivo intacto. O servidor verifica a versão ativa por caminho e aceita o protocolo antigo sem base. Escritas WebDAV externas continuam fora da trava. O teste de retenção agora cria as duas cópias do mesmo dia longe da meia-noite UTC.

- **2D** · TypeScript e 242 testes React passaram. O cliente Rust foi testado contra Django real, inclusive com base obsoleta. A tela não usa a ordem da linha do tempo como base. O envio por servidor legado exige confirmação manual, e não há reenvio automático em caso de divergência.

- **4B** · 201 testes Rust passaram, incluindo substituição com data preservada em Unix. O teste de integração externa roda separadamente.

- **2E** · 83 testes passaram. Duas cópias antigas de estado convergem sem apagar outro jogo. Uma simulação não cria state.json e uma base ilegível bloqueia transferências.

- **2F** · 84 testes passaram. Uma segunda conexão registra edições durante a transferência, um segundo consumidor é recusado e a confirmação antiga preserva a edição nova.

- **2G** · 85 testes passaram. Com rede simulada, o jogo termina com código 7, o monitor reinicia com uma tarefa em andamento e entrega o progresso. A fila fica vazia. Com modo manual ou pasta alterada, o evento fica retido.

- **2H** · 103 testes passaram. Um envio offline de Alice sobrevive ao reinício com Bob, bloqueia a varredura automática desse jogo e volta a funcionar com Alice. O teste de sessão ativa não lê o conteúdo do jogo.

- **2I** · 19 testes universais passaram. Com rclone real local, o PC simulou A → B → A com duas bases, o mesmo caminho e Ludusavi simulado. A resposta perdida não criou um terceiro ZIP. Nos recompilados um byte alterado na confirmação bloqueou o avanço do estado e a repetição encontrou o ZIP correto. A confirmação adiciona uma leitura remota por envio.

- **1G** · 105 testes direcionados e 21 testes universais em rodada posterior passaram. Falha no segundo arquivo desfez as escritas, saída abrupta manteve o marcador e a cópia local. A recuperação de um conjunto parcial pede conferência do backup. Não houve ensaio com corte de energia real.

- **4C** · 23 testes universais passaram. A amostra inicial de 12 s registrou 12 gravações no PC e 6 nos recompilados. O teste com relógio controlado cobre renovação, transição para pausa e falha de escrita. A consulta de metadados de um destino local de recompilado dispensa o processo rclone.

- **5D** · 308 testes Django passaram na última rodada, incluindo dois manifestos idênticos e desatualizados. No desktop, typecheck, 242 testes React, 201 testes Rust e uma integração separada com Django passaram. A corrida HTTP confirmou um envio aceito, um conflito e repetição idempotente. O último ensaio Android continua sendo o de 5A. `make appimage` gerou `appimage/MemCard Desktop_0.1.0_amd64.AppImage` com 140,92 MiB. SHA-256 `4dead6e1c2cf038a0e199f9d2f5c0a218148f6295028e7c467814a18287a2bdb`. O teste em ambiente limpo comparou as fontes com os agentes extraídos e executou PC 1.3.21, Switch 2.6.10, rclone 1.70.3 e Ludusavi 0.31.0. A interface gráfica e aparelhos reais seguem sem validação.

### Repouso dos agentes · 4C

Comando de reprodução em Linux com rclone disponível, a partir da raiz do repositório.

```sh
python3 scripts/benchmark-agent-idle.py --seconds 60
```

Python 3.14.10, inotify, diretórios temporários, um jogo sem atividade, destino local, atualização e instalação automática de atalhos desativadas. A janela começa após o primeiro status. A CPU usa os tempos do processo e filhos já coletados, divididos pelo tempo decorrido. A memória é o maior RSS observado só no agente em amostras de 250 ms, em MB decimais. Os números são de uma execução por agente.

| Versão | Janela | CPU de um núcleo | Pico de RSS observado | Atualizações de status observadas |
|---|---:|---:|---:|---:|
| PC 1.3.20 | 12,03 s | 0,083% | 45,99 MB | 12 |
| PC 1.3.21 | 60,09 s | 0,050% | 46,36 MB | 2 |
| Recompilados 2.6.9 | 12,02 s | 0,749% | 44,46 MB | 6 |
| Recompilados 2.6.10 | 60,10 s | 0,017% | 44,90 MB | 1 |

As janelas têm durações diferentes e a resolução do relógio de CPU limita a precisão para valores baixos. Os eventos de status incluem somente mudanças de data do arquivo vistas pelo amostrador. Ainda faltam medições do app minimizado, dos picos de memória de filhos, da rede real, de escrita de saves em jogo e de tempos de quadro.
