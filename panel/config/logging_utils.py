from __future__ import annotations

import json
import logging
from datetime import datetime, timezone


class StructuredJsonFormatter(logging.Formatter):
    """Emits allowlisted operational fields as JSON without serializing arbitrary extras."""

    fields = (
        "event",
        "scan_run_id",
        "job_id",
        "job_type",
        "status",
        "duration_seconds",
        "queue_seconds",
        "files_seen",
        "files_hashed",
        "files_skipped",
        "files_ignored",
        "bytes_processed",
        "new_versions",
        "conflicts_opened",
        "channel",
        "alert_event",
        "blobs_checked",
        "blobs_ok",
        "corrupt_count",
        "missing_count",
    )

    def format(self, record: logging.LogRecord) -> str:
        from saves.services.redaction import redact_sensitive_text

        message = redact_sensitive_text(record.getMessage())
        payload = {
            "timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": message,
        }
        for field in self.fields:
            value = getattr(record, field, None)
            if value is not None:
                payload[field] = value
        if record.exc_info:
            payload["exception"] = redact_sensitive_text(
                self.formatException(record.exc_info)
            )
        return json.dumps(payload, ensure_ascii=False, default=str)
