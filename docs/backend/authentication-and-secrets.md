# Autenticação e segredos — Backend Desktop MemCard

## Armazenamento

- **Adapter primário (Linux):** Secret Service via crate `keyring` (`service = "br.memcard.desktop"`).
- **Chaves (`credential_ref`) armazenadas no SQLite:**
  - `memcard-server-token` — Token de API do servidor MemCard (`readonly` / `scan` / `agent`).
  - `webdav-password` — Senha WebDAV para backup externo.
  - `steamgriddb-api-key` — Chave opcional **fornecida pelo usuário** (nenhuma chave embutida no código).
- **Zero fallback silencioso:** se o Secret Service estiver indisponível, o backend retorna `KEYRING_UNAVAILABLE` (mapeado para o diálogo `2:3215`) e recusa salvar segredos em texto puro.
- **Testes:** usam `InMemoryCredentialStore` sem tocar o keyring do usuário.

## Redação e ciclo de vida

- `domain/redaction.rs` remove valores de `Authorization: Bearer ...`, `Authorization: Basic ...`, prefixos `mc_*`, senhas e query params sensíveis antes de gravar logs ou montar mensagens de erro.
- Structs temporárias de credenciais usam `zeroize::ZeroizeOnDrop` quando aplicável.
- Desconectar (`server_disconnect`, `webdav_disconnect`) remove o segredo do keyring e atualiza o status no SQLite para `disconnected`.
