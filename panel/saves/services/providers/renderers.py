"""Pure, platform-focused output/rendering helpers."""

from .validation import desktop_string, json_string, plist_string, powershell_quote, shell_quote

__all__ = [
    "desktop_string",
    "json_string",
    "plist_string",
    "powershell_quote",
    "shell_quote",
]
