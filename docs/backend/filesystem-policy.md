# Política de sistema de arquivos — Backend Desktop MemCard

## Princípios

1. Sem permissão `fs` global nas capabilities Tauri; toda leitura/escrita passa pelo Rust validado.
2. Nenhum comando aceita caminhos arbitrários para escrita fora de raízes explícitas:
   - Dados/banco/logs do app: `$XDG_DATA_HOME/br.memcard.desktop/`
   - Cópia isolada de teste (`conflict_download_copy`): `~/Downloads/MemCard/<jogo-slug>/`
   - Parser SRM: `userConfigurations.json` dentro de pastas `steam-rom-manager/userData` detectadas ou explicitamente informadas
   - Launchers `.desktop`: `~/.local/share/applications/memcard-srm-<appId>.desktop` e `~/Desktop/memcard-srm-<appId>.desktop` (somente se marcados com `X-MemCard-SRM=true`)
   - Inspeção read-only: `~/.config/memcard-pc-sync/`, `~/.config/retroarch/saves`, raízes Steam e pastas autorizadas
3. **Proteções obrigatórias (`infrastructure/filesystem/`):**
   - Rejeição de `..`, bytes nulos, caminhos relativos em operações de destino e fuga via symlink (`canonicalize` + `starts_with(root)`).
   - Limites de arquivos ZIP (máx. `10_000` entradas, máx. `512 MiB` descompactado), rejeição de zip-slip e symlinks dentro de arquivos compactados.
   - Gravação atômica via arquivo temporário no mesmo diretório + `sync_all` + `rename`, preservando permissões e criando backup `.memcard-backup-<timestamp>` antes de alterar `userConfigurations.json`.
   - Verificação de espaço livre mínimo (quando disponível no SO) e limpeza de arquivos temporários em erro/cancelamento.
   - Nunca sobrescreve arquivos de terceiros nem apaga origens após cópia.
   - Nunca executa arquivos extraídos de backups/importações.
