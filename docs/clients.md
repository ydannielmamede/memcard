# Compatibilidade de clientes

| Cliente | Compatibilidade | Descoberta | Atualização |
|---|---|---|---|
| RetroArch 1.22+ | Cloud Sync/formatos RetroArch | Arquivos em `retroarch/saves/` | Configuração WebDAV pelo painel |
| JKSV Nintendo Switch | WebDAV/ZIPs JKSV | Manual ou payload configurado | Agente publicado em `.memcard-agent/` |
| PC Ludusavi/rclone | ZIP por jogo | `--scan` manual | Auto-update com SHA-256 |
| Steam ROM Manager (Linux) | Atalhos não-Steam e artes na biblioteca Steam | `Parse` manual | `Save to Steam` manual usando o preset MemCard |
| Standalone/Linux | rclone e wrappers | Configuração manual | Wrapper criado pelo painel |
| Android/iPhone | WebDAV compatível | Conforme cliente | Sem agente instalado |

Use `--scan` manualmente ao descobrir novos jogos. `--watch` observa apenas jogos
já configurados. `--wrap` sincroniza antes/depois de uma sessão e não deve ser usado
para varrer o disco enquanto o jogo está aberto.

Conflitos são preservados no histórico até resolução. Depois de resolver, feche o
jogo no dispositivo desatualizado, sincronize ou copie a versão escolhida uma vez e
confirme que o estado convergiu antes de retornar ao modo watcher.

Arquivos de cache, logs, crash dumps, metadados de cliente e arquivos temporários
devem permanecer fora do catálogo. Novos emuladores exigem revisão das regras de
ignore e testes de regressão antes da publicação.
