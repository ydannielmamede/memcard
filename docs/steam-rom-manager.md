# Steam ROM Manager no Linux

O MemCard disponibiliza uma referência JSON de configuração para criar um parser
no Steam ROM Manager (SRM). O SRM não oferece um botão para importar um parser
JSON arbitrário pela interface; portanto, os campos precisam ser configurados no
editor de parsers.

O preset não instala nem executa scripts e não configura timers. A descoberta é
manual no SRM. Ele também não cria arquivos `.desktop` individuais no menu do
Linux; os atalhos gerados ficam na biblioteca da Steam.

Antes de começar, instale o Steam ROM Manager e a Steam no computador onde os
jogos estão instalados. Para buscar imagens no SteamGridDB, configure a chave da
API nas configurações locais do SRM; não inclua essa chave no preset nem a
compartilhe.

## Criar o parser

1. Na página **Conectar** do MemCard, escolha PC/Linux e baixe a **referência de
   configuração SRM**. O arquivo também está versionado em
   `panel/saves/presets/steam-rom-manager-memcard.json`.
2. No SRM, crie um parser do tipo **Glob-regex**.
3. Configure os campos principais conforme a tabela:

   | Campo no SRM | Valor |
   |---|---|
   | Parser title | `MemCard — Jogos Windows` |
   | ROMs directory | A pasta escolhida pela pessoa onde os jogos estão instalados |
   | Glob / regex | `**/${/^(?!(?:CrashReportClient|netImguiServer|UnityCrashHandler64|unins000|dxwebsetup|QuickSFV|vc_redist\.x(?:86|64))$)(.+)$/i}.exe` |
   | Compatibility tool | Proton Experimental |
   | Image providers | SteamGridDB e Steam CDN |
   | Online image query | `${fuzzyTitle}` |

   Deixe o Steam directory no valor padrão do SRM. Não use a pasta de saves do
   MemCard como diretório de jogos.
4. Salve e habilite o parser. Feche completamente a Steam antes de gravar os
   atalhos.
5. No SRM, clique em **Parse**. Revise os jogos e as artes encontrados; se
   necessário, corrija títulos ou imagens nessa etapa.
6. Clique em **Save to Steam**. Reabra a Steam e confira os jogos na biblioteca.

## Atualizar depois de instalar outro jogo

Instale ou extraia o jogo em qualquer subpasta dentro do diretório configurado
no parser. Quando a instalação terminar, feche a Steam, abra o SRM, clique em
**Parse**, revise o resultado e clique em **Save to Steam**. Essa etapa precisa
ser repetida após novas instalações.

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
- O JSON baixado é uma referência dos valores do parser, não um arquivo
  importável pela interface do SRM.
