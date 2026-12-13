from django.contrib import admin

from .models import (
    AlertState,
    AppSetting,
    Conflict,
    Device,
    Game,
    GameAlias,
    IgnoreRule,
    SaveVersion,
    ScanRun,
    TitleSerial,
    TrackedFile,
)


@admin.register(Device)
class DeviceAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "notes", "created_at")
    search_fields = ("name", "notes")


@admin.register(Game)
class GameAdmin(admin.ModelAdmin):
    list_display = ("name", "platform", "core", "has_cover", "updated_at")
    list_filter = ("platform", "core")
    search_fields = ("name", "canonical_key", "core")

    @admin.display(boolean=True, description="Capa")
    def has_cover(self, obj: Game) -> bool:
        return bool(obj.cover)


@admin.register(SaveVersion)
class SaveVersionAdmin(admin.ModelAdmin):
    list_display = (
        "game",
        "kind",
        "device",
        "short_hash",
        "size",
        "modified_at",
        "is_deleted_copy",
    )
    list_filter = ("kind", "is_deleted_copy", "device", "game__platform")
    search_fields = ("relative_path", "origin_path", "sha256", "game__name")
    readonly_fields = ("detected_at",)


@admin.register(Conflict)
class ConflictAdmin(admin.ModelAdmin):
    list_display = (
        "game",
        "relative_path",
        "reason",
        "is_open",
        "detected_at",
        "resolved_at",
    )
    list_filter = ("reason", "resolved_at")
    search_fields = ("game__name", "relative_path")
    filter_horizontal = ("versions",)


@admin.register(ScanRun)
class ScanRunAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "status",
        "started_at",
        "finished_at",
        "files_seen",
        "files_skipped",
        "new_versions",
        "conflicts_opened",
    )
    list_filter = ("status",)


@admin.register(TrackedFile)
class TrackedFileAdmin(admin.ModelAdmin):
    list_display = ("relative_path", "size", "last_sha256", "missing", "last_seen_at")
    list_filter = ("missing",)
    search_fields = ("relative_path", "last_sha256")


@admin.register(AlertState)
class AlertStateAdmin(admin.ModelAdmin):
    list_display = ("key", "last_sent_at", "last_payload", "updated_at")
    search_fields = ("key", "last_payload")


@admin.register(GameAlias)
class GameAliasAdmin(admin.ModelAdmin):
    list_display = ("canonical_key", "platform", "game", "created_at")
    list_filter = ("platform",)
    search_fields = ("canonical_key", "game__name")


@admin.register(IgnoreRule)
class IgnoreRuleAdmin(admin.ModelAdmin):
    list_display = ("pattern", "enabled", "notes", "created_at")
    list_filter = ("enabled",)
    search_fields = ("pattern", "notes")


@admin.register(TitleSerial)
class TitleSerialAdmin(admin.ModelAdmin):
    list_display = ("serial", "title", "platform", "created_at")
    list_filter = ("platform",)
    search_fields = ("serial", "title")


@admin.register(AppSetting)
class AppSettingAdmin(admin.ModelAdmin):
    list_display = ("key", "updated_at")
    search_fields = ("key",)
