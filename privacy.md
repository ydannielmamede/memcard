# Política de Privacidade — MemCard

**Última atualização:** 14 de dezembro de 2026

O **MemCard** é um aplicativo **auto-hospedado (*self-hosted*)** para sincronização, versionamento e backup pessoal de arquivos de save de jogos. Toda a infraestrutura roda no seu próprio servidor ou rede local, sob seu controle exclusivo.

---

## 1. Coleta de Dados e Telemetria

- **Zero telemetria:** o MemCard não coleta dados de uso, métricas, logs de erro nem informações pessoais para servidores externos.
- **Sem terceiros:** nenhum dado é vendido, compartilhado ou transmitido a terceiros pelos desenvolvedores do projeto.

## 2. Dados Armazenados no Seu Próprio Servidor

Todos os dados processados pelo MemCard ficam armazenados exclusivamente no servidor onde você o instalou:

- **Arquivos de save e snapshots históricos:** cópias dos seus saves enviadas pelos seus dispositivos (PC, Nintendo Switch, portáteis, Android) via WebDAV.
- **Banco de dados local (SQLite):** catálogo de jogos, histórico de versões, conflitos detectados, dispositivos cadastrados, log de auditoria e configurações do painel.
- **Credenciais e segurança:** senhas de usuários do painel (armazenadas com hash), 2FA/TOTP, tokens de API com escopo e segredos de integrações opcionais (criptografados em repouso no banco).

## 3. Integrações Externas Opcionais

O MemCard funciona 100% offline em rede local. Integrações externas só são utilizadas se você configurá-las explicitamente:

### Google Drive / OneDrive / S3 / Backblaze B2 (via `rclone`)
- **Finalidade:** exclusivamente enviar e restaurar cópias de backup dos seus saves, banco de dados, snapshots e capas para a pasta de destino que você configurar (ex.: `gdrive:memcard-backup`).
- **Acesso limitado:** o acesso concedido via OAuth é usado apenas pelo seu próprio servidor/PC por meio do `rclone` local para gravar e ler os arquivos de backup. Nenhum dado passa por servidores de terceiros além do provedor de armazenamento escolhido por você.
- **Revogação:** você pode revogar o acesso a qualquer momento nas configurações de segurança da sua conta Google/Microsoft e removendo a configuração do `rclone` no seu servidor.

### SteamGridDB (opcional)
- Se você configurar uma chave de API (`STEAMGRIDDB_API_KEY`), o painel envia apenas o nome do jogo ao SteamGridDB para buscar capas e banners. Os banners encontrados são baixados e armazenados localmente para aparecer no fundo da página do jogo.

### Notificações (Telegram, Discord, ntfy — opcional)
- Se você configurar um canal de notificação, o servidor envia apenas alertas operacionais definidos por você (conflitos de save, atraso de backup ou pouco espaço em disco).

## 4. Segurança

- Autenticação obrigatória no painel web, com suporte opcional a **2FA (TOTP)** e contas **Somente Leitura**.
- Credenciais WebDAV não são expostas em páginas GET públicas; segredos cadastrados no painel são criptografados em repouso.
- Recomenda-se expor o painel apenas em rede local, VPN (ex.: Tailscale/WireGuard) ou atrás de proxy reverso com HTTPS.

## 5. Exclusão de Dados e Controle

Como todos os dados ficam no seu próprio servidor e na sua conta pessoal de backup:

- Você pode baixar, mover ou apagar todos os seus saves, snapshots e banco de dados a qualquer momento diretamente no seu servidor.
- Para encerrar o uso de qualquer provedor de nuvem (como Google Drive), basta apagar a pasta de backup na sua conta e revogar a autorização OAuth do aplicativo.

## 6. Contato

Por se tratar de uma aplicação auto-hospedada, o controlador dos dados é o próprio administrador da instância. Dúvidas sobre o projeto podem ser registradas diretamente no repositório oficial.
