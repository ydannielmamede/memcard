# Matriz de validação do MemCard

Ensaios de 30 e 31/12/2026. O protocolo de conjuntos v1 é opcional por jogo. Antes de habilitar, confira o [vínculo, o formato e o procedimento de recuperação](save-sets-v1.md). Os ensaios usaram progresso sintético, contas descartáveis e processos locais. Não há combinação de jogo e aparelho homologada para ativação automática em massa nesta rodada.

## O que foi verificado

| Percurso | Evidência reproduzível | Uso indicado |
|---|---|---|
| Linux A → Linux B → A | Django via HTTP, duas raízes, nomes de slot iguais, recibo perdido, conflito offline e desfazer. Aplicação interrompida em teste local | Piloto com pastas exclusivas e bloqueio cooperativo. A interface vincula uma raiz |
| PC → agente de recompilados → PC | Duas instalações Linux, dois tokens, perfil SQLite, execução simulada de jogo e cofre. Fila após falha e pausa, retomada, troca de aparelho e modo manual | Assistido por atalho. Confirmar os bytes aceitos pelas duas versões do jogo |
| Linux → Kotlin → Linux | Duas revisões de uma pasta, transporte Android na JVM, confirmação e leitura do novo arquivo no Linux | Piloto em pasta pública acessível. Permissões, interface e agendamento em aparelho pendentes |
| RetroArch entre aparelhos | Formato SRAM limitado a .srm, .sav e .rtc no servidor, Linux e Android | Validar núcleo, versão, região, subpastas, slots e gravação ao sair antes de ativar |
| JKSV ↔ recompilado | O agente Linux foi exercitado com arquivos de teste. O nome do formato não converte um save | Manter backup independente e conferir manualmente perfil e metadados no console |
| Linux ↔ portátil Linux | O contrato foi testado na mesma máquina | Validar suspensão, retomada, modo de jogo e fechamento pelo launcher no portátil |
| WebDAV antigo, SAF, Shizuku e root | Fluxos legados continuam separados. O servidor v1 só promove conjuntos completos validados | Não manter dois meios de gravação ativos na mesma pasta. A importação assistida de alterações externas continua pendente |

A sincronização automática só é segura quando o jogo está fechado durante a troca e o atalho acompanha o processo real. O monitor precisa estar ativo para retomar a fila em segundo plano. Uma aplicação bloqueada exige revisar o backup antes de liberar o jogo. O histórico no servidor cresce com as revisões e os conflitos. A retenção precisa ser dimensionada antes de ampliar o piloto.

## Heroic no Linux

A integração do agente PC também funciona com o fluxo de arquivos ZIP do MemCard. O teste de abertura abaixo usou esse fluxo. A loja precisa estar conectada no Heroic, que escolhe o prefixo, o Wine ou Proton e os argumentos de autenticação.

| Loja | Origem no Heroic | Validação |
|---|---|---|
| Epic Games | Legendary | LEGO Star Wars The Skywalker Saga chegou ao menu com **Continuar jogo** pelo atalho não Steam. A captura separada com Ludusavi e rclone locais incluiu os 22 arquivos do prefixo correto e conferiu o progresso byte a byte |
| GOG | GOG instalado e cache de títulos | Testes com dados sintéticos, incluindo ID numérico igual ao de outro jogo Steam |
| Amazon Games | Nile instalado e cache de títulos | Testes com dados sintéticos, incluindo localização Flatpak e seleção do executor |

O agente reconhece o executável instalado e desconsidera DLCs. Para GOG e Nile sem executável no catálogo, exige caminho de instalação correspondente e o mesmo título normalizado. Uma associação ambígua impede o redirecionamento automático. O atalho Steam preserva seu identificador. O Heroic nativo envolve o processo autenticado para sincronizar antes e depois da partida. O modo manual impede as transferências automáticas.

No Flatpak, a descoberta e a abertura não garantem que o aplicativo tenha acesso ao agente do host. A ativação automática do comando interno fica restrita ao Heroic nativo. Não use dois serviços de sincronização gravando simultaneamente na mesma pasta. A presença de um arquivo de configuração no prefixo criado pela Steam não comprova que o progresso foi capturado.

### Instalação na biblioteca local

Ao habilitar jogos de PC em uma biblioteca, o MemCard Desktop prepara `pc-games/` para jogos standalone e `heroic/` para instalações gerenciadas pelo Heroic. O monitor também cria a pasta em bibliotecas existentes quando o disco está disponível. A varredura de jogos standalone ignora `heroic/`. A identificação desses jogos continua a cargo do catálogo de instalações do Heroic.

Para novas instalações, o MemCard usa `MemCardLibrary/heroic/` da biblioteca padrão de PC. Se o Heroic nativo estiver aberto, a atualização aguarda o fechamento. O MemCard faz backup das preferências antes de substituir o caminho original `~/Games/Heroic` ou um destino anterior em `MemCardLibrary/heroic/`. Outros destinos personalizados são preservados. No Flatpak, selecione a pasta no Heroic e confira o acesso ao disco. Jogos instalados e prefixos existentes permanecem onde estão.

### Origem dos jogos de PC

Em **Jogos**, use **Todas as origens** para filtrar a grade ou a lista. O MemCard identifica a origem pelos dados do agente local. Uma instalação do Heroic mantém essa identificação mesmo com um atalho na Steam. Os detalhes também mostram a loja quando disponível. Entradas nativas da Steam aparecem como **Steam**. Atalhos não Steam sem vínculo reconhecido com outro launcher e jogos cadastrados pelo executável de desktop aparecem como **Standalone**. Jogos identificados pelo Lutris têm categoria própria. Um save no servidor sem correspondência local fica sem indicação de origem.

### Detecção automática a partir do agente PC 1.3.30

Mantenha o MemCard Desktop aberto ou na bandeja. Ative **Importar automaticamente** em **Jogos detectados nas pastas** para cadastrar instalações novas. O monitor verifica os arquivos de instalação e configuração do Heroic ao iniciar e em ciclos de aproximadamente cinco segundos. Alterações acionam uma conciliação local, sem backup ou consulta ao servidor durante a descoberta. A opção de descoberta completa do Ludusavi é independente.

- Aguarde o jogo aparecer antes da primeira partida. Abra pelo Heroic ou por um atalho que chame o Heroic. Um executável aberto diretamente pode pular a autenticação e o monitor de partida.
- Com a sincronização de atalhos ativada, o MemCard pode criar atalhos do Heroic no menu e, conforme a preferência, na área de trabalho. A criação na Steam exige um perfil único e a Steam fechada. Atalhos existentes têm prioridade.
- Quando o agente identifica um jogo do Heroic em um atalho não Steam, o MemCard Desktop atualiza o `.desktop` gerenciado para abrir pelo Heroic. O ícone e o identificador da Steam são mantidos. Para abrir pela Steam, use a biblioteca, o Big Picture ou **Abrir pela Steam** nos menus de contexto compatíveis. Se a atualização automática estiver desativada, use **Sincronizar .desktop**.
- O cadastro inicial pode existir sem save. Jogue, salve e feche. Confira a versão enviada antes de trocar de aparelho. O reconhecimento do título não garante cobertura dos caminhos de save pelo Ludusavi.
- A opção de sincronização de saves da loja no Heroic pausa o MemCard para esse título. A configuração individual tem prioridade sobre o padrão global. O modo manual permanece válido após uma reinstalação.
- Ao desinstalar, o cadastro e o histórico permanecem. Uma reinstalação com a mesma loja, identificador e raiz de configuração do Heroic pode mudar de pasta ou prefixo. A ausência temporária do disco e arquivos incompletos impedem a sincronização.

Em ambiente isolado, os três formatos de instalação foram simulados com um título do catálogo e um save sintético criado durante a sessão. O Ludusavi 0.31.0 e o rclone reais gravaram um ZIP local por execução. O teste conferiu o conteúdo e o caminho do primeiro save. A captura usa o catálogo local quando disponível e informa ao Ludusavi o prefixo Wine ou Proton do Heroic. O primeiro download do catálogo ainda requer conexão.

Para reconciliar os arquivos locais sem transferências, execute `~/.local/share/memcard-desktop/agents/memcard-pc-sync --heroic-refresh`. Use `--known-only` para restringir a atualização aos jogos cadastrados.

O agente PC desde a versão 1.3.29 exige uma versão superior, o SHA-256 correto e a versão correspondente no script para aceitar uma atualização automática. Um servidor antigo pode continuar usando o protocolo de saves sem substituir o comando de abertura do Heroic.

## Proteções dos conjuntos v1

- O PC 1.3.33 e o agente de recompilados 2.6.22 conferem as pastas da configuração padrão do outro agente ao vincular, revisar ou sincronizar. Sobreposição inclui subpastas e caminhos equivalentes por link simbólico. Configurações personalizadas fora dos caminhos gerenciados e programas externos continuam exigindo revisão manual.
- O PC verifica o estado atual da instalação Heroic nas operações manuais de conjuntos. A integração simulou a loja com nuvem ativa. As configurações do Heroic e das lojas podem mudar entre sessões.
- O ensaio em Linux interrompe a preparação de um download antes da troca. Depois, perde a resposta da confirmação e retoma sem novo download nem revisão duplicada. O mesmo percurso cobre importação de arquivos externos, mudança de conteúdo após revisão e desfazer.
- Em uma sessão de 250 ms com um processo de teste, o inotify não registrou acessos ao slot durante três tentativas concorrentes de sincronização pelo agente PC. O ensaio observa um arquivo sintético enquanto o atalho aguarda. Jogos, emuladores e outras ferramentas podem abrir seus próprios arquivos nesse intervalo.
- O teste Kotlin preserva a alternativa em armazenamento privado, relê o arquivo compactado e verifica a revisão e o conteúdo antes de desfazer. A confirmação de outra publicação com os mesmos bytes não concede autorização para desfazer uma escolha anterior.

O teste de reversão exportou a primeira revisão confirmada para um diretório independente durante a pausa de publicações. A tentativa de importar enquanto a pausa estava ativa foi bloqueada. Após a retomada, os dois clientes receberam a cópia antiga e, ao desfazer, recuperaram o progresso mais recente. O teste comparou os bytes das duas raízes e a quantidade de revisões no servidor. A prova dentro do jogo ainda depende da combinação escolhida.

## Desempenho observado

WebDAV local com rclone, inotify, manutenção habilitada, um jogo com pasta vazia, três amostragens de 10 segundos por agente. Os picos abaixo são os maiores valores observados entre rodadas. O custo na partida inclui os filhos diretos visíveis antes do primeiro estado do monitor. A coluna de CPU mostra a maior média de uma janela após esse estado, incluindo filhos que já terminaram.

| Agente | RSS em repouso | RSS com filhos na janela | RSS com filhos na partida | CPU de um núcleo |
|---|---:|---:|---:|---:|
| PC 1.3.27 | 29,45 MB | 29,45 MB | 105,14 MB | 0,10% |
| Recompilados 2.6.17 | 29,72 MB | 42,39 MB | 112,73 MB | 0,399% |

A consulta de metadados usa o curl do sistema no Linux quando disponível. O caminho Python anterior mediu 34,75 e 34,72 MB com a manutenção ativa. O custo do processo auxiliar entra na medição com filhos. A amostragem de RSS pode perder processos breves e somar páginas compartilhadas mais de uma vez. O servidor WebDAV e a janela desktop ficam fora dessa conta. Uma sincronização com dados ou uma sessão longa pode carregar mais módulos.

Em disco local com 100 diretórios vazios, a mediana até o primeiro estado do monitor de recompilados caiu de 20,028 para 0,501 s no ensaio da fase 2B.1. Na comparação de duas raízes Linux com índice válido, o teste HTTP mediu 25 consultas seguidas com p95 de 15,35 ms e zero bytes de conteúdo de save transferidos. O tempo de consulta exclui o cofre, o launcher e a abertura do jogo.

## Como reproduzir

Execute na raiz do repositório com as dependências locais de desenvolvimento. A opção Android exige Docker, a imagem local `memcard-android-builder:local` e o cache Gradle disponível para o build offline. O teste inicia Django em loopback com banco de teste e usa a rede do host no contêiner.

```sh
panel/.venv/bin/python scripts/test-live-django.py --android
panel/.venv/bin/python scripts/test-live-django.py --sets-only --measure-sessions
python3 scripts/benchmark-agent-idle.py --runs 3 --seconds 10 --webdav --maintenance
python3 scripts/benchmark-agent-idle.py --runs 3 --seconds 10 --games 100
python3 scripts/benchmark-agent-idle.py --runs 3 --seconds 10 --games 100 --polling
python3 scripts/agents-release.py --check
make appimage
(cd appimage && sha256sum -c SHA256SUMS)
bash scripts/test-appimage-clean-env.sh
```

## Ensaio para aprovar um jogo

Registre aparelho, sistema, versão do jogo e do núcleo, formato, método de abertura e um marco visível na partida. Use somente cópias com restauração ensaiada. Mantenha os dados pessoais fora dos registros.

1. Salve em A, feche pelo launcher e abra em B. Jogue até outro marco, feche B e confira o novo progresso em A. Repita após suspensão.
2. Desconecte B e salve. Interrompa o monitor, retome e reconecte. Confira que só aparece uma publicação. Depois, avance nas duas pontas offline e teste a escolha e a reversão.
3. Revogue acesso à pasta, desconecte a mídia, simule falta de espaço e interrompa a restauração. Confira a integridade do slot, do segundo perfil e dos backups em cada caso.
4. Compare com uma execução sem MemCard. Registre CPU e memória do desktop minimizado e dos filhos, bateria, latência de abertura p95, leitura de saves durante a sessão e tempo de quadro p95 e p99 na mesma cena.
5. Aplique o [roteiro do segundo ciclo](../plan/roadmap-universal-02.md) com pessoas usando o aplicativo pela primeira vez, incluindo teclado, leitor de tela, texto ampliado e telas pequenas. Guarde os resultados por combinação antes de ampliar a liberação.

## Medições locais de 31/12/2026

Linux, pastas sintéticas vazias, WebDAV em loopback, três rodadas de 5 s por cenário e agente. Para reproduzir, execute o comando abaixo com cada uma das opções indicadas na tabela. A inicialização é a mediana até o monitor ficar pronto. As duas últimas colunas trazem o maior RSS amostrado da árvore de processos em repouso e na inicialização do agente Switch. RSS somado pode contar páginas compartilhadas mais de uma vez.

```sh
python3 scripts/benchmark-agent-idle.py --runs 3 --games 100 --webdav --polling
```

| Jogos | Destino | Monitor | PC 1.3.31 (s) | Switch 2.6.18 (s) | Switch 2.6.19 (s) | Repouso (MB) | Início (MB) |
|---|---|---|---:|---:|---:|---:|---:|
| 1 | local | inotify | 0,280 | 0,412 | — | 29,59 | 108,88 |
| 1 | local | varredura | 0,281 | 0,386 | — | 29,64 | 103,13 |
| 1 | WebDAV | inotify | 0,281 | 0,747 | — | 29,79 | 111,20 |
| 1 | WebDAV | varredura | 0,282 | 0,724 | — | 29,74 | 112,32 |
| 100 | local | inotify | 0,306 | 0,487 | — | 30,01 | 106,41 |
| 100 | local | varredura | 0,306 | 0,436 | — | 29,81 | 105,91 |
| 100 | WebDAV | inotify | 0,306 | 31,040 | 1,725 | 29,85 → 29,35 | 114,79 → 109,81 |
| 100 | WebDAV | varredura | 0,282 | 27,718 | 1,692 | 29,92 → 29,45 | 114,43 → 110,80 |

O PC chegou a 29,59 MB em repouso e 41,90 MB na inicialização. A CPU em repouso chegou a 0,20% de um núcleo por agente, incluindo filhos já recolhidos. A descoberta agrupada evita uma consulta por pasta vazia na primeira varredura Switch. Os travessões indicam cenários sem repetição após a mudança. O pico de 30,01 MB ultrapassou por pouco a meta de 30 MB.

Em três janelas separadas de 5 s com `--desktop-pid`, o desktop que já estava em execução atingiu 225,46 MB no processo principal, 460,77 MB nos filhos e 686,23 MB somados, com CPU de 0,194%. A versão instalada e o estado da janela ficaram sem controle. Ainda é preciso repetir com o AppImage final minimizado. Estes tempos de inicialização do monitor não medem o p95 de abertura do jogo. Faltam ensaios longos com saves reais, portátil, bateria e tempos de quadro.

### Tempo do atalho e da transferência no mesmo computador

Com `--measure-sessions`, o Django temporário e os dois agentes executam no mesmo Linux. Em 25 sessões sem alterações, o p95 entre a entrada no atalho do agente PC e a chamada do processo simulado foi de 16,18 ms. O teste bloqueou qualquer tentativa de enviar ou baixar o conteúdo nesse intervalo e no encerramento. A comparação isolada do adaptador, em outra série de 25 chamadas, registrou p95 de 13,96 ms. O Python já estava carregado e o cofre era simulado. Ainda faltam o custo de inicialização dos processos, a latência da rede real, a descoberta, o cofre e o próprio launcher.

Cada arquivo sintético abaixo foi trocado três vezes. O cronômetro inicia com o save já escrito, antes de sincronizar A. Termina após B baixar, aplicar, reler e confirmar os bytes. O teste chama a sincronização de B imediatamente e compara o arquivo com a origem ao final. A compilação Android ocorreu em paralelo.

| Tamanho | Mediana | Mínimo | Máximo |
|---|---:|---:|---:|
| 64 KiB | 67,33 ms | 58,76 ms | 72,76 ms |
| 1 MiB | 79,42 ms | 78,46 ms | 103,72 ms |
| 8 MiB | 209,47 ms | 195,20 ms | 273,59 ms |

Essas medidas excluem o tempo até o monitor perceber o fechamento ou a próxima abertura. A meta de 500 ms para o p95 de abertura em LAN continua pendente.
