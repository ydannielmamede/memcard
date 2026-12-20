# Autenticação e segredos — Backend Desktop MemCard

## Armazenamento

- **Adapter primário (Linux):** Secret Service via crate `keyring` (`service = "br.memcard.desktop"`).
- **Chaves (`credential_ref`) armazenadas no SQLite:**
  - `memcard-server-token` — Token de API do servidor MemCard (`readonly` / `scan` / `agent` / `write` / `admin`).
  - `webdav-password` — Senha WebDAV para backup externo.
  - `steamgriddb-api-key` — Chave opcional **fornecida pelo usuário** (nenhuma chave embutida no código).
- **Zero fallback silencioso:** se o Secret Service estiver indisponível, o backend retorna `KEYRING_UNAVAILABLE` (mapeado para o diálogo `2:3215`) e recusa salvar segredos em texto puro.
- **Testes:** usam `InMemoryCredentialStore` sem tocar o keyring do usuário.

## Redação e ciclo de vida

- `domain/redaction.rs` remove valores de `Authorization: Bearer ...`, `Authorization: Basic ...`, prefixos `mc_*`, senhas e query params sensíveis antes de gravar logs ou montar mensagens de erro.
- Structs temporárias de credenciais usam `zeroize::ZeroizeOnDrop` quando aplicável.
- Desconectar (`server_disconnect`, `webdav_disconnect`) remove o segredo do keyring e atualiza o status no SQLite para `disconnected` (e limpa o cache local no caso do servidor).

## Escopos de API v1 no servidor Django (`panel/saves/api_v1_writes.py`)

- `readonly`, `scan`, `agent`: leitura em `GET /api/v1/*` (`scan` também autoriza `POST /api/scan/`).
- `write`: mutações de jogos, versões, conflitos e retenção (`favorite`, `retention`, `upload-save`, `pin`, `restore`, `conflicts/resolve`, `storage/prune`).
- `admin`: operações administrativas (`POST /api/v1/devices/`, `GET /api/v1/tokens/`, `POST /api/v1/tokens/<id>/revoke/`, `POST /api/v1/settings/shared/`).
- Tokens ausentes/inválidos/revogados retornam `HTTP 401` (`AUTH_INVALID_TOKEN`); tokens válidos sem escopo suficiente retornam `HTTP 403` (`INSUFFICIENT_SCOPE`); restauração/upload com `ALLOW_RESTORE=False` retornam `HTTP 403` (`RESTORE_DISABLED`).
- POST autenticado via cookie de sessão exige verificação CSRF e papel não-`readonly`. Query string `?token=` nunca é aceita em endpoints de escrita.
