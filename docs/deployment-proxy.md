# Proxy, HTTPS e segredos de deployment

## Transporte WebDAV e painel

Nunca use Basic Auth do WebDAV em HTTP numa rede pública: usuário, senha e saves
trafegam sem confidencialidade. Para acesso remoto, use HTTPS (por exemplo,
Tailscale Serve ou reverse proxy com certificado válido). Se não houver TLS,
mantenha WebDAV restrito à LAN ou ao loopback e não publique a porta no roteador.

O painel e o WebDAV são serviços separados. Um proxy HTTPS para o painel não
protege automaticamente a porta WebDAV `8080`; configure o transporte de cada
serviço deliberadamente.

## Nginx Proxy Manager

1. Mantenha `PANEL_BIND_IP=127.0.0.1` quando NPM estiver no mesmo host. Se NPM
   estiver em outro container, exponha o painel apenas na rede Docker compartilhada
   ou limite a publicação por firewall.
2. Crie um Proxy Host com domínio próprio, encaminhando para a porta `8000` do
   serviço `panel`, com WebSockets habilitado e certificado TLS válido.
3. Configure no MemCard:

   ```env
   PANEL_PUBLIC_URL=https://saves.example.com
   ALLOWED_HOSTS=localhost,127.0.0.1,saves.example.com
   CSRF_TRUSTED_ORIGINS=https://saves.example.com
   SESSION_COOKIE_SECURE=True
   CSRF_COOKIE_SECURE=True
   ```

4. NPM deve substituir/definir `Host`, `X-Forwarded-Host`,
   `X-Forwarded-Proto=https` e `X-Forwarded-For`. Não aceite esses headers de
   clientes diretos: bloqueie acesso externo direto à porta do painel e deixe o
   proxy remover valores fornecidos pelo cliente antes de definir os próprios.
5. Em `TRUSTED_PROXIES`, informe somente o IP do container NPM (preferido) ou a
   sub-rede exata da rede Docker usada entre NPM e MemCard. Não copie uma rede
   ampla sem verificar `docker network inspect`.

## Caddy

Exemplo de `Caddyfile` mínimo:

```caddyfile
saves.example.com {
    reverse_proxy 127.0.0.1:8000
}
```

Caddy termina TLS, encaminha o host e mantém os headers de proxy sob seu controle.
Configure as mesmas variáveis `PANEL_PUBLIC_URL`, `ALLOWED_HOSTS` e
`CSRF_TRUSTED_ORIGINS` acima. Restrinja a porta `8000` ao Caddy; não a publique
diretamente para a internet. Se Caddy estiver em container, substitua `127.0.0.1`
pelo nome do serviço e use o IP/rede exatos em `TRUSTED_PROXIES`.

Para WebDAV remoto, crie um host separado, por exemplo `webdav.example.com`,
fazendo proxy da porta `8080` e configurando `WEBDAV_PUBLIC_URL=https://webdav.example.com`.
Use um certificado TLS válido também nesse host.

Valide as configurações antes de recarregar:

```bash
caddy validate --config /etc/caddy/Caddyfile
docker compose config -q
```

## Tailscale

Para painel via Tailscale Serve, deixe a porta do painel limitada ao host e use
o nome HTTPS emitido pelo tailnet como `PANEL_PUBLIC_URL`, `ALLOWED_HOSTS` e
`CSRF_TRUSTED_ORIGINS`. Não abra portas no roteador.

Para WebDAV, use `WEBDAV_TAILSCALE_IP` somente quando a porta estiver realmente
publicada na interface Tailscale conforme o comentário do `docker-compose.yml`.
Prefira HTTPS via Tailscale Serve quando os clientes suportarem; se usar
WebDAV HTTP encapsulado na tailnet, mantenha-o restrito ao tailnet e não faça
port-forward para a internet pública. Nunca trate `WEBDAV_TAILSCALE_IP` como
prova automática de que a publicação está protegida.

## Headers confiados e hardening

Django usa `X-Forwarded-Proto` para determinar HTTPS e `X-Forwarded-Host` para
construir o host público em produção. O reverse proxy deve remover os valores
recebidos do cliente e definir headers corretos. Bloqueie acesso direto ao
container Django; `ALLOWED_HOSTS` continua obrigatório, mas não substitui a
fronteira de confiança do proxy.

O painel de Segurança e `python manage.py check_memcard_deploy` apontam cookies
inseguros, origem CSRF ausente/inconsistente, WebDAV publicado sem transporte
seguro indicado e `TRUSTED_PROXIES` amplo ou inválido.

`SECURE_REFERRER_POLICY=strict-origin-when-cross-origin`,
`SECURE_CROSS_ORIGIN_OPENER_POLICY=same-origin` e
`SECURE_CONTENT_TYPE_NOSNIFF=True` são usados em produção. HSTS permanece
desativado (`SECURE_HSTS_SECONDS=0`) até que o administrador confirme HTTPS
consistente para todo o domínio. Depois, comece com um período curto e aumente
gradualmente; `includeSubDomains` e `preload` são opt-in.

Não habilitamos CSP neste momento: templates existentes usam scripts e estilos
inline extensivamente. Uma política restritiva bloquearia funções do painel;
`unsafe-inline` eliminaria boa parte do benefício. Antes de introduzir CSP,
migrar scripts/estilos para arquivos ou nonces e validar a política em
`Content-Security-Policy-Report-Only`.

## Rotação de segredos

Faça backup externo confirmado antes de toda rotação. Não compartilhe chaves,
tokens ou URLs com credenciais em tickets/logs.

### `SETTINGS_ENCRYPTION_KEY`

1. Pare `panel` e `scanner`; não deixe workers usando a chave antiga enquanto a
   base contém valores já criptografados com a nova chave.
2. Faça e verifique backup externo de `PANEL_DATA_DIR`.
3. No ambiente com a chave atual, gere uma nova chave aleatória (mínimo 32
   caracteres) e execute:

   ```bash
   NEW_SETTINGS_ENCRYPTION_KEY="$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')" \
     docker compose run --rm --no-deps -e RUN_MIGRATIONS=0 \
     -e NEW_SETTINGS_ENCRYPTION_KEY panel \
     python manage.py rotate_settings_encryption_key --backup-confirmed
   ```

   A chave só é passada ao processo como variável de ambiente e nunca é
   impressa pelo comando. Para evitar exposição no histórico do shell, prefira
   carregar o valor de um gestor de segredos no ambiente do comando.
4. Atualize `SETTINGS_ENCRYPTION_KEY` no `.env` com exatamente a nova chave e
   recrie/reinicie painel e scanner.
5. Confira a aba Segurança e teste leitura dos provedores configurados. Preserve
   o backup até a operação normal ser confirmada.

O comando bloqueia sem `--backup-confirmed`, recriptografa todas as chaves
sensíveis cadastradas em `AppSetting` dentro de uma única transação e verifica
cada valor antes do commit. Em falha, a transação inteira é revertida. Não perca
a chave antiga até a validação do backup e da nova instalação.

### `SECRET_KEY`

Gere e configure uma nova `SECRET_KEY`, recrie painel e scanner. Isso invalida
sessões existentes (incluindo logins ativos), mas não recriptografa valores
guardados em `AppSetting` quando `SETTINGS_ENCRYPTION_KEY` estiver definida.
Se a chave de criptografia não estiver explicitamente definida, a criptografia
usa `SECRET_KEY`: nesse caso, rode também a rotação assistida de
`SETTINGS_ENCRYPTION_KEY` antes de trocar a `SECRET_KEY`.

### Tokens e credenciais WebDAV

- **API tokens:** crie token substituto com os mesmos escopos, atualize os
  consumidores e revogue o antigo na aba Segurança. O banco guarda somente o
  hash do token.
- **WebDAV:** altere a credencial no `.env` ou no `htpasswd`, reinicie o
  serviço WebDAV e atualize cada cliente. Em caso de suspeita, revogue a
  credencial antiga após confirmar que os clientes necessários usam a nova.

## Formatos de segredo e evolução criptográfica

Hoje os campos marcados `secret=True` em `SETTING_SPECS` são criptografados em
`AppSetting` com envelope versionado `enc:v1:` e autenticado (Encrypt-then-MAC,
HMAC-SHA256 como keystream e tag). Senhas de API ficam como hash SHA-256; tokens
em claro são exibidos somente na criação. `SECRET_KEY`, credenciais de ambiente
e configuração WebDAV ficam no `.env`/Docker e não são gravados no `AppSetting`
por essa camada.

Proposta de evolução para AEAD consolidada:

1. Adicionar `cryptography` como dependência explícita e escolher AES-GCM ou
   ChaCha20-Poly1305 após revisar disponibilidade de wheels nas arquiteturas
   Docker suportadas.
2. Introduzir novo prefixo (por exemplo `enc:v2:`), mantendo leitura de `enc:v1:`.
3. Escrever apenas v2 em novas alterações; migrar v1 em transações pequenas,
   com backup e verificação de leitura, mantendo idempotência e rollback.
4. Remover suporte v1 somente em uma release major após telemetria confirmar
   ausência de valores legados.

Essa migração não é ativada nesta etapa para não alterar silenciosamente dados
criptografados existentes nem acrescentar dependência criptográfica sem validar
as plataformas instaladas.
