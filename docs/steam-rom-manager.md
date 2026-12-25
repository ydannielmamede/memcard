# Steam ROM Manager no Linux

O MemCard disponibiliza uma referência JSON e o script `memcard-srm.sh`, que
instala o parser diretamente no arquivo de configuração local do Steam ROM
Manager (SRM). Assim não é necessário instalar o CLI do SRM nem preencher os
campos do parser manualmente.

O script cria um backup, preserva os outros parsers e não adiciona jogos à
Steam. Feche o SRM antes de executá-lo. O preset não cria arquivos `.desktop`;
o script separado `memcard-srm-desktop.py` pode criar e manter esses launchers.

Antes de começar, instale o Steam ROM Manager e a Steam no computador onde os
jogos estão instalados. Para buscar imagens no SteamGridDB, configure a chave da
API nas configurações locais do SRM; não inclua essa chave no preset nem a
compartilhe.

## Configuração rápida pelo script

1. Abra e feche o SRM pelo menos uma vez para que ele crie a pasta de
   configurações. Feche-o completamente antes de continuar.
2. Na página **Conectar**, baixe **memcard-srm.sh** e execute:

   ```bash
   bash ~/Downloads/memcard-srm.sh
   ```

   O script detecta a pasta de configuração padrão do SRM e cria ou atualiza o
   parser `MemCard — Windows (Proton)` (executáveis `.exe` com Proton). Para
   jogos Linux nativos e recompilados (sem Proton), o MemCard Desktop oferece o
   preset separado `MemCard — Nativos / Recompilados` (categoria
   `${Nativos / Recompilados}`). Para uma instalação em caminho personalizado,
   passe a pasta `userData` como primeiro argumento.
3. Abra o SRM, selecione a pasta de jogos no campo **ROMs directory**, clique
   em **Parse** e revise o resultado. Quando estiver pronto, clique em
   **Save to Steam**.

O script grava o arquivo `userConfigurations.json` dentro de
`~/.config/steam-rom-manager/userData`. Se essa pasta não for encontrada, abra
o SRM uma vez e feche-o; também é possível informar a pasta manualmente:

```bash
bash ~/Downloads/memcard-srm.sh "/caminho/para/steam-rom-manager/userData"
```

O caminho também pode ser definido por `SRM_USER_DATA_DIR`. Antes de modificar
um arquivo existente, o script cria uma cópia com o sufixo
`.memcard-backup-<data-hora>`. Ele atualiza somente o parser com o nome
`MemCard — Windows (Proton)` (e atualiza parsers legados `MemCard — Jogos Windows`
com o mesmo `parserId`), preserva o ID e uma pasta de jogos já configurada,
e mantém os demais parsers intactos.

## Configuração manual (opcional)

Se preferir não executar o script, baixe a referência JSON e preencha os campos
manualmente. O tipo do parser é **Glob-regex**; escolha a pasta de jogos na
interface do SRM. O padrão de busca recursiva termina em `*.exe` e exclui
instaladores e componentes auxiliares conhecidos.

## Atualizar depois de instalar outro jogo

Instale ou extraia o jogo em qualquer subpasta dentro do diretório configurado
no parser. Quando a instalação terminar, feche a Steam, abra o SRM, clique em
**Parse**, revise o resultado e clique em **Save to Steam**. Essa etapa precisa
ser repetida após novas instalações.

O parser procura executáveis `.exe` recursivamente e ignora alguns instaladores
e componentes auxiliares conhecidos. Jogos que incluem vários executáveis
principais podem exigir revisão da seleção no SRM antes de salvar.

## Criar atalhos .desktop sincronizados com a Steam

Na página **Conectar**, baixe `memcard-srm-desktop.py`. Depois de salvar os
atalhos pelo SRM, execute:

```bash
python3 ~/Downloads/memcard-srm-desktop.py --sync
```

O script cria launchers no menu de aplicativos e na pasta Desktop. Eles usam
`steam://rungameid/<ID>` para chamar a própria entrada da biblioteca Steam;
não iniciam o executável diretamente. Portanto, o botão **Play** e o launcher
`.desktop` usam o mesmo AppID não-Steam, as mesmas opções de inicialização e a
mesma configuração/prefixo Proton. O script também copia o ícone associado ao
atalho no SRM/Steam, procurando primeiro apenas arquivos de ícone explícitos
(`*_icon.ico`, `.png`, `.jpg` ou `.webp`) em `userdata/<conta>/config/grid` e
`appcache/librarycache`. Não usa capas, banners ou outras artes retangulares
como ícone do desktop. Se não houver um ícone local, consulta a categoria
**Icons** da API do SteamGridDB pelo título, baixa o primeiro ícone disponível
(inclusive ICO e WebP) e o mantém em cache para reutilização. Arquivos de cache
antigos que poderiam conter capas são ignorados e substituídos por um cache
com nome próprio de ícone. É necessária conexão com a internet na primeira
sincronização de cada ícone ausente; falhas da API são avisadas e não impedem
a criação do launcher.

Essa execução é manual e termina ao concluir; não instala timers nem deixa
processos em segundo plano. Repita `--sync` depois de salvar novos atalhos no
SRM. O script possui uma opção separada `--install-service` para quem decidir
explicitamente habilitar um timer `systemd --user` de um minuto; ela não é
usada pelo comando padrão nem recomendada como parte da configuração normal.
Para remover um timer instalado anteriormente:

```bash
python3 ~/.local/bin/memcard-srm-desktop.py --uninstall-service
```

Os `.desktop` já criados permanecem. O formato `shortcuts.vdf` não identifica
de forma confiável quais entradas vieram do SRM, então o script cria launchers
para todas as entradas não-Steam encontradas. Ele não apaga atalhos
automaticamente e preserva arquivos com o mesmo nome que não tenham sido
criados pelo MemCard. Se não houver imagem em nenhuma fonte local e o
SteamGridDB não disponibilizar um ícone, o launcher é criado sem ícone próprio;
uma capa nunca é usada como substituto.

## Mesmo save entre atalhos SRM e Steam

Cada atalho não-Steam do SRM pode receber um prefixo Proton próprio. Para usar o
mesmo progresso ao abrir o jogo pela Steam ou pelo atalho SRM, instale o agente
**PC/Linux (Ludusavi)** do MemCard. O agente lê os atalhos Steam não-Steam, os
associa ao nome de jogo do Ludusavi e envolve os IDs encontrados com sync antes
e depois de cada sessão. Assim, os prefixos permanecem separados, mas os saves
são sincronizados pelo MemCard. Não abra o mesmo jogo simultaneamente pelos
dois atalhos.

Após atualizar o agente, execute `~/.local/bin/memcard-pc-sync --scan` uma vez
com a Steam fechada para envolver atalhos já existentes. A descoberta de novos
jogos é manual/sob demanda via `~/.local/bin/memcard-pc-sync --scan` (o monitor
`--watch` não executa varreduras periódicas automáticas do Ludusavi). O nome do
atalho SRM precisa corresponder ao título reconhecido pelo Ludusavi; verifique
o resultado com `~/.local/bin/memcard-pc-sync --status`.

## Capas, ícones e imagens

O preset habilita SteamGridDB e Steam CDN como provedores de imagens. A
disponibilidade depende do título e dos provedores configurados no SRM; quando
uma imagem não for encontrada, é possível selecioná-la manualmente na revisão
do parse. Capas, banners, logos e ícones disponíveis podem ser revisados nos
slots de imagem correspondentes antes de salvar.

As imagens selecionadas no SRM são as artes dos atalhos dentro da Steam. Para
o launcher do Linux, o script seleciona especificamente o ícone do SRM/Steam ou
a categoria **Icons** do SteamGridDB; não reaproveita a capa como ícone.

## Observações

- O preset deixa o diretório de jogos vazio intencionalmente: cada pessoa deve
  configurá-lo no próprio SRM.
- O parser direciona os atalhos para Proton Experimental por padrão.
- O SRM recomenda manter a Steam fechada durante **Save to Steam**; se ela
  estiver aberta, a atualização de coleções pode não aparecer corretamente.
- O JSON baixado é uma referência dos valores do parser, não um arquivo
  importável pela interface do SRM.
