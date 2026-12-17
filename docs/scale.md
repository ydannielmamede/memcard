# Escala, jobs e evolução do banco

## Envelope oficialmente suportado

O desenho atual é suportado para uma única instância do painel, um único scanner e
um único volume compartilhado pelo WebDAV/painel/scanner. O cenário inicial é:

- até 10 usuários ou dispositivos ativos;
- até 50.000 arquivos de save rastreados;
- até 250.000 versões/snapshots catalogados;
- até 2 GiB de banco SQLite em operação diária;
- varreduras completas a cada 5 minutos ou sob demanda;
- um worker local persistente processando a fila do painel.

Acima desses limites, meça duração de scan, lock contention, fila e I/O antes de
adotar infraestrutura adicional. Não execute duas instâncias do painel contra o
mesmo arquivo SQLite sem testar o volume e o processo de cada instância.

## Benchmarks locais

```bash
make benchmark
python3 scripts/benchmark-scan.py --json
python3 scripts/benchmark-sqlite.py
```

O benchmark de scan gera perfis pequeno, médio e grande em diretórios temporários,
rehasha os arquivos e registra duração e throughput. O benchmark SQLite inicia oito
writers concorrentes em WAL com `busy_timeout=30000` e valida `quick_check`.

Registre em cada revisão: duração, bytes processados, número de arquivos hasheados,
conflitos abertos, tempo em fila, filas pendentes, locks SQLite, consumo de memória,
I/O e espaço livre.

## Limites e alertas

- Scan atrasado ou bloqueado: heartbeat maior que 120 s no scanner.
- Scan excessivamente longo: aviso operacional acima de 15 minutos.
- Fila acumulada: aviso acima de 50 jobs ou espera acima de 1 hora.
- Disco baixo: `DISK_LOW_FREE_GB` e a checagem de armazenamento.
- SQLite: alerte quando o banco exceder 2 GiB ou houver falhas de lock/busy.

## Garantias da fila

Jobs persistentes possuem tentativas, lease e heartbeat. O scanner reënfileira jobs
com lease expirado, heartbeat velho ou processo interrompido. As políticas atuais
são:

- scan, capa individual, capas em lote e verificação: até 2 tentativas;
- retenção/prune: até 1 tentativa;
- backup: até 2 tentativas.

Os campos permitem distinguir filas antigas, tarefas em execução, causa da última
falha e a idade da espera. Varredura, integridade e backup continuam deduplicados
enquanto há job pendente ou em execução.

## PostgreSQL e fila externa

O projeto continua usando SQLite até os limites acima serem excedidos por métricas
reais. A compatibilidade de domínio deve permanecer em ORM Django, sem SQL específico
fora dos pontos isolados. PRAGMAs SQLite estão encapsulados em `SavesConfig.ready()`
e manutenção específica está em `optimize_sqlite()`.

Antes de migrar:

1. Pare escrituras e faça backup consistente do SQLite, saves e snapshots.
2. Teste o dump/restauração em PostgreSQL em ambiente isolado com CI opcional.
3. Rode migrations Django no banco vazio e carregue dados com sequência explícita.
4. Compare contagens de jogos, versões, conflitos, jobs e auditoria.
5. Execute varreduras, downloads, APIs e jobs concorrentes no ambiente testado.
6. Faça cutover somente após `quick_check` equivalente e rollback documentado.
7. Preserve backup/rollback do SQLite até concluir uma semana de operação.

Adote Redis/RQ, Celery ou Dramatiq somente quando uma instância de painel/scanner e
jobs locais não forem suficientes. Motivos técnicos incluem múltiplos scanners,
plantações concorrentes, alto volume de jobs longos ou necessidade de workers
distribuídos, não apenas crescimento teórico.
