## Resumo

-

## Checklist de segurança e compatibilidade

- [ ] Esta mudança preserva o formato de saves, paths ativos e compatibilidade dos clientes RetroArch/JKSV/agentes/rclone/Ludusavi/wrappers afetados.
- [ ] Esta mudança foi marcada como migração, atualização de agente, reinício ou ação manual na documentação de operação, quando aplicável.
- [ ] A estratégia de rollback deste PR foi registrada em `plan/docs/versionamento-migracao-rollback.md` ou no runbook da mudança.
- [ ] Antes de qualquer ação destrutiva, confirmei que o backup externo terminou com sucesso e os snapshots foram verificados.
- [ ] Confirmo explicitamente que esta mudança não altera o comportamento de `ALLOW_RESTORE=False`: o painel não escreve em `/saves` nem executa restore, upload manual ou limpeza de conflitos nesse modo.
- [ ] Se `ALLOW_RESTORE=True` foi afetado, testei um restore controlado com snapshot prévio e volume `rw`.
- [ ] Migrations foram revisadas com `python manage.py makemigrations --check --dry-run`.
- [ ] Compose, Docker, scripts shell e paridade dos agentes foram validados.

## Tipo da mudança

- [ ] Infraestrutura/Compose
- [ ] Banco/migração
- [ ] Scanner/retensão
- [ ] Agente PC
- [ ] Agente Switch
- [ ] WebDAV
- [ ] Painel/API
- [ ] Documentação

## Validação

- Comandos executados:
- Resultado:
- Riscos restantes:

## Rollback

- Revisão/versão anterior:
- Backup usado:
- Passos de rollback:
