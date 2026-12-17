# Segurança e transporte

## HTTPS e proxy

Use HTTPS em acesso fora da LAN. Configure `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`,
cookies seguros e `TRUSTED_PROXIES` no ambiente. Evite redes proxy amplas como
`0.0.0.0/0`. Proxy reverso deve repassar `X-Forwarded-Proto` e `X-Forwarded-Host`
sem permitir que clientes sobrescrevam esses headers diretamente.

O WebDAV com Basic Auth deve sempre usar HTTPS ou Tailscale; nunca exponha a
credencial em HTTP pela internet pública.

## Credenciais

`SECRET_KEY`, `SETTINGS_ENCRYPTION_KEY`, tokens de API e credenciais WebDAV devem
ser fortes e armazenados apenas no `.env` ou gerenciador de segredos. Rotacione
credenciais individualmente, faça backup prévio e reexecute migrations/verificações.

Use `python manage.py check_memcard_deploy --fail-on-critical` antes e depois da
exposição do painel. O painel e o scanner não devem registrar senhas, tokens ou
URLs com credenciais.

## 2FA e papéis

Contas administrativas podem habilitar TOTP no painel. Contas somente leitura não
podem restaurar, enviar, limpar conflitos ou alterar configurações. APIs devem usar
tokens com escopo mínimo: `readonly`, `scan` ou `agent`.
