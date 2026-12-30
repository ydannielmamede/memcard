# MemCard

<div align="center">
  <img src="panel/static/icons/icon.svg" width="88" alt="Ícone do MemCard">
  <h2>Seus saves em todos os dispositivos.<br>Seu histórico sempre à mão.</h2>
  <p>
    Um servidor pessoal para sincronizar, organizar e proteger saves de jogos.
    Hospede em casa ou em um servidor seu — seus arquivos continuam sob seu controle.
  </p>
  <p><strong>RetroArch · Nintendo Switch · PC · Android · iPhone · portáteis</strong></p>
  <p>
    <a href="#recursos">Conheça os recursos</a> ·
    <a href="#como-funciona">Como funciona</a> ·
    <a href="#instalação-rápida-5-passos">Instalação rápida</a>
  </p>
</div>

**Piloto de sincronização entre aparelhos.** Para testar a continuidade entre Linux e Android, consulte a [matriz de compatibilidade e medições](docs/validacao-universal.md) e o [guia para vincular e recuperar saves](docs/save-sets-v1.md).

## Veja o MemCard

| Catálogo e histórico de saves | Assistente para conectar dispositivos |
|---|---|
| <img src="docs/images/painel-catalogo.png" alt="Painel real do MemCard com catálogo de jogos e versões" width="100%"> | <img src="docs/images/assistente-conexao.png" alt="Assistente real do MemCard com opções de conexão para Switch, RetroArch, PC e emuladores" width="100%"> |

<sub>Capturas da instância real; usuário e dados de conexão foram ocultados. As capas foram substituídas pelas iniciais dos nomes dos jogos.</sub>

## O que é o MemCard?

O MemCard reúne em um só lugar a sincronização e o histórico dos saves dos seus jogos. Em vez de depender de um serviço de nuvem específico, você hospeda o servidor e conecta cada aparelho pela integração mais adequada: WebDAV nativo, configuração pronta ou agente de sincronização.

Assim, fica mais fácil continuar um jogo em outro dispositivo, recuperar uma versão anterior e perceber quando dois aparelhos têm saves diferentes.

## Recursos

- **Sincronização para diferentes plataformas:** RetroArch (Cloud Sync), Nintendo Switch com JKSV, jogos de PC com Ludusavi e agentes MemCard, além de emuladores standalone e Android.
- **Histórico de versões:** o scanner indexa os saves, registra versões com hashes e mantém snapshots para recuperação, com regras de retenção configuráveis.
- **Conflitos visíveis e resolvíveis:** divergências relevantes ficam destacadas no painel para você comparar as versões e escolher como prosseguir.
- **Painel para encontrar seus jogos:** catálogo com busca, filtros, favoritos, capas, atividade recente e download de versões anteriores.
- **Conexão guiada:** o assistente prepara arquivos e instruções para os clientes compatíveis, sem precisar montar cada configuração do zero.
- **Servidor sob seu controle:** implantação em Docker Compose, armazenamento local e opções de HTTPS, alertas no Telegram e diagnóstico operacional.

## Como funciona

```text
Seus dispositivos
       ⇅
WebDAV e integrações por cliente
       ⇅
Servidor MemCard ── Scanner ── Histórico e snapshots
       ⇅
Painel web: catálogo, versões e conflitos
```

O WebDAV recebe e disponibiliza os arquivos. O scanner acompanha a pasta de saves e atualiza o catálogo e o histórico; o painel permite consultar versões e tratar conflitos. O modo padrão é conservador: restauração de arquivos no diretório de saves permanece desativada até ser habilitada explicitamente.

As integrações variam conforme o aparelho: o RetroArch usa o Cloud Sync nativo; no Switch, o JKSV usa WebDAV; no PC, agentes MemCard trabalham com Ludusavi e rclone. A aba **Conectar** explica e prepara cada opção.

## Documentação

- [Clientes e compatibilidade](docs/clients.md)
- [Preset do Steam ROM Manager](docs/steam-rom-manager.md)
- [Operação e manutenção](docs/operations.md)
- [Segurança, HTTPS e segredos](docs/security.md)
- [Backup e recuperação](docs/backup-recovery.md)
- [Troubleshooting](docs/troubleshooting.md)
- [Escala e PostgreSQL](docs/scale.md)
- [Desenvolvimento e CI](docs/development.md)
- [Governança técnica](docs/governance.md)
- [Changelog](CHANGELOG.md)

---

## Pré-requisitos

Um servidor Linux (PC antigo, mini PC, Raspberry Pi, VPS, etc.) com:
- **Git**
- **Docker** e **Docker Compose** (`docker compose version`)

---

## Instalação rápida (5 passos)

### 1. Baixe o projeto

```bash
git clone https://github.com/ydannielmamede/memcard.git
cd memcard
```

### 2. Crie as pastas no servidor

```bash
./scripts/setup-server-dirs.sh /srv/saves
mkdir -p data/panel
```

> Isso cria `/srv/saves/{retroarch,jksv,pc,standalone}` para os seus saves e `data/panel` para o banco de dados e snapshots do painel, já com as permissões do seu usuário.

### 3. Configure o arquivo `.env`

Copie o modelo:

```bash
cp .env.example .env
```

Antes de editar o `.env`, pegue estas 3 informações no terminal do servidor:

```bash
# 1. Seu UID e GID (geralmente ambos são 1000)
id -u && id -g

# 2. IP do servidor na rede local (ex: 192.168.0.10)
hostname -I

# 3. Gere uma SECRET_KEY aleatória
python3 -c "import secrets; print(secrets.token_urlsafe(50))"
```

Agora abra o `.env` (`nano .env`) e preencha apenas o essencial:

```env
PUID=1000
PGID=1000

# Usuário e senha para conectar seus aparelhos (evite espaços, aspas e $)
WEBDAV_USER=memcard
WEBDAV_PASS=crie-uma-senha-forte

# IP do servidor na rede local (e porta, caso 8080 já esteja ocupada)
WEBDAV_BIND_IP=192.168.0.10
WEBDAV_PORT=8080

# Cole a chave gerada acima (não use $ na chave)
SECRET_KEY=cole-aqui-a-chave-gerada
```

Escolha como você vai acessar o painel web no mesmo `.env`:

- **Opção A — Só na rede local (mais simples, via HTTP):**
  ```env
  PANEL_BIND_IP=0.0.0.0
  ALLOWED_HOSTS=localhost,127.0.0.1,192.168.0.10
  CSRF_TRUSTED_ORIGINS=http://192.168.0.10:8000
  SESSION_COOKIE_SECURE=False
  CSRF_COOKIE_SECURE=False
  ```
- **Opção B — Com domínio próprio e HTTPS (via Nginx Proxy Manager / reverse proxy):**
  ```env
  PANEL_BIND_IP=127.0.0.1
  ALLOWED_HOSTS=localhost,127.0.0.1,saves.seu-dominio.com
  CSRF_TRUSTED_ORIGINS=https://saves.seu-dominio.com
  SESSION_COOKIE_SECURE=True
  CSRF_COOKIE_SECURE=True
  ```

> **Porta já em uso?** Se o servidor já usar a porta `8080` ou `8000` em outro serviço, basta alterar `WEBDAV_PORT` (ex: `8085`) ou `PANEL_PORT` (ex: `8005`) no `.env` — e lembrar de atualizar a porta em `CSRF_TRUSTED_ORIGINS` (se usar a Opção A) e nos clientes.

### 4. Suba o servidor

```bash
docker compose up -d --build
```

Confirme que os 3 containers estão rodando:

```bash
docker compose ps
```

### 5. Crie seu login do painel e teste

Crie o usuário administrador do painel:

```bash
docker compose exec panel python manage.py createsuperuser
```

Pronto! Agora:
- **Painel Web:** acesse `http://<IP-DO-SERVIDOR>:8000` (Opção A) ou `https://saves.seu-dominio.com` (Opção B).
- **Teste rápido do WebDAV** (troque usuário, senha e IP pelos do seu `.env`):
  ```bash
  curl -f -u "memcard:sua-senha" -T /etc/hostname http://192.168.0.10:8080/retroarch/teste.txt
  curl -f -u "memcard:sua-senha" -X DELETE http://192.168.0.10:8080/retroarch/teste.txt
  ```
  Se ambos executarem sem erro, o servidor está 100% funcionando.

---

## Conectando seus dispositivos

Abra a aba **Conectar** no painel web (`http://<IP-DO-SERVIDOR>:8000/connect/`) para copiar ou baixar os arquivos já preenchidos com o IP, usuário e senha do seu servidor:

- **RetroArch (PC, Android, iPhone, RG35XX Plus / muOS, Switch):**
  - URL WebDAV: `http://<IP-DO-SERVIDOR>:8080/retroarch/` (ou seu domínio HTTPS para celular).
  - Baixe o `retroarch.cfg.snippet` pela aba **Conectar** (edite sempre com o RetroArch **fechado**).
  - Deixe *Write Saves/States to Content Directory* **desligado**, organização por core **ligada**, *Destructive Cloud Sync* **desligado** e `cloud_sync_sync_mode = "0"`. No muOS, desligue *Auto Load State*.
- **Nintendo Switch (JKSV) + Sync Switch ↔ PC (Recomps, Eden, Ryujinx):**
  - Baixe o `webdav.json` na aba **Conectar** → **Switch (JKSV)** e copie para `sdmc:/config/JKSV/webdav.json`.
  - A descoberta de recomps e a sincronização periódica ficam desativadas por padrão para evitar varreduras durante a gameplay. Execute `~/.local/bin/memcard-switch-sync --scan` para descobrir jogos manualmente e `~/.local/bin/memcard-switch-sync` para sincronizar quando quiser. O monitor local continua observando saves dos jogos já configurados; wrappers ainda sincronizam ao abrir/fechar o jogo.
- **PC moderno (Ludusavi + rclone):**
  - Na aba **Conectar** → **PC (Ludusavi + rclone)**, instale o agente MemCard. Cada backup alterado é enviado como um ZIP por jogo, com timestamp `DD-MM-AAAA_HH-MM-SS`; o painel guarda cada ZIP como uma versão única.
  - A descoberta de jogos instalados é manual para evitar varreduras durante a gameplay. Execute `memcard-pc-sync --scan` quando quiser detectar jogos novos; o monitor em segundo plano continua sincronizando os jogos já configurados.
  - Cache regenerável de shaders (`CachedShaders`), logs (`*.log`, `output_log.txt`) e dumps/diretórios de crash são excluídos do ZIP e dos hashes de sincronização; os arquivos de progresso e metadados Ludusavi continuam preservados.
  - Pastas PC antigas são convertidas para ZIP e só os arquivos soltos são removidos depois de validar o arquivo compactado.
  - Em uma instalação nova, o agente restaura automaticamente o save remoto antes de sincronizar quando ainda não existe save local. Para jogos Wine/standalone, abra pelo atalho do jogo criado/gerenciado pelo MemCard para sincronizar antes de iniciar e ao fechar; jogos com wrapper são excluídos do watcher contínuo para evitar snapshots intermediários durante a sessão. Conflitos antigos são marcados como resolvidos automaticamente quando os hashes locais e remotos convergem.
  - Para jogos standalone no Linux, use o **Assistente para criar atalhos standalone** na aba **Conectar**: ele seleciona jogo/executável/prefixo Wine, gera o `.desktop` e o script wrapper, e configura o agente sem exigir Steam, Heroic ou Lutris.
- **Emuladores standalone e Recomps N64:**
  - Na aba **Conectar** → **Standalone / Android**, use `rclone copy` (1 aparelho) ou `rclone bisync` (2+ aparelhos).
  - Para converter saves *raw* de recomps de N64 (ex.: *Zelda64Recomp*) ↔ `.srm` do RetroArch (`Mupen64Plus-Next`), use `scripts/n64-recomp-srm.py`.

---

## Extras opcionais

Depois que o servidor estiver rodando, você pode ativar o que quiser editando o `.env` e rodando `docker compose up -d`:

- **Sincronizar fora de casa (Tailscale):** defina `WEBDAV_TAILSCALE_IP=100.x.y.z` no `.env` e descomente a linha correspondente em `docker-compose.yml`.
- **Domínio com HTTPS (Nginx Proxy Manager):** crie um Proxy Host apontando para a porta `8000` do container `memcard-panel` (os arquivos estáticos já são servidos pelo próprio container).
- **Capas e banners dos jogos:** crie uma chave gratuita no SteamGridDB e preencha `STEAMGRIDDB_API_KEY`. As capas podem ser buscadas pelo painel; o banner é carregado automaticamente ao abrir a página do jogo.
- **Alertas no Telegram (conflitos e falta de sync):** preencha `TELEGRAM_BOT_TOKEN` e `TELEGRAM_CHAT_ID`.
- **Restaurar saves direto pelo painel:** por segurança, o painel monta `/srv/saves` em modo somente leitura (`SAVES_MOUNT_MODE=ro`). Se quiser liberar o botão **Usar esta versão**, mude no `.env`:
  ```env
  SAVES_MOUNT_MODE=rw
  ALLOW_RESTORE=True
  ```
- **Backup externo dos saves:** configure um destino (HD externo ou nuvem via `rclone`) e rode:
  ```bash
  BACKUP_DEST="remoto:memcard-backup" ./scripts/backup-server.sh
  ```

Para cenários de proxy/HTTPS, headers confiados, rotação de chaves e diagnóstico
de deployment, siga o [runbook de proxy e segredos](docs/deployment-proxy.md).
O comando `docker compose exec panel python manage.py check_memcard_deploy`
exibe alertas configuracionais também disponíveis na aba **Segurança & Auditoria**.
Para frequência de integridade, verificação de backup e teste periódico de
recuperação, consulte o [runbook de backup e recuperação](docs/backup-recovery.md).

---

## Resolução de conflitos

O painel nunca sobrescreve um save sozinho:

1. Um conflito só é aberto em sinais reais de divergência de saves de bateria (`.srm`/`.sav`/`.dsv`): cópia preservada em `deleted/`, arquivo `.sync-conflict-*`, sobrescrita por uma versão com data mais antiga que a ativa, ou dois dispositivos distintos enviando hashes diferentes dentro de `CONFLICT_WINDOW_MINUTES` (padrão: 30 min). Syncs normais em sequência no mesmo aparelho (e arquivos auxiliares como `.rtc`) apenas criam novas versões no histórico.
2. Abra o conflito, baixe as versões candidatas e teste no emulador.
3. No modo padrão (somente leitura), coloque o arquivo escolhido na pasta de saves e clique em **Escolher esta e marcar resolvido**. Com `ALLOW_RESTORE=True`, clique em **Usar esta versão** (todas as outras versões continuam no histórico).
4. No aparelho que ficou desatualizado, mova o save local antigo para fora da pasta antes do próximo sync.

---

## Comandos úteis (Docker)

| Ação | Comando |
| --- | --- |
| Ver logs em tempo real | `docker compose logs -f` |
| Atualizar e reiniciar | `git pull && docker compose up -d --build` |
| Forçar varredura de saves agora | `docker compose exec panel python manage.py scan_saves` |
| Recalcular SHA-256 de tudo | `docker compose exec panel python manage.py scan_saves --full` |
| Baixar capas faltantes | `docker compose exec panel python manage.py fetch_covers` |
| Simular limpeza de versões antigas | `docker compose exec panel python manage.py prune_versions --dry-run --gc-orphans` |
| Simular GC de snapshots órfãos | `docker compose exec panel python manage.py gc_snapshots --dry-run` |
| Remover snapshots órfãos (GC) | `docker compose exec panel python manage.py gc_snapshots --confirm` |
| Testar envio de alertas Telegram | `docker compose exec panel python manage.py check_alerts --force` |
| Disparar varredura via Webhook | `curl -X POST -H "Authorization: Bearer $SCAN_WEBHOOK_TOKEN" http://<IP>:8000/api/scan/` |

---

## Procedimentos seguros e evolução

Mudanças em persistência, sincronização, restauração ou clientes devem seguir os documentos de preparação da Etapa 0:

- [Registro de etapas e responsáveis](plan/docs/etapa-0-tracker.md)
- [Matriz de compatibilidade de clientes](plan/docs/matriz-compatibilidade.md)
- [Versionamento, migrações e rollback](plan/docs/versionamento-migracao-rollback.md)
- [Checklist de Pull Request](.github/PULL_REQUEST_TEMPLATE.md)

Qualquer operação destrutiva exige primeiro um backup externo confirmado e a verificação de snapshots. Com `ALLOW_RESTORE=False` (padrão), o painel nunca deve escrever no diretório de saves.

---

## Desenvolvimento local (sem Docker)

```bash
cd panel
uv sync --locked --group dev
uv run python manage.py migrate
uv run python manage.py createsuperuser
uv run python manage.py scan_saves
DEBUG=True uv run python manage.py runserver
```

Comandos locais equivalentes à rotina de qualidade:

```bash
make test   # suíte Django dentro de panel/
make lint   # Ruff + sintaxe dos scripts shell
make check  # migrations, compileall e django check --deploy
make build  # imagem Docker do painel
make integration # stack Docker efêmera (WebDAV → scanner → painel)
make ci     # validações locais e integração Docker
make coverage # suíte com cobertura XML/HTML e metas por módulos críticos
```

Hooks opcionais de pre-commit:

```bash
cd panel
uv sync --locked --group dev
uv run pre-commit install
uv run pre-commit run --all-files
uv run pre-commit uninstall  # desabilita temporariamente
```

Os hooks não são obrigatórios e não impedem instalação ou contribuição sem Docker.

### Agentes PC e Switch

Os arquivos em `panel/saves/client_scripts/` são a fonte única dos agentes distribuídos
pela página Conectar. Os links em `scripts/switch-pc-sync.py` e
`scripts/pc-save-sync.py` preservam os comandos históricos e devem apontar para essa
fonte única. Para validar, gerar o manifesto de release e incluir versão, commit,
checksum SHA-256 e tamanho dos artefatos:

```bash
make agents
python3 scripts/agents-release.py --check
```

### Migrar saves PC legados para ZIP

Pastas antigas em `/pc/<jogo>/...` podem conter arquivos soltos criados antes do
agente ZIP-only. O scanner não cria versões individuais para esses arquivos.
Para empacotar e limpar uma pasta legada com validação:

```bash
docker compose exec panel python manage.py migrate_pc_archives --dry-run
docker compose exec panel python manage.py migrate_pc_archives --confirm
```

A execução real só remove arquivos depois de criar o ZIP e reextraí-lo para
confirmar integridade. A próxima varredura remove do catálogo os registros PC
soltos que passaram a ser ignorados, exceto versões protegidas por conflitos.

A CI executa essa validação além dos testes. Os arquivos de publicação incluem
`version.json` com versão, checksum e commit, e o agente local só substitui o binário
após verificar o checksum e compilar o código antes da substituição atomicamente.
A atualização preserva o arquivo anterior até que o novo passe pela validação; em
falha de rede, falta de espaço ou pacote inválido, a instalação atual continua.

No Switch/PC, o discovery continua sendo manual (`--scan`), o modo `--watch` monitora
saves já configurados e `--wrap` sincroniza antes/depois de abrir uma aplicação. Evite
usar `--scan` durante gameplay e use `--watch` apenas após configurar os jogos; assim,
backups intermediários não são enviados ao mesmo tempo em que o processo está ativo.
Os ZIPs recebidos são limitados por número de entradas e tamanho descompactado, com
proteção contra traversals, links simbólicos e falta de espaço em disco.

`make integration` requer Docker Compose e usa diretórios temporários, portas limitadas a
`127.0.0.1` e credenciais descartáveis. O teste valida PUT via WebDAV, indexação/snapshot,
API/download, proteção de restore no modo somente leitura, recuperação da fila após reinício
do scanner e restore controlado em uma segunda execução com volume gravável.

O `pyproject.toml` é a fonte de verdade das dependências. `uv.lock` fixa a resolução completa e `requirements.txt` é o manifesto runtime gerado a partir dele:

```bash
cd panel
uv lock
uv export --frozen --format requirements-txt --no-dev --output-file requirements.txt
```

Não edite `requirements.txt` manualmente. Para atualizar dependências e imagens, revise primeiro o diff de `uv.lock`, execute os testes e valide um build Docker limpo.

## Escala e diagnóstico

O limite operacional oficial, os benchmarks de scan/SQLite e o procedimento de
migração futura estão em [docs/scale.md](docs/scale.md). Execute `make benchmark`
para registrar a duração, o throughput e a contenção SQLite da instalação.

## Diagnóstico operacional

Administradores podem abrir **Sistema → Diagnóstico** (`/operations/`) para ver o
estado do painel, banco, scanner, WebDAV, permissões dos diretórios, espaço em
disco, backups, snapshots e atividade recente. O endpoint JSON
`/api/diagnostics/` exige login de administrador e não retorna caminhos absolutos
ou credenciais. A página inclui os indicadores efetivos de restore e backup sem
exibir valores secretos.

O endpoint `/metrics` fornece métricas Prometheus com rótulos limitados a tipos
de job, status e motivos de conflito; caminhos de saves e nomes de jogos não são
usados como labels. Defina `METRICS_TOKEN` e envie-o no header `Authorization:
Bearer <token>` se o endpoint puder ser alcançado por redes não confiáveis.
Sem token configurado, mantenha o endpoint restrito à rede privada.

Painel e scanner escrevem logs JSON no stdout. `LOG_LEVEL` controla o nível do
logger da aplicação (`INFO` por padrão); o Compose limita os logs Docker a
10 MiB por arquivo e cinco arquivos por serviço. Os logs de acesso do WebDAV
continuam em `webdav-access.log`, com rotação própria de 5 MiB e duas cópias.
Para coletar diagnóstico, consulte a página primeiro e depois use:

```bash
docker compose ps
docker compose logs --since 1h panel scanner webdav
```

Revise e redija nomes de usuário, caminhos e outros dados privados antes de
compartilhar logs. Não envie o conteúdo de `.env`, `rclone.conf` ou arquivos de
status completos; o endpoint JSON omite destinos e detalhes que possam revelar
caminhos privados.
