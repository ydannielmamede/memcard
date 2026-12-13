from django.conf import settings

from .models import Conflict, ScanRun


def panel_summary(request):
    if not getattr(request, "user", None) or not request.user.is_authenticated:
        return {}
    return {
        "nav_open_conflicts_count": Conflict.objects.filter(
            resolved_at__isnull=True
        ).count(),
        "nav_last_scan": ScanRun.objects.order_by("-started_at").first(),
        "allow_restore": settings.ALLOW_RESTORE,
        "has_steamgriddb_key": bool(settings.STEAMGRIDDB_API_KEY),
    }
