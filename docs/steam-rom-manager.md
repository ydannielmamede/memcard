# Steam ROM Manager no Linux

O MemCard disponibiliza um preset importável do Steam ROM Manager (SRM) para
encontrar executáveis `.exe` em uma pasta escolhida pela própria pessoa, registrar
os jogos como atalhos não-Steam e buscar artes para a biblioteca da Steam.

O preset não instala nem executa scripts e não configura timers. A descoberta é
manual no SRM. Ele também não cria arquivos `.desktop` individuais no menu do
Linux; os atalhos gerados ficam na biblioteca da Steam.

Antes de começar, instale o Steam ROM Manager e a Steam no computador onde os
jogos estão instalados. Para buscar imagens no SteamGridDB, configure a chave da
API nas configurações locais do SRM; não inclua essa chave no preset nem a
compartilhe.

## Importar o preset

1. Na página **Conectar** do MemCard, escolha PC/Linux e baixe **Preset do Steam
   ROM Manager**. O arquivo também está versionado em
   `panel/saves/presets/steam-rom-manager-memcard.json`.
2. No SRM, use a opção de importar preset/configuração e selecione o JSON baixado.
3. Abra o parser **MemCard — Jogos Windows** e escolha, em **ROMs directory**, a
   pasta onde seus jogos estão instalados. Não use a pasta de saves do MemCard.
4. Confirme que o parser está habilitado e que a compatibilidade está definida
   para Proton Experimental. Se preferir outra versão do Proton, altere a opção
   no SRM.
5. Feche completamente a Steam antes de gravar os atalhos.
6. No SRM, clique em **Parse**. Revise os jogos e as artes encontrados; se
   necessário, corrija títulos ou imagens nessa etapa.
7. Clique em **Save to Steam**. Reabra a Steam e confira os jogos na biblioteca.

## Atualizar depois de instalar outro jogo

Instale ou extraia o jogo em qualquer subpasta dentro do diretório configurado
no parser. Quando a instalação terminar, feche a Steam, abra o SRM, clique em
**Parse**, revise o resultado e clique em **Save to Steam**. Essa etapa precisa
ser repetida após novas instalações; importar o preset não inicia uma varredura
automática.

O parser procura executáveis `.exe` recursivamente e ignora alguns instaladores
e componentes auxiliares conhecidos. Jogos que incluem vários executáveis
principais podem exigir revisão da seleção no SRM antes de salvar.

## Capas, ícones e imagens

O preset habilita SteamGridDB e Steam CDN como provedores de imagens. A
disponibilidade depende do título e dos provedores configurados no SRM; quando
uma imagem não for encontrada, é possível selecioná-la manualmente na revisão
do parse. Capas, banners, logos e ícones disponíveis podem ser revisados nos
slots de imagem correspondentes antes de salvar.

Essas imagens são as artes dos atalhos dentro da Steam. O preset não cria
launchers `.desktop` nem define um ícone de aplicativo individual no menu do
Linux.

## Observações

- O preset deixa o diretório de jogos vazio intencionalmente: cada pessoa deve
  configurá-lo no próprio SRM.
- O parser direciona os atalhos para Proton Experimental por padrão.
- O SRM recomenda manter a Steam fechada durante **Save to Steam**; se ela
  estiver aberta, a atualização de coleções pode não aparecer corretamente.
- Para importar novamente ou restaurar o parser, baixe o preset atualizado no
  painel. Verifique a opção de importação do SRM para preservar os demais
  parsers já configurados.
