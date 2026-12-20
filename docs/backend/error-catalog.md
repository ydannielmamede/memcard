# Catálogo de erros — Backend Desktop MemCard

Formato serializado na fronteira Tauri (`CommandErrorDto`):

```json
{
  "code": "AUTH_INVALID_TOKEN",
  "message": "O servidor rejeitou o token de API.",
  "retryable": false,
  "details": null
}
```

| Código | Categoria | Retryable | Mapeamento UI / Diálogo |
|---|---|---|---|
| `VALIDATION_ERROR` | Validação | Não | Mensagem inline no formulário |
| `PERMISSION_DENIED` | Permissão / acesso negado | Não | Erro acionável / `2:3223` / `2:3247` |
| `NOT_FOUND` | Arquivo/recurso inexistente | Não | Estado vazio / aviso claro |
| `DISK_FULL` | Disco cheio | Não | Erro de operação |
| `INTEGRITY_MISMATCH` | Integridade / SHA-256 | Não | Alerta de integridade |
| `DATABASE_ERROR` | Banco / migração | Não | Erro de diagnóstico |
| `NETWORK_ERROR` | Rede / DNS / conexão | Sim | Banner offline (`2:1761`) |
| `TIMEOUT` | Timeout de rede/processo | Sim | Aviso de timeout |
| `TLS_REQUIRED` | TLS / HTTPS obrigatório | Não | Diálogo `2:3199` (`△ Rede local sem HTTPS`) |
| `AUTH_INVALID_TOKEN` | Autenticação / escopo | Não | Diálogo `2:3183` (`× Token inválido`) |
| `AUTH_EXPIRED` | Sessão/token expirado | Não | Banner expirado (`2:1943`) |
| `RATE_LIMITED` | Rate limit (`429`) | Sim | Aviso com tempo de espera (`Retry-After`) |
| `SERVER_INCOMPATIBLE` | API incompatível / JSON inválido | Não | Diálogo `2:3191` (`× Servidor incompatível`) |
| `SERVER_WRITE_API_UNAVAILABLE` | Lacuna documentada da API v1 | Não | Aviso honesto orientando painel web |
| `KEYRING_UNAVAILABLE` | Cofre do SO indisponível | Não | Diálogo `2:3215` (`△ Cofre do sistema não encontrado`) |
| `SRM_RUNNING` | Processo SRM aberto | Não | Diálogo `2:3263` (`⛨ Feche o SRM antes de continuar`) |
| `AGENT_NOT_INSTALLED` | Agente local ausente | Não | Diálogo `2:3247` / instrução de instalação |
| `CONFLICT` | Conflito / lock concorrente | Não | Aviso de operação em andamento |
| `CANCELLED` | Cancelamento cooperativo | Não | Status `cancelled` |
| `UNEXPECTED_ERROR` | Falha inesperada (redigida) | Não | Mensagem segura sem stack trace/segredos |
