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
