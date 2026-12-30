"""Short-lived WebDAV metadata probes for Linux monitors."""

import re
import subprocess
import urllib.parse


def marker(base, filename, auth):
    """Return the existing marker format, '' for 404, None for an inconclusive probe.

    Raise FileNotFoundError when curl is absent so standalone agents can use urllib.
    """
    url = base.rstrip("/") + "/" + urllib.parse.quote(filename.lstrip("/"))
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return None
    if (
        parts.scheme not in ("http", "https")
        or not parts.hostname
        or parts.username is not None
        or parts.query
        or parts.fragment
        or re.search(r'[\x00-\x20"\\\x7f]', url)
    ):
        return None
    # Pass even the URL via stdin, never in the process listing. Disable .curlrc,
    # URL globbing and redirects. This path is only for maintenance HEAD requests.
    config = f'url = "{url}"\n'
    if auth:
        if not re.fullmatch(r"Basic [A-Za-z0-9+/]+=*", auth):
            return None
        config += f'header = "Authorization: {auth}"\n'
    try:
        result = subprocess.run(
            [
                "/usr/bin/curl",
                "-q",
                "--silent",
                "--head",
                "--globoff",
                "--max-time",
                "4",
                "--proto",
                "=http,https",
                "--dump-header",
                "-",
                "--output",
                "/dev/null",
                "--config",
                "-",
            ],
            input=config.encode(),
            capture_output=True,
            timeout=5,
            check=False,
        )
    except FileNotFoundError:
        raise
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode:
        return None
    # A proxy CONNECT or 1xx response may precede the final response.
    rows = (
        result.stdout.decode("latin1")
        .replace("\r\n", "\n")
        .rstrip("\n")
        .split("\n\n")[-1]
        .split("\n")
    )
    status = rows[0].split()
    if len(status) < 2 or not status[0].startswith("HTTP/"):
        return None
    if status[1] == "404":
        return ""
    if not re.fullmatch("2[0-9]{2}", status[1]):
        return None
    headers = {}
    for row in rows[1:]:
        key, sep, value = row.partition(":")
        if sep:
            headers[key.lower()] = value.strip()
    value = "|".join(headers.get(key, "") for key in ("etag", "last-modified", "content-length"))
    return value if value != "||" else None
