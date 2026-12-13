from django.urls import path

from . import views

app_name = "saves"

urlpatterns = [
    path("healthz/", views.healthz, name="healthz"),
    path("api/scan/", views.api_trigger_scan, name="api_trigger_scan"),
    path("", views.dashboard, name="dashboard"),
    path("scan/", views.trigger_scan, name="trigger_scan"),
    path("scans/status/", views.scan_status, name="scan_status"),
    path("games/<int:game_id>/", views.game_detail, name="game_detail"),
    path("games/<int:game_id>/cover/", views.game_cover, name="game_cover"),
    path(
        "games/<int:game_id>/fetch-cover/",
        views.game_fetch_cover,
        name="game_fetch_cover",
    ),
    path(
        "versions/<int:version_id>/download/",
        views.version_download,
        name="version_download",
    ),
    path(
        "versions/<int:version_id>/restore/",
        views.version_restore,
        name="version_restore",
    ),
    path(
        "versions/<int:version_id>/device/",
        views.version_set_device,
        name="version_set_device",
    ),
    path("conflicts/", views.conflict_list, name="conflict_list"),
    path(
        "conflicts/<int:conflict_id>/",
        views.conflict_detail,
        name="conflict_detail",
    ),
    path(
        "conflicts/<int:conflict_id>/resolve/",
        views.conflict_resolve,
        name="conflict_resolve",
    ),
    path("scans/", views.scan_history, name="scan_history"),
    path("connect/", views.connect_hub, name="connect_hub"),
    path(
        "connect/reveal-password/",
        views.connect_reveal_password,
        name="connect_reveal_password",
    ),
    path(
        "connect/download/<str:artifact>/",
        views.connect_download,
        name="connect_download",
    ),
]
