# Backup, recuperação e integridade de snapshots

## Verificação automática de snapshots

Configure `SNAPSHOT_VERIFY_INTERVAL_DAYS` na aba Configurações ou no
`.env`: `0` desativa, `7` verifica semanalmente e `30` aproximadamente
mensalmente. O scanner agenda um job separado e continua observando alterações
em saves enquanto o job lê os snapshots. Use
`SNAPSHOT_VERIFY_IO_DELAY_MS` para introduzir uma pausa entre blobs em discos
lentos; `0` mantém o processamento sem pausa.

O painel **Armazenamento & Retenção** mostra início/último resultado, duração,
blobs íntegros, corrompidos e referências ausentes. Interrupções deixam o status
como em execução e são reenfileiradas após o worker reiniciar. Alertas de falha,
recuperação e falhas persistentes respeitam
`SNAPSHOT_VERIFY_ALERT_COOLDOWN_HOURS`.

## Backup externo

- Defina `BACKUP_DEST` e, se o backup externo for obrigatório, ative
  `BACKUP_REQUIRED`. O alerta periódico informa quando o destino está vazio ou
  o último backup ultrapassou `BACKUP_MAX_AGE_HOURS`.
- `BACKUP_VERIFY_AFTER=True` faz o backup gerenciado pelo painel copiar uma
  amostra de save de volta para um diretório temporário e compará-la com a
  origem; também baixa o SQLite e executa `PRAGMA quick_check`. Os resultados
  ficam no status do backup. A verificação adiciona leitura e tráfego ao job.
- `backup-status.json` registra início, fim, duração e resultado. O painel
  exibe a idade e a duração do último backup.

## Teste periódico de recuperação

Execute o teste em diretórios temporários e em um destino local de rclone antes
de confiar no primeiro backup e periodicamente (por exemplo, trimestralmente):

```bash
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/backup" "$tmp/saves" "$tmp/panel/snapshots" "$tmp/panel/media"
printf 'save de teste\n' > "$tmp/saves/recovery-test.srm"
printf 'snapshot de teste\n' > "$tmp/panel/snapshots/recovery-test.blob"
printf 'capa de teste\n' > "$tmp/panel/media/recovery-test.jpg"
sqlite3 "$tmp/panel/db.sqlite3" "CREATE TABLE recovery_test (value TEXT); INSERT INTO recovery_test VALUES ('ok');"
BACKUP_DEST="$tmp/backup" \
SAVES_DIR="$tmp/saves" \
PANEL_DATA_DIR="$tmp/panel" \
  ./scripts/backup-server.sh

BACKUP_DEST="$tmp/backup" \
SAVES_DIR="$tmp/restore-saves" \
PANEL_DATA_DIR="$tmp/restore-panel" \
  ./scripts/restore-server.sh --dry-run

BACKUP_DEST="$tmp/backup" \
SAVES_DIR="$tmp/restore-saves" \
PANEL_DATA_DIR="$tmp/restore-panel" \
  ./scripts/restore-server.sh --yes

cmp "$tmp/saves/recovery-test.srm" "$tmp/restore-saves/recovery-test.srm"
cmp "$tmp/panel/snapshots/recovery-test.blob" "$tmp/restore-panel/snapshots/recovery-test.blob"
cmp "$tmp/panel/media/recovery-test.jpg" "$tmp/restore-panel/media/recovery-test.jpg"
sqlite3 "$tmp/restore-panel/db.sqlite3" 'PRAGMA quick_check;'
```

Confirme também que os diretórios `snapshots/` e `media/` foram recuperados. O
`--dry-run` não deve criar nem alterar os diretórios de destino.

**Antes de uma restauração real em produção, pare os containers que escrevem os
dados** (`docker compose stop panel scanner webdav`). Faça cópia do estado atual
e só então execute a restauração. Não use `--yes` em produção sem revisar
`BACKUP_DEST`, `SAVES_DIR` e `PANEL_DATA_DIR`; suba os containers novamente e
valide os saves e o painel após a recuperação.

## Retenção e exclusões

Use a simulação de retenção para revisar o caminho, jogo/versão, bytes que
podem ser liberados e o motivo da exclusão. Versões ligadas a conflitos abertos
ou marcadas com pin são protegidas; saves ativos nunca são removidos pela
retenção de snapshots. GC e compressão retroativa exigem confirmação explícita
no painel ou no comando administrativo, e são registrados na auditoria.

## Recuperação do MemCard Desktop e convergência pós-restauração

- **Cópia pré-restauração e desfazer:** toda restauração executada pelo painel/API v1 valida SHA-256 + integridade e grava uma cópia pré-restauração atômica em `DATA_DIR/pre-restore/`. Use **Desfazer restauração** na tela **Conflitos** se precisar voltar imediatamente à cópia anterior.
- **Convergência:** após resolver um conflito, o estado fica como `pending` até confirmação explícita (**Confirmar convergência**) depois de verificar os dispositivos afetados.
- **Reset local do Desktop:** desconectar o servidor remove apenas a credencial local do keyring e o cache offline; saves remotos e histórico no servidor permanecem intactos. Caso precise reiniciar o estado local do Desktop, faça backup do SQLite em `~/.local/share/` antes de removê-lo e pareie novamente via URL.
- **Rollback de agente:** desative o watcher contínuo antes de substituir o executável em `~/.local/bin/`; `config.json` e `state.json` são preservados.
