from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from django.conf import settings
from django.db import OperationalError, ProgrammingError

from saves.services.crypto import (
    decrypt_secret,
    encrypt_secret,
    is_encrypted_secret,
)


@dataclass(frozen=True)
class SettingSpec:
    key: str
    section: str
    label: str
    description: str
    value_type: str = "str"  # str | int | float | bool | list
    secret: bool = False
    placeholder: str = ""
    min_value: float | None = None
    max_value: float | None = None
    generatable: bool = False


SECTION_META: tuple[tuple[str, str, str], ...] = (
    (
        "covers",
        "Capas Automáticas (SteamGridDB)",
        "Baixa capas de jogos automaticamente e habilita o seletor visual de capas no painel.",
    ),
    (
        "notifications",
        "Alertas e Monitoramento",
        "Configure Telegram, Discord Webhook e/ou ntfy para alertas de conflito, erro de varredura, inatividade e disco baixo.",
    ),
    (
        "scanner",
        "Scanner, Conflitos e Retenção",
        "Ajuste a janela de conflitos, retenção de snapshots, webhook sob demanda e padrões extras ignorados.",
    ),
    (
        "webdav",
        "WebDAV e Detecção de Dispositivos",
        "Endereços extras exibidos na aba Conectar e mapeamento automático de dispositivos via log de acesso WebDAV.",
    ),
    (
        "security",
        "Segurança e Rate Limiting",
        "Proteção contra força bruta no login, botão de revelar senha WebDAV e webhook /api/scan/.",
    ),
)

SETTING_SPECS: tuple[SettingSpec, ...] = (
    # Capas
    SettingSpec(
        key="STEAMGRIDDB_API_KEY",
        section="covers",
        label="Chave da API do SteamGridDB",
        description="Opcional. Crie gratuitamente em steamgriddb.com/profile/preferences/api.",
        secret=True,
        placeholder="Cole sua API key do SteamGridDB",
    ),
    # Alertas e Monitoramento
    SettingSpec(
        key="TELEGRAM_BOT_TOKEN",
        section="notifications",
        label="Telegram Bot Token",
        description="Opcional. Token gerado pelo @BotFather no Telegram.",
        secret=True,
        placeholder="123456:ABC-DEF...",
    ),
    SettingSpec(
        key="TELEGRAM_CHAT_ID",
        section="notifications",
        label="Telegram Chat ID",
        description="Opcional. Seu ID de chat/grupo no Telegram (descubra com @userinfobot).",
        placeholder="123456789",
    ),
    SettingSpec(
        key="DISCORD_WEBHOOK_URL",
        section="notifications",
        label="Discord Webhook URL",
        description="Opcional. URL do webhook criado nas integrações de um canal do Discord.",
        secret=True,
        placeholder="https://discord.com/api/webhooks/...",
    ),
    SettingSpec(
        key="NTFY_URL",
        section="notifications",
        label="ntfy URL do tópico",
        description="Opcional. URL completa no ntfy.sh ou servidor ntfy próprio.",
        secret=True,
        placeholder="https://ntfy.sh/memcard-meu-topico",
    ),
    SettingSpec(
        key="NTFY_TOKEN",
        section="notifications",
        label="ntfy Token Bearer",
        description="Opcional. Apenas se seu servidor ntfy exigir autenticação.",
        secret=True,
        placeholder="tk_...",
    ),
    SettingSpec(
        key="STALE_SYNC_DAYS",
        section="notifications",
        label="Alerta de inatividade (dias)",
        description="Envia alerta se ficar tantos dias sem nenhum save novo (0 desativa).",
        value_type="int",
        min_value=0,
        max_value=365,
    ),
    SettingSpec(
        key="STALE_SYNC_COOLDOWN_HOURS",
        section="notifications",
        label="Cooldown de inatividade (horas)",
        description="Intervalo mínimo entre alertas repetidos de falta de sync.",
        value_type="int",
        min_value=0,
        max_value=720,
    ),
    SettingSpec(
        key="DISK_LOW_FREE_GB",
        section="notifications",
        label="Espaço livre mínimo em disco (GB)",
        description="Dispara alerta se o espaço livre cair abaixo deste valor (0 desativa).",
        value_type="float",
        min_value=0,
        max_value=10000,
    ),
    SettingSpec(
        key="DISK_ALERT_COOLDOWN_HOURS",
        section="notifications",
        label="Cooldown de disco baixo (horas)",
        description="Intervalo mínimo entre alertas repetidos de espaço em disco baixo.",
        value_type="int",
        min_value=0,
        max_value=720,
    ),
    SettingSpec(
        key="SCAN_ERROR_COOLDOWN_MINUTES",
        section="notifications",
        label="Cooldown de erro na varredura (min)",
        description="Intervalo mínimo entre alertas repetidos se o scanner falhar.",
        value_type="int",
        min_value=0,
        max_value=10080,
    ),
    SettingSpec(
        key="PANEL_PUBLIC_URL",
        section="notifications",
        label="URL pública do painel (para links em alertas)",
        description="Opcional. Ex.: https://saves.seu-dominio.com — adiciona links diretos aos conflitos e jogos nas notificações.",
        placeholder="https://saves.seu-dominio.com",
    ),
    SettingSpec(
        key="NOTIFY_TELEGRAM_EVENTS",
        section="notifications",
        label="Eventos enviados ao Telegram",
        description="Use '*' para todos ou lista separada por vírgula: conflict, scan_error, stale_sync, low_disk, backup, weekly.",
        placeholder="*",
    ),
    SettingSpec(
        key="NOTIFY_DISCORD_EVENTS",
        section="notifications",
        label="Eventos enviados ao Discord",
        description="Use '*' para todos ou lista separada por vírgula: conflict, scan_error, stale_sync, low_disk, backup, weekly.",
        placeholder="*",
    ),
    SettingSpec(
        key="NOTIFY_NTFY_EVENTS",
        section="notifications",
        label="Eventos enviados ao ntfy",
        description="Use '*' para todos ou lista separada por vírgula: conflict, scan_error, stale_sync, low_disk, backup, weekly.",
        placeholder="*",
    ),
    SettingSpec(
        key="WEEKLY_SUMMARY_ENABLED",
        section="notifications",
        label="Resumo semanal de atividade e saúde",
        description="Envia 1x por semana um resumo de novos saves, conflitos abertos, espaço em disco e agentes.",
        value_type="bool",
    ),
    SettingSpec(
        key="BACKUP_DEST",
        section="notifications",
        label="Destino de backup externo (rclone / pasta)",
        description="Opcional. Ex.: gdrive:memcard-backup ou /mnt/hd/memcard (usado pelo backup gerenciado e alerta de atraso).",
        placeholder="gdrive:memcard-backup",
    ),
    SettingSpec(
        key="BACKUP_SCHEDULE_HOURS",
        section="notifications",
        label="Agendamento automático de backup (horas)",
        description="0 desativa; 6, 12, 24 (diário) ou 168 (semanal) dispara o backup automaticamente pelo worker do painel sem crontab/SSH.",
        value_type="int",
        min_value=0,
        max_value=720,
    ),
    SettingSpec(
        key="BACKUP_ARCHIVE_KEEP_DAYS",
        section="notifications",
        label="Retenção do arquivo de backup (dias)",
        description="Quantos dias manter pastas archive/<timestamp> no destino de backup (0 desativa limpeza).",
        value_type="int",
        min_value=0,
        max_value=3650,
    ),
    SettingSpec(
        key="BACKUP_MAX_AGE_HOURS",
        section="notifications",
        label="Alerta de atraso de backup (horas)",
        description="Dispara alerta se o último backup bem-sucedido ultrapassar este limite (0 desativa).",
        value_type="int",
        min_value=0,
        max_value=720,
    ),
    SettingSpec(
        key="BACKUP_REQUIRED",
        section="notifications",
        label="Exigir backup externo",
        description="Se ativo, alerta quando BACKUP_DEST estiver vazio ou o backup estiver ausente/atrasado.",
        value_type="bool",
    ),
    SettingSpec(
        key="BACKUP_VERIFY_AFTER",
        section="notifications",
        label="Verificar backup após execução",
        description="Lê um save de amostra e valida temporariamente o SQLite remoto após cada backup.",
        value_type="bool",
    ),
    SettingSpec(
        key="SNAPSHOT_VERIFY_INTERVAL_DAYS",
        section="notifications",
        label="Verificação automática de snapshots (dias)",
        description="0 desativa; 7 semanal; 30 aproximadamente mensal; qualquer valor entre 1 e 3650 define o intervalo.",
        value_type="int",
        min_value=0,
        max_value=3650,
    ),
    SettingSpec(
        key="SNAPSHOT_VERIFY_IO_DELAY_MS",
        section="notifications",
        label="Pausa entre blobs verificados (ms)",
        description="Atraso opcional por blob para reduzir a pressão de I/O em discos lentos (0 desativa).",
        value_type="int",
        min_value=0,
        max_value=1000,
    ),
    SettingSpec(
        key="SNAPSHOT_VERIFY_ALERT_COOLDOWN_HOURS",
        section="notifications",
        label="Cooldown de alertas de integridade (horas)",
        description="Intervalo mínimo entre alertas repetidos de integridade dos snapshots.",
        value_type="int",
        min_value=1,
        max_value=720,
    ),
    # Scanner, Conflitos e Retenção
    SettingSpec(
        key="CONFLICT_WINDOW_MINUTES",
        section="scanner",
        label="Janela de conflito (minutos)",
        description="Intervalo de tempo para detectar divergências entre dispositivos diferentes ou cópias em deleted/.",
        value_type="int",
        min_value=1,
        max_value=1440,
    ),
    SettingSpec(
        key="SCAN_ASYNC_ENABLED",
        section="scanner",
        label="Execução assíncrona no painel",
        description="Roda 'Varrer agora' e 'Buscar capa' em segundo plano sem bloquear o worker HTTP.",
        value_type="bool",
    ),
    SettingSpec(
        key="SCAN_WEBHOOK_TOKEN",
        section="scanner",
        label="Token do Webhook (POST /api/scan/)",
        description="Opcional. Chave secreta para scripts externos dispararem varredura sob demanda. Vazio desativa o webhook.",
        secret=True,
        generatable=True,
        placeholder="Clique em Gerar token ou cole um valor",
    ),
    SettingSpec(
        key="EXTRA_IGNORED_PATTERNS",
        section="scanner",
        label="Padrões extras ignorados (vírgula)",
        description="Opcional. Ex.: .bsv,retroarch/custom/,*.bak (soma-se às regras cadastradas em Varreduras).",
        value_type="list",
        placeholder=".bsv, *.bak, retroarch/custom/",
    ),
    SettingSpec(
        key="RETENTION_KEEP_SAVES",
        section="scanner",
        label="Manter saves de bateria (.srm/.sav)",
        description="Quantidade de versões históricas preservadas por arquivo na retenção.",
        value_type="int",
        min_value=1,
        max_value=500,
    ),
    SettingSpec(
        key="RETENTION_KEEP_STATES",
        section="scanner",
        label="Manter save states (.state*)",
        description="Quantidade de versões históricas de save states mantidas por arquivo.",
        value_type="int",
        min_value=1,
        max_value=200,
    ),
    SettingSpec(
        key="RETENTION_KEEP_OTHER",
        section="scanner",
        label="Manter outros backups (JKSV/PC/Standalone)",
        description="Quantidade de versões mantidas para backups de Switch, Ludusavi e standalone.",
        value_type="int",
        min_value=1,
        max_value=500,
    ),
    SettingSpec(
        key="RETENTION_POLICY",
        section="scanner",
        label="Política de retenção (gfs ou linear)",
        description="Use 'gfs' para janelas inteligentes (recentes + 1/dia + 1/semana + fixados) ou 'linear' (apenas últimos N).",
        placeholder="gfs",
    ),
    SettingSpec(
        key="RETENTION_GFS_DAILY_DAYS",
        section="scanner",
        label="GFS: manter 1 versão por dia (dias)",
        description="Janela de dias em que 1 versão diária é preservada além das mais recentes.",
        value_type="int",
        min_value=0,
        max_value=365,
    ),
    SettingSpec(
        key="RETENTION_GFS_WEEKLY_WEEKS",
        section="scanner",
        label="GFS: manter 1 versão por semana (semanas)",
        description="Janela de semanas em que 1 versão semanal é preservada.",
        value_type="int",
        min_value=0,
        max_value=104,
    ),
    SettingSpec(
        key="SCAN_RUN_KEEP_DAYS",
        section="scanner",
        label="Retenção do histórico de varreduras (dias)",
        description="Remove registros ScanRun bem-sucedidos mais antigos que N dias (erros e últimos 50 são preservados).",
        value_type="int",
        min_value=0,
        max_value=3650,
    ),
    # WebDAV e Dispositivos
    SettingSpec(
        key="WEBDAV_TAILSCALE_IP",
        section="webdav",
        label="IP Tailscale do servidor",
        description="Opcional. Aparece como endereço rápido na aba Conectar (ex.: 100.64.0.10).",
        placeholder="100.64.0.10",
    ),
    SettingSpec(
        key="WEBDAV_PUBLIC_URL",
        section="webdav",
        label="URL pública HTTPS do WebDAV",
        description="Opcional. Endereço HTTPS via Nginx Proxy Manager / Caddy para acesso fora de casa.",
        placeholder="https://webdav.seu-dominio.com",
    ),
    SettingSpec(
        key="WEBDAV_ACCESS_LOG",
        section="webdav",
        label="Caminho do log de acesso WebDAV",
        description="Opcional. Log Combined ou JSON (Nginx/Caddy) dentro do container para detectar dispositivos automaticamente.",
        placeholder="/app/data/webdav-access.log",
    ),
    SettingSpec(
        key="WEBDAV_USER_DEVICE_MAP",
        section="webdav",
        label="Mapa usuário WebDAV -> dispositivo",
        description="Opcional. Formato: usuario1=dispositivo1,usuario2=dispositivo2.",
        placeholder="memcard-rg=rg35xx,memcard-pc=pc",
    ),
    SettingSpec(
        key="WEBDAV_IP_DEVICE_MAP",
        section="webdav",
        label="Mapa IP na LAN -> dispositivo",
        description="Opcional. Útil quando todos os aparelhos usam o mesmo usuário WebDAV.",
        placeholder="192.168.0.25=rg35xx,192.168.0.30=pc",
    ),
    # Segurança
    SettingSpec(
        key="RATE_LIMIT_ENABLED",
        section="security",
        label="Ativar Rate Limiting",
        description="Bloqueia excesso de tentativas no login, revelar senha WebDAV e webhook.",
        value_type="bool",
    ),
    SettingSpec(
        key="LOGIN_RATE_LIMIT_MAX",
        section="security",
        label="Máximo de tentativas falhas de login",
        description="Tentativas por IP antes de responder HTTP 429.",
        value_type="int",
        min_value=1,
        max_value=500,
    ),
    SettingSpec(
        key="LOGIN_RATE_LIMIT_WINDOW",
        section="security",
        label="Janela do rate limit de login (segundos)",
        description="Período de contagem/bloqueio de tentativas de login.",
        value_type="int",
        min_value=10,
        max_value=86400,
    ),
    SettingSpec(
        key="TRUSTED_PROXIES",
        section="security",
        label="Proxies reversos confiáveis (IP/CIDR)",
        description="Somente proxies nesta lista (ex.: 127.0.0.1, 172.16.0.0/12, 10.0.0.0/8) têm X-Forwarded-For aceito no Rate Limiting.",
        value_type="list",
        placeholder="127.0.0.1, 172.16.0.0/12, 192.168.0.0/16",
    ),
    SettingSpec(
        key="REQUIRE_AGENT_TOKEN",
        section="security",
        label="Exigir token de API no endpoint do agente",
        description="Quando ativado, exige token (escopo 'agent' ou SCAN_WEBHOOK_TOKEN) para baixar /connect/agent/switch-pc-sync.py.",
        value_type="bool",
    ),
    SettingSpec(
        key="METRICS_TOKEN",
        section="security",
        label="Token do endpoint /metrics (Prometheus)",
        description="Opcional. Quando preenchido, exige Bearer/X-MemCard-Token ou ApiToken (readonly) para consultar /metrics.",
        secret=True,
        generatable=True,
        placeholder="Vazio = aberto na LAN (ou exigir token)",
    ),
)

SPECS_BY_KEY: dict[str, SettingSpec] = {spec.key: spec for spec in SETTING_SPECS}


def _coerce_value(spec: SettingSpec, raw: Any) -> Any:
    if spec.value_type == "bool":
        if isinstance(raw, bool):
            return raw
        return str(raw).strip().lower() in {"1", "true", "yes", "on"}
    if spec.value_type == "int":
        val = int(str(raw).strip())
        if spec.min_value is not None and val < int(spec.min_value):
            raise ValueError(f"{spec.label} deve ser >= {int(spec.min_value)}.")
        if spec.max_value is not None and val > int(spec.max_value):
            raise ValueError(f"{spec.label} deve ser <= {int(spec.max_value)}.")
        return val
    if spec.value_type == "float":
        val = float(str(raw).strip().replace(",", "."))
        if spec.min_value is not None and val < spec.min_value:
            raise ValueError(f"{spec.label} deve ser >= {spec.min_value}.")
        if spec.max_value is not None and val > spec.max_value:
            raise ValueError(f"{spec.label} deve ser <= {spec.max_value}.")
        return val
    if spec.value_type == "list":
        if isinstance(raw, (list, tuple)):
            return [str(item).strip() for item in raw if str(item).strip()]
        return [item.strip() for item in str(raw or "").split(",") if item.strip()]
    val_str = str(raw or "").strip()
    if spec.key in {"WEBDAV_PUBLIC_URL", "NTFY_URL", "PANEL_PUBLIC_URL"}:
        val_str = val_str.rstrip("/")
    return val_str


def _serialize_value(spec: SettingSpec, value: Any) -> str:
    if spec.value_type == "bool":
        return "True" if value else "False"
    if spec.value_type == "list":
        return ", ".join(value) if isinstance(value, (list, tuple)) else str(value)
    return str(value)


def get_setting(key: str, default: Any = None) -> Any:
    """Retorna o valor efetivo: sobrescrita em AppSetting (banco) -> settings.<key> (.env)."""
    spec = SPECS_BY_KEY.get(key)
    env_fallback = getattr(settings, key, default)

    try:
        from saves.models import AppSetting

        row = AppSetting.objects.filter(key=key).only("value").first()
        if row is not None:
            raw_val = row.value
            if spec is not None and spec.secret and raw_val:
                raw_val = decrypt_secret(raw_val)
            if spec is not None:
                return _coerce_value(spec, raw_val)
            return raw_val
    except (OperationalError, ProgrammingError, ValueError):
        pass

    return env_fallback


def save_runtime_settings(post_data, *, only_keys: set[str] | None = None) -> tuple[int, list[str]]:
    """Valida e salva alterações vindas do formulário da tela Configurações."""
    from saves.models import AppSetting

    existing_overrides = {
        row.key: row.value for row in AppSetting.objects.all().only("key", "value")
    }
    errors: list[str] = []
    pending_upserts: dict[str, str] = {}
    pending_deletes: list[str] = []

    for spec in SETTING_SPECS:
        if only_keys is not None and spec.key not in only_keys:
            continue
        reset_flag = post_data.get(f"reset_{spec.key}") == "1"
        if reset_flag:
            pending_deletes.append(spec.key)
            continue

        if spec.secret:
            clear_flag = post_data.get(f"clear_{spec.key}") == "1"
            raw = post_data.get(f"setting_{spec.key}", "").strip()
            if clear_flag:
                pending_upserts[spec.key] = ""
            elif raw:
                pending_upserts[spec.key] = encrypt_secret(raw)
            # Se vazio e não marcou limpar: mantém o valor atual
            continue

        if spec.value_type == "bool":
            val = post_data.get(f"setting_{spec.key}") == "1"
            serialized = _serialize_value(spec, val)
            env_val = _serialize_value(spec, getattr(settings, spec.key, False))
            if serialized == env_val and spec.key not in existing_overrides:
                continue
            if serialized == env_val:
                pending_deletes.append(spec.key)
            else:
                pending_upserts[spec.key] = serialized
            continue

        raw = post_data.get(f"setting_{spec.key}")
        if raw is None:
            continue
        try:
            coerced = _coerce_value(spec, raw)
        except ValueError as exc:
            errors.append(str(exc))
            continue

        serialized = _serialize_value(spec, coerced)
        env_raw = getattr(settings, spec.key, "")
        env_serialized = _serialize_value(spec, _coerce_value(spec, env_raw))
        if serialized == env_serialized:
            if spec.key in existing_overrides:
                pending_deletes.append(spec.key)
        else:
            pending_upserts[spec.key] = serialized

    if errors:
        return 0, errors

    changed = 0
    if pending_deletes:
        deleted_count, _ = AppSetting.objects.filter(key__in=pending_deletes).delete()
        changed += deleted_count

    for key, val in pending_upserts.items():
        if existing_overrides.get(key) != val or key not in existing_overrides:
            AppSetting.objects.update_or_create(key=key, defaults={"value": val})
            changed += 1

    return changed, []


def reset_all_runtime_settings() -> int:
    from saves.models import AppSetting

    deleted, _ = AppSetting.objects.all().delete()
    return deleted


def count_plaintext_secrets() -> int:
    """Conta quantos segredos em AppSetting ainda estão armazenados em texto plano."""
    from saves.models import AppSetting

    secret_keys = [s.key for s in SETTING_SPECS if s.secret]
    try:
        rows = AppSetting.objects.filter(key__in=secret_keys).only("key", "value")
    except (OperationalError, ProgrammingError):
        return 0
    return sum(1 for row in rows if row.value and not is_encrypted_secret(row.value))


def reencrypt_plaintext_secrets() -> int:
    """Criptografa retroativamente quaisquer segredos em texto plano gravados em AppSetting."""
    from saves.models import AppSetting

    secret_keys = [s.key for s in SETTING_SPECS if s.secret]
    migrated = 0
    for row in AppSetting.objects.filter(key__in=secret_keys):
        if row.value and not is_encrypted_secret(row.value):
            row.value = encrypt_secret(row.value)
            row.save(update_fields=["value", "updated_at"])
            migrated += 1
    return migrated


def build_settings_context() -> dict:
    from saves.models import AppSetting

    db_overrides = {
        row.key: row.value for row in AppSetting.objects.all().only("key", "value")
    }

    sections: list[dict] = []
    for sec_id, sec_title, sec_desc in SECTION_META:
        fields: list[dict] = []
        for spec in SETTING_SPECS:
            if spec.section != sec_id:
                continue
            is_overridden = spec.key in db_overrides
            effective = get_setting(spec.key)
            env_val = getattr(settings, spec.key, "")
            if spec.secret:
                display_value = ""
                has_value = bool(effective)
                env_summary = "Definido no .env" if env_val else "Vazio no .env"
            elif spec.value_type == "list":
                display_value = ", ".join(effective) if isinstance(effective, (list, tuple)) else str(effective)
                has_value = bool(display_value)
                env_summary = ", ".join(env_val) if env_val else "Vazio"
            elif spec.value_type == "bool":
                display_value = bool(effective)
                has_value = bool(effective)
                env_summary = "Ligado" if env_val else "Desligado"
            else:
                display_value = str(effective)
                has_value = bool(display_value)
                env_summary = str(env_val) if env_val != "" else "Vazio"

            fields.append(
                {
                    "spec": spec,
                    "value": display_value,
                    "has_value": has_value,
                    "is_overridden": is_overridden,
                    "env_summary": env_summary,
                }
            )
        sections.append(
            {
                "id": sec_id,
                "title": sec_title,
                "description": sec_desc,
                "fields": fields,
            }
        )

    infra_items = [
        ("SAVES_ROOT", str(settings.SAVES_ROOT), "Pasta de saves montada no container"),
        ("DATA_DIR", str(settings.DATA_DIR), "Banco SQLite, snapshots e capas"),
        ("ALLOW_RESTORE", "Ativo (rw)" if settings.ALLOW_RESTORE else "Desativado (ro)", "Permite restaurar e enviar saves pelo painel"),
        ("DEBUG", "True (dev)" if settings.DEBUG else "False (produção)", "Modo de depuração do Django"),
        ("ALLOWED_HOSTS", ", ".join(settings.ALLOWED_HOSTS) or "—", "Domínios/IPs aceitos pelo painel"),
        ("TIME_ZONE", settings.TIME_ZONE, "Fuso horário de exibição"),
        ("WEBDAV_USER", settings.WEBDAV_USER or "—", "Usuário padrão do WebDAV"),
        ("WEBDAV_BIND_IP / PORT", f"{settings.WEBDAV_BIND_IP or '0.0.0.0'}:{settings.WEBDAV_PORT}", "Interface e porta do servidor WebDAV"),
        ("SECRET_KEY", "Configurada (oculta)" if settings.SECRET_KEY else "Ausente", "Chave criptográfica do Django"),
    ]

    return {
        "sections": sections,
        "override_count": len(db_overrides),
        "infra_items": infra_items,
    }
