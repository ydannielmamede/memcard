# Operação do MemCard

## Contêineres e saúde

```bash
docker compose ps
docker compose logs --tail=200 panel scanner webdav
docker compose restart scanner
```

Endpoints:

- `/healthz/`: saúde básica pública do painel, banco, scanner e disco.
- `/api/diagnostics/`: relatório administrativo com configuração não sensível.
- `/metrics`: métricas Prometheus protegidas por `METRICS_TOKEN` quando configurado.
- `/operations/`: dashboard operacional autenticado.

## Atualização segura

1. Confirme backup externo válido e integridade dos snapshots.
2. Pare alterações de clientes e execute `docker compose stop panel scanner webdav` se houver restore real.
3. Faça `git pull`, revise `.env.example`, build e `docker compose up -d --build`.
4. Execute `docker compose ps`, health checks e `docker compose exec panel python manage.py check_memcard_deploy --fail-on-critical`.
5. Verifique varredura, backup e `/operations/`.
6. Em falha: pare os serviços, restaure Compose/env/migrations compatíveis e reative o volume anterior conforme o runbook de rollback.

## Logs e manutenção

Painel e scanner escrevem logs JSON no stdout. Docker usa rotação de 10 MiB e cinco arquivos por serviço por padrão. O WebDAV usa `webdav-access.log` com rotação própria.

Use `LOG_LEVEL=INFO`, `DEBUG=False` em produção e `METRICS_TOKEN` se `/metrics` estiver acessível fora da rede confiável.

A rotina diária inclui conferir fila, heartbeat do scanner, disco, último scan, backup e verificação de snapshots.

## Requisitos de hosting próprio e responsabilidades

- **HTTPS obrigatório fora da rede local:** publique o painel e o WebDAV atrás de proxy reverso TLS (ou Tailscale HTTPS). Credenciais nunca devem trafegar em HTTP aberto nem em query strings.
- **Segurança de acesso:** defina `SECRET_KEY` aleatória, `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS` e `TRUSTED_PROXIES` corretamente; habilite `2FA/TOTP` para administradores e revogue dispositivos antigos em **Dispositivos**.
- **Responsabilidades do operador:** manter backups externos testados (`BACKUP_DEST`), espaço livre adequado, atualização dos containers e validação com `check_memcard_deploy --fail-on-critical`.

## Diagnóstico exportável, upgrade AppImage e rollback de agente

- **Diagnóstico redigido:** use **Configurações → Exportar diagnóstico (redigido)** no Desktop ou `GET /api/v1/diagnostics/` (Bearer token). Segredos, headers `Bearer`/`Pairing`/`Basic`, credenciais em URL e caminhos `/home/<user>` são redigidos automaticamente.
- **Upgrade AppImage:** substitua o arquivo `.AppImage` em uso; banco SQLite local, keyring, configurações e backups dos agentes permanecem preservados.
- **Rollback de agente:** mantenha a versão anterior do script em `~/.local/bin/memcard-pc-sync.bak` (ou desative o watcher com `systemctl --user disable --now memcard-pc-sync-watch.service`) e restaure o executável sem apagar `~/.config/` nem `~/.local/state/`.
