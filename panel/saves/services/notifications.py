from __future__ import annotations

import logging
import shutil
from datetime import timedelta
from pathlib import Path

import requests
from django.conf import settings
from django.utils import timezone

from saves.models import AlertState, Conflict, Game, SaveVersion, ScanRun
from saves.services.redaction import redact_sensitive_text
from saves.services.runtime_settings import get_setting

logger = logging.getLogger(__name__)

STALE_SYNC_ALERT_KEY = "stale_sync"
LOW_DISK_ALERT_KEY = "low_disk"
SCAN_ERROR_ALERT_KEY = "scan_error"
WEEKLY_SUMMARY_ALERT_KEY = "weekly_summary"


def build_panel_link(path: str) -> str:
    base = str(get_setting("PANEL_PUBLIC_URL", "") or "").strip().rstrip("/")
    if not base:
        return ""
    norm = "/" + (path or "").lstrip("/")
    return f"{base}{norm}"


def _channel_accepts_event(setting_key: str, event: str) -> bool:
    raw = str(get_setting(setting_key, "*") or "*").strip().lower()
    if not raw or raw in {"*", "all"}:
        return True
    if raw in {"none", "off", "0"}:
        return False
    allowed = {item.strip() for item in raw.split(",") if item.strip()}
    return event.strip().lower() in allowed


def get_configured_notification_channels() -> list[str]:
    channels: list[str] = []
    if get_setting("TELEGRAM_BOT_TOKEN", "") and get_setting("TELEGRAM_CHAT_ID", ""):
        channels.append("Telegram")
    if get_setting("DISCORD_WEBHOOK_URL", ""):
        channels.append("Discord")
    if get_setting("NTFY_URL", ""):
        channels.append("ntfy")
    return channels


def send_telegram_message(text: str) -> bool:
    token = get_setting("TELEGRAM_BOT_TOKEN", "")
    chat_id = get_setting("TELEGRAM_CHAT_ID", "")
    if not token or not chat_id:
        return False

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    try:
        resp = requests.post(
            url,
            json={"chat_id": chat_id, "text": text, "disable_web_page_preview": True},
            timeout=15,
        )
        resp.raise_for_status()
        return True
    except Exception as exc:
        logger.warning(
            "Falha ao enviar alerta para o Telegram: %s",
            redact_sensitive_text(exc, token, url),
            extra={"event": "notification.failed", "channel": "telegram"},
        )
        return False


def send_discord_message(text: str) -> bool:
    webhook_url = str(get_setting("DISCORD_WEBHOOK_URL", "") or "").strip()
    if not webhook_url:
        return False

    try:
        resp = requests.post(
            webhook_url,
            json={"content": text[:1950]},
            timeout=15,
        )
        resp.raise_for_status()
        return True
    except Exception as exc:
        logger.warning(
            "Falha ao enviar alerta para o Discord: %s",
            redact_sensitive_text(exc, webhook_url),
            extra={"event": "notification.failed", "channel": "discord"},
        )
        return False


def send_ntfy_message(text: str, *, title: str = "MemCard") -> bool:
    ntfy_url = str(get_setting("NTFY_URL", "") or "").strip()
    if not ntfy_url:
        return False

    headers = {
        "Title": title,
        "User-Agent": "MemCard/1.0",
    }
    token = str(get_setting("NTFY_TOKEN", "") or "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"

    try:
        resp = requests.post(
            ntfy_url,
            data=text.encode("utf-8"),
            headers=headers,
            timeout=15,
        )
        resp.raise_for_status()
        return True
    except Exception as exc:
        logger.warning(
            "Falha ao enviar alerta para o ntfy: %s",
            redact_sensitive_text(exc, ntfy_url, token),
            extra={"event": "notification.failed", "channel": "ntfy"},
        )
        return False


def send_notification(
    text: str,
    *,
    title: str = "MemCard",
    event: str = "general",
) -> bool:
    """Envia a mensagem para os canais configurados respeitando o roteamento por tipo de evento."""
    any_ok = False
    if _channel_accepts_event("NOTIFY_TELEGRAM_EVENTS", event) and send_telegram_message(text):
        any_ok = True
    if _channel_accepts_event("NOTIFY_DISCORD_EVENTS", event) and send_discord_message(text):
        any_ok = True
    if _channel_accepts_event("NOTIFY_NTFY_EVENTS", event) and send_ntfy_message(
        text, title=title
    ):
        any_ok = True
    return any_ok


def send_test_notification() -> tuple[list[str], list[str]]:
    """Envia alerta de teste para cada canal configurado. Retorna (enviados, falhas)."""
    now_str = timezone.localtime(timezone.now()).strftime("%d/%m/%Y %H:%M:%S")
    msg = (
        f"✅ MemCard — Alerta de teste\n"
        f"Notificações funcionando corretamente ({now_str})."
    )
    succeeded: list[str] = []
    failed: list[str] = []

    if get_setting("TELEGRAM_BOT_TOKEN", "") and get_setting("TELEGRAM_CHAT_ID", ""):
        (succeeded if send_telegram_message(msg) else failed).append("Telegram")
    if get_setting("DISCORD_WEBHOOK_URL", ""):
        (succeeded if send_discord_message(msg) else failed).append("Discord")
    if get_setting("NTFY_URL", ""):
        (succeeded if send_ntfy_message(msg, title="MemCard — Teste") else failed).append("ntfy")

    return succeeded, failed


def notify_open_conflicts() -> int:
    """Envia alerta para conflitos abertos ainda não notificados."""
    pending = Conflict.objects.filter(
        resolved_at__isnull=True, notified_at__isnull=True
    ).select_related("game")

    sent = 0
    for conflict in pending:
        link = build_panel_link(f"/conflicts/{conflict.pk}/")
        link_line = f"\nResolver agora: {link}" if link else ""
        msg = (
            f"⚠️ MemCard — Possível conflito de save\n"
            f"Jogo: {conflict.game.name} ({conflict.game.platform})\n"
            f"Motivo: {conflict.get_reason_display()}\n"
            f"Abra o painel para consultar o arquivo, comparar e escolher qual versão manter.{link_line}"
        )
        if send_notification(
            msg,
            title=f"MemCard — Conflito: {conflict.game.name}",
            event="conflict",
        ):
            conflict.notified_at = timezone.now()
            conflict.save(update_fields=["notified_at"])
            sent += 1
    return sent


def check_stale_sync_alert(*, force: bool = False) -> bool:
    """Envia alerta caso o servidor fique muitos dias sem receber nenhum save."""
    days = int(get_setting("STALE_SYNC_DAYS", 7))
    if days <= 0:
        return False

    latest = SaveVersion.objects.order_by("-detected_at").first()
    if latest is None:
        return False

    now = timezone.now()
    age = now - latest.detected_at
    if age < timedelta(days=days):
        return False

    cooldown_hours = max(0, int(get_setting("STALE_SYNC_COOLDOWN_HOURS", 24)))
    if not force and cooldown_hours > 0:
        state = AlertState.objects.filter(key=STALE_SYNC_ALERT_KEY).first()
        if state and state.last_sent_at:
            if now - state.last_sent_at < timedelta(hours=cooldown_hours):
                return False

    link = build_panel_link("/activity/")
    link_line = f"\nPainel: {link}" if link else ""
    msg = (
        f"⏰ MemCard — Sem novos saves há {age.days} dia(s)\n"
        f"Último save detectado: {latest.game.name} em "
        f"{timezone.localtime(latest.detected_at).strftime('%d/%m/%Y %H:%M')}.\n"
        f"Verifique se o WebDAV e o scanner continuam rodando.{link_line}"
    )
    if not send_notification(msg, title="MemCard — Sem novos saves", event="stale_sync"):
        return False

    AlertState.objects.update_or_create(
        key=STALE_SYNC_ALERT_KEY,
        defaults={
            "last_sent_at": now,
            "last_payload": f"latest_version_id={latest.pk} age_days={age.days}",
        },
    )
    return True


def notify_scan_error(run: ScanRun, *, force: bool = False) -> bool:
    """Envia alerta quando uma varredura termina com status ERROR (com cooldown anti-spam)."""
    if run.status != ScanRun.Status.ERROR:
        return False

    now = timezone.now()
    cooldown_min = max(0, int(get_setting("SCAN_ERROR_COOLDOWN_MINUTES", 60)))
    if not force and cooldown_min > 0:
        state = AlertState.objects.filter(key=SCAN_ERROR_ALERT_KEY).first()
        if state and state.last_sent_at:
            if now - state.last_sent_at < timedelta(minutes=cooldown_min):
                return False

    link = build_panel_link("/scans/")
    link_line = f"\nVarreduras: {link}" if link else ""
    msg = (
        f"🚨 MemCard — Erro na varredura #{run.pk}\n"
        "A varredura não foi concluída. Consulte o histórico no painel para ver os detalhes.\n"
        f"Verifique os logs do container memcard-scanner e o diretório de saves.{link_line}"
    )
    if not send_notification(
        msg,
        title=f"MemCard — Erro na varredura #{run.pk}",
        event="scan_error",
    ):
        return False

    AlertState.objects.update_or_create(
        key=SCAN_ERROR_ALERT_KEY,
        defaults={
            "last_sent_at": now,
            "last_payload": f"run_id={run.pk}"[:255],
        },
    )
    return True


def check_low_disk_alert(*, force: bool = False) -> bool:
    """Envia alerta se o espaço livre em SAVES_ROOT ou DATA_DIR cair abaixo de DISK_LOW_FREE_GB."""
    min_free_gb = float(get_setting("DISK_LOW_FREE_GB", 2.0))
    if min_free_gb <= 0:
        return False

    min_free_bytes = int(min_free_gb * (1024**3))
    low_targets: list[str] = []
    seen_devs: set[int] = set()

    for label, path in (
        ("SAVES_ROOT", Path(settings.SAVES_ROOT)),
        ("DATA_DIR", Path(settings.DATA_DIR)),
    ):
        probe = path if path.exists() else path.parent
        try:
            dev_id = probe.stat().st_dev
            if dev_id in seen_devs:
                continue
            seen_devs.add(dev_id)
            du = shutil.disk_usage(probe)
        except OSError:
            continue
        if du.free < min_free_bytes:
            free_gb = du.free / (1024**3)
            total_gb = du.total / (1024**3) if du.total else 0.0
            low_targets.append(f"{label}: {free_gb:.2f} GB livres de {total_gb:.1f} GB")

    if not low_targets:
        return False

    now = timezone.now()
    cooldown_hours = max(0, int(get_setting("DISK_ALERT_COOLDOWN_HOURS", 24)))
    if not force and cooldown_hours > 0:
        state = AlertState.objects.filter(key=LOW_DISK_ALERT_KEY).first()
        if state and state.last_sent_at:
            if now - state.last_sent_at < timedelta(hours=cooldown_hours):
                return False

    link = build_panel_link("/storage/")
    link_line = f"\nArmazenamento: {link}" if link else ""
    msg = (
        f"💾 MemCard — Espaço em disco baixo (< {min_free_gb:.1f} GB)\n"
        + "\n".join(f"• {t}" for t in low_targets)
        + f"\nExecute a limpeza de retenção em Armazenamento ou libere espaço no servidor.{link_line}"
    )
    if not send_notification(msg, title="MemCard — Disco quase cheio", event="low_disk"):
        return False

    AlertState.objects.update_or_create(
        key=LOW_DISK_ALERT_KEY,
        defaults={
            "last_sent_at": now,
            "last_payload": "; ".join(
                item.split(":", maxsplit=1)[0] for item in low_targets
            )[:255],
        },
    )
    return True


def send_weekly_summary(*, force: bool = False) -> bool:
    """Envia resumo semanal opcional de atividade e saúde do servidor (cooldown de 7 dias)."""
    if not force and not bool(get_setting("WEEKLY_SUMMARY_ENABLED", False)):
        return False

    now = timezone.now()
    if not force:
        state = AlertState.objects.filter(key=WEEKLY_SUMMARY_ALERT_KEY).first()
        if state and state.last_sent_at and (now - state.last_sent_at < timedelta(days=7)):
            return False

    since = now - timedelta(days=7)
    new_versions = SaveVersion.objects.filter(detected_at__gte=since).count()
    active_games = (
        SaveVersion.objects.filter(detected_at__gte=since)
        .values("game_id")
        .distinct()
        .count()
    )
    total_games = Game.objects.count()
    open_conflicts = Conflict.objects.filter(resolved_at__isnull=True).count()
    disk_str = "indisponível"
    try:
        du = shutil.disk_usage(Path(settings.DATA_DIR))
        disk_str = f"{du.free / (1024**3):.1f} GB livres de {du.total / (1024**3):.1f} GB"
    except OSError:
        pass

    link = build_panel_link("/activity/")
    link_line = f"\nAtividade: {link}" if link else ""
    msg = (
        f"📊 MemCard — Resumo Semanal\n"
        f"• Novos saves (7d): {new_versions} em {active_games} jogo(s)\n"
        f"• Catálogo total: {total_games} jogo(s)\n"
        f"• Conflitos abertos: {open_conflicts}\n"
        f"• Disco (DATA_DIR): {disk_str}{link_line}"
    )
    if not send_notification(msg, title="MemCard — Resumo Semanal", event="weekly"):
        return False

    AlertState.objects.update_or_create(
        key=WEEKLY_SUMMARY_ALERT_KEY,
        defaults={
            "last_sent_at": now,
            "last_payload": f"versions_7d={new_versions} conflicts={open_conflicts}",
        },
    )
    return True
