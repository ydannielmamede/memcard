from __future__ import annotations

import json
import shlex


def shell_quote(value: object) -> str:
    """Quote a value for POSIX shell scripts."""
    return shlex.quote(str(value))


def powershell_quote(value: object) -> str:
    """Quote a string for PowerShell single-quoted literals."""
    return "'" + str(value).replace("'", "''") + "'"


def json_string(value: object) -> str:
    """Serialize a value for embedding in JSON-compatible provider output."""
    return json.dumps(value, ensure_ascii=False)


def desktop_string(value: object) -> str:
    """Escape the restricted characters used by .desktop executable strings."""
    return str(value).replace("\\", "\\\\").replace("\n", " ").replace("\t", " ")


def plist_string(value: object) -> str:
    """Minimal conservative plist string escaping."""
    return (
        str(value)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )
