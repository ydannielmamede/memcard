# Governança técnica recorrente

## Mensal

- Revise Dependabot, CVEs, imagens Docker, Python/Django e rclone.
- Execute `make ci` e `make benchmark` em ambiente isolado.
- Execute teste de backup/restore com `make integration` ou um destino local rclone.
- Confirme que o `check_memcard_deploy --fail-on-critical` continua verde.
- Revise alertas de fila, scan atrasado, disco e backup.

## Trimestral

- Confira tamanho do SQLite, snapshots, mídia e saves ativos.
- Revise duração de scan, contenção SQLite, jobs pendentes e memória/I/O.
- Revise regras de ignore ao adicionar emuladores/launchers.
- Revise alertas para reduzir ruído sem perder detecção.
- Reavalie PostgreSQL/fila externa somente com dados de carga.

## Antes de exposição externa

- Execute revisão de segurança de proxy, HTTPS, cookies, 2FA, WebDAV e segredos.
- Confirme `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, `TRUSTED_PROXIES` e bind de rede.
- Confirme backup externo, integridade de snapshots e procedimento de rollback.

## Mudanças de comportamento

Atualize `CHANGELOG.md` para mudanças que afetem clientes, conflitos, retenção ou restauração. Cada entrada deve informar compatibilidade, migração e rollback quando aplicável.
