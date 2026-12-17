# Desenvolvimento e validação

## Ambiente local

```bash
cd panel
uv sync --locked --group dev
uv run python manage.py migrate
uv run python manage.py createsuperuser
DEBUG=True uv run python manage.py runserver
```

## Comandos únicos

```bash
make test
make lint
make check
make build
make integration
make ci
make benchmark
make agents
python scripts/check-docs.py
```

O test executa a suíte Django a partir de `panel/`. O lint cobre Ruff e scripts shell.
O check valida migrations, compileall e configuração de deploy.

## Integração Docker

`make integration` sobe WebDAV, painel e scanner em diretórios temporários. Testa
PUT autenticado, scanner, snapshot, API/download, restore readonly/rw e recuperação
de jobs após reinício.

## PostgreSQL opcional

O padrão continua SQLite. Para compatibilidade opcional, use o overlay
`docker-compose.postgres.yml` e o workflow manual `postgres-compatibility`.
Não adote PostgreSQL sem backup, benchmark, cutover testado e rollback documentado.

## Agentes

Os arquivos em `panel/saves/client_scripts/` são fonte única. Os links em `scripts/`
preservam os nomes históricos. `python scripts/agents-release.py --check` valida
paridade, versão, tamanho e checksum no CI.
