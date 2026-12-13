from __future__ import annotations

from datetime import timedelta
import logging
from pathlib import Path
import shutil

from django.conf import settings
from django.utils import timezone
import requests

from saves.models import AlertState, Conflict, SaveVersion, ScanRun
from saves.services.runtime_settings import get_setting

logger = logging.getLogger(__name__)

STALE_SYNC_ALERT_KEY = "stale_sync"
LOW_DISK_ALERT_KEY = "low_disk"
SCAN_ERROR_ALERT_KEY = "scan_error"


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
        logger.warning("Falha ao enviar alerta para o Telegram: %s", exc)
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
        logger.warning("Falha ao enviar alerta para o Discord: %s", exc)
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
        logger.warning("Falha ao enviar alerta para o ntfy: %s", exc)
        return False


def send_notification(text: str, *, title: str = "MemCard") -> bool:
    """Envia a mensagem para todos os canais configurados (Telegram, Discord, ntfy)."""
    any_ok = False
    if send_telegram_message(text):
        any_ok = True
    if send_discord_message(text):
        any_ok = True
    if send_ntfy_message(text, title=title):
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
        msg = (
            f"⚠️ MemCard — Possível conflito de save\n"
            f"Jogo: {conflict.game.name} ({conflict.game.platform})\n"
            f"Arquivo: {conflict.relative_path}\n"
            f"Motivo: {conflict.get_reason_display()}\n"
            f"Abra o painel para comparar e escolher qual versão manter."
        )
        if send_notification(msg, title=f"MemCard — Conflito: {conflict.game.name}"):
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

    msg = (
        f"⏰ MemCard — Sem novos saves há {age.days} dia(s)\n"
        f"Último save detectado: {latest.game.name} em "
        f"{timezone.localtime(latest.detected_at).strftime('%d/%m/%Y %H:%M')}.\n"
        f"Verifique se o WebDAV e o scanner continuam rodando."
    )
    if not send_notification(msg, title="MemCard — Sem novos saves"):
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

    msg = (
        f"🚨 MemCard — Erro na varredura #{run.pk}\n"
        f"Detalhes: {run.error_message or 'Erro desconhecido'}\n"
        f"Verifique os logs do container memcard-scanner e o diretório de saves."
    )
    if not send_notification(msg, title=f"MemCard — Erro na varredura #{run.pk}"):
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
            low_targets.append(
                f"{label} ({probe}): {free_gb:.2f} GB livres de {total_gb:.1f} GB"
            )

    if not low_targets:
        return False

    now = timezone.now()
    cooldown_hours = max(0, int(get_setting("DISK_ALERT_COOLDOWN_HOURS", 24)))
    if not force and cooldown_hours > 0:
        state = AlertState.objects.filter(key=LOW_DISK_ALERT_KEY).first()
        if state and state.last_sent_at:
            if now - state.last_sent_at < timedelta(hours=cooldown_hours):
                return False

    msg = (
        f"💾 MemCard — Espaço em disco baixo (< {min_free_gb:.1f} GB)\n"
        + "\n".join(f"• {t}" for t in low_targets)
        + "\nExecute a limpeza de retenção em Armazenamento ou libere espaço no servidor."
    )
    if not send_notification(msg, title="MemCard — Disco quase cheio"):
        return False

    AlertState.objects.update_or_create(
        key=LOW_DISK_ALERT_KEY,
        defaults={
            "last_sent_at": now,
            "last_payload": "; ".join(low_targets)[:255],
        },
    )
    return True
