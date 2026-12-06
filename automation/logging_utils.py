"""Structured logging with automatic redaction of tokens, keys, passwords, and message contents."""

from __future__ import annotations

import json
import logging
import time
from typing import Any

REDACTED_KEYS = {
    "token",
    "secret",
    "password",
    "api_key",
    "apikey",
    "authorization",
    "x-aira-local-token",
    "message",
    "text",
    "content",
    "cookie",
    "cookies",
    "credential",
    "credentials",
}


def redact_sensitive(obj: Any) -> Any:
    """Recursively redact sensitive fields before writing logs or diagnostics."""
    if isinstance(obj, dict):
        cleaned: dict[str, Any] = {}
        for k, v in obj.items():
            key_lower = str(k).lower().strip()
            if any(rk in key_lower for rk in REDACTED_KEYS):
                if isinstance(v, str):
                    cleaned[k] = f"[REDACTED len={len(v)}]"
                else:
                    cleaned[k] = "[REDACTED]"
            else:
                cleaned[k] = redact_sensitive(v)
        return cleaned
    if isinstance(obj, list):
        return [redact_sensitive(item) for item in obj[:25]]
    if isinstance(obj, str) and len(obj) > 300:
        return obj[:297] + "..."
    return obj


class StructuredAuditLogger:
    """Writes sanitized structured JSON events for automation reliability and diagnostics."""

    def __init__(self, name: str = "aira.automation", max_ring_entries: int = 80) -> None:
        self._logger = logging.getLogger(name)
        if not self._logger.handlers:
            handler = logging.StreamHandler()
            handler.setFormatter(logging.Formatter("%(message)s"))
            self._logger.addHandler(handler)
            self._logger.setLevel(logging.INFO)
        self._ring: list[dict[str, Any]] = []
        self._max_ring = max_ring_entries

    def log(self, event: str, level: str = "info", **fields: Any) -> dict[str, Any]:
        entry = {
            "ts": round(time.time(), 3),
            "level": level.upper(),
            "event": event,
            **redact_sensitive(fields),
        }
        self._ring.append(entry)
        if len(self._ring) > self._max_ring:
            self._ring = self._ring[-self._max_ring :]
        line = json.dumps(entry, ensure_ascii=False)
        if level.lower() == "error":
            self._logger.error(line)
        elif level.lower() == "warning":
            self._logger.warning(line)
        else:
            self._logger.info(line)
        return entry

    def recent(self, limit: int = 25) -> list[dict[str, Any]]:
        return list(self._ring[-limit:])


audit_logger = StructuredAuditLogger()
