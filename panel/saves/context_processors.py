from django.conf import settings

from .models import Conflict, Device, ScanRun
from .services.audit import is_user_readonly
from .services.runtime_settings import get_setting


def panel_summary(request):
    if not getattr(request, "user", None) or not request.user.is_authenticated:
        return {}
    return {
        "nav_open_conflicts_count": Conflict.objects.filter(
            resolved_at__isnull=True
        ).count(),
        "nav_devices_count": Device.objects.count(),
        "nav_last_scan": ScanRun.objects.order_by("-started_at").first(),
        "allow_restore": settings.ALLOW_RESTORE,
        "has_steamgriddb_key": bool(get_setting("STEAMGRIDDB_API_KEY", "")),
        "user_is_readonly": is_user_readonly(request.user),
    }
