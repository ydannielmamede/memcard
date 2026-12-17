# Troubleshooting seguro

## Scanner parado

```bash
docker compose ps scanner
docker compose logs --tail=300 scanner
docker compose restart scanner
```

Acesse `/operations/` e confira o heartbeat. Se o heartbeat estiver antigo, não
enfileire varreduras repetidas até confirmar DB, disco e permissão de `/saves`.

## Banco inacessível

```bash
docker compose logs --tail=200 panel scanner
docker compose exec panel python manage.py migrate --check
```

Se o SQLite estiver travado, evite múltiplos processos escrevendo, confira disco,
permissão do diretório e a idade dos jobs.

## WebDAV inacessível

Teste conectividade interna a partir do painel:

```bash
docker compose exec panel curl -I http://webdav:8080/
```

Não use comandos de senha em texto visível em logs compartilhados. Corrija usuário,
portas, bind e HTTPS antes de testar com cliente real.

## Disco cheio

Pare restores, backups grandes e varreduras. Confira `/operations/`, `DISK_LOW_FREE_GB`,
saves ativos, snapshots e espaço em disco. Use prévia de retenção antes de GC.

## Backup ou restore falhou

Consulte [backup-recovery.md](backup-recovery.md). Não execute restore real em produção
antes de parar panel/scanner/webdav, confirmar o backup e testar `--dry-run`.

## Coleta de diagnóstico

```bash
docker compose ps
docker compose logs --since 1h panel scanner webdav
curl -fsS http://127.0.0.1:8000/healthz/
```

Redija senhas, tokens, URLs privadas, nomes de usuário e caminhos antes de compartilhar.
