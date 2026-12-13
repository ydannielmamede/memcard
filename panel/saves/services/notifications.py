from __future__ import annotations

from datetime import timedelta
import logging

from django.conf import settings
from django.utils import timezone
import requests

from saves.models import AlertState, Conflict, SaveVersion

logger = logging.getLogger(__name__)

STALE_SYNC_ALERT_KEY = "stale_sync"


def send_telegram_message(text: str) -> bool:
    token = settings.TELEGRAM_BOT_TOKEN
    chat_id = settings.TELEGRAM_CHAT_ID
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


def notify_open_conflicts() -> int:
    """Envia alerta no Telegram para conflitos abertos ainda não notificados."""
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
        if send_telegram_message(msg):
            conflict.notified_at = timezone.now()
            conflict.save(update_fields=["notified_at"])
            sent += 1
    return sent


def check_stale_sync_alert(*, force: bool = False) -> bool:
    """Envia alerta caso o servidor fique muitos dias sem receber nenhum save.

    Respeita cooldown persistido em AlertState (STALE_SYNC_COOLDOWN_HOURS) para
    evitar spam quando executado periodicamente pelo memcard-scanner.
    """
    days = settings.STALE_SYNC_DAYS
    if days <= 0:
        return False

    latest = SaveVersion.objects.order_by("-detected_at").first()
    if latest is None:
        return False

    now = timezone.now()
    age = now - latest.detected_at
    if age < timedelta(days=days):
        return False

    cooldown_hours = max(0, int(getattr(settings, "STALE_SYNC_COOLDOWN_HOURS", 24)))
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
    if not send_telegram_message(msg):
        return False

    AlertState.objects.update_or_create(
        key=STALE_SYNC_ALERT_KEY,
        defaults={
            "last_sent_at": now,
            "last_payload": f"latest_version_id={latest.pk} age_days={age.days}",
        },
    )
    return True
