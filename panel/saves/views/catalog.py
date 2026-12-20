"""Dashboard, catalog, search and bulk-catalog views."""

from saves.views_legacy import (
    api_quick_search,
    dashboard,
    game_banner,
    game_cover,
    game_cover_search,
    game_cover_select,
    game_cover_upload,
    game_detail,
    game_fetch_banner,
    game_fetch_cover,
    game_merge,
    game_rename,
    game_set_retention,
    game_toggle_favorite,
    games_bulk_action,
)

__all__ = [
    "api_quick_search",
    "dashboard",
    "game_banner",
    "game_cover",
    "game_cover_search",
    "game_cover_select",
    "game_cover_upload",
    "game_detail",
    "game_fetch_banner",
    "game_fetch_cover",
    "game_merge",
    "game_rename",
    "game_set_retention",
    "game_toggle_favorite",
    "games_bulk_action",
]
