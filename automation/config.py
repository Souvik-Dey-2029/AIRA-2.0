"""Configuration for the local AIRA Python desktop automation service."""

from __future__ import annotations

import hmac
import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class AutomationConfig:
    host: str
    port: int
    auth_token: str
    browser_profile_dir: Path
    headless: bool
    dedup_window_seconds: float
    action_timeout_ms: int
    allowed_origins: tuple[str, ...]


def load_config() -> AutomationConfig:
    # Always bind strictly to loopback so only the local Aira app can reach it.
    host = "127.0.0.1"
    raw_port = os.environ.get("AIRA_AUTOMATION_PORT", "8765").strip()
    try:
        port = int(raw_port)
        if not (1024 <= port <= 65535):
            port = 8765
    except ValueError:
        port = 8765

    auth_token = os.environ.get("AIRA_AUTOMATION_TOKEN", "").strip()

    default_profile = Path.home() / ".aira" / "browser-profile"
    profile_dir = Path(os.environ.get("AIRA_BROWSER_PROFILE_DIR", str(default_profile))).expanduser()

    headless_env = os.environ.get("AIRA_BROWSER_HEADLESS", "false").strip().lower()
    headless = headless_env in {"1", "true", "yes"}

    try:
        dedup_window = float(os.environ.get("AIRA_DEDUP_WINDOW_SEC", "3.5"))
    except ValueError:
        dedup_window = 3.5

    return AutomationConfig(
        host=host,
        port=port,
        auth_token=auth_token,
        browser_profile_dir=profile_dir,
        headless=headless,
        dedup_window_seconds=max(0.5, min(dedup_window, 15.0)),
        action_timeout_ms=12000,
        allowed_origins=(
            "http://localhost:3000",
            "http://127.0.0.1:3000",
        ),
    )


def verify_local_token(expected: str, provided: str | None) -> bool:
    """Constant-time token check. If expected token is unset, allow loopback-only dev mode."""
    if not expected:
        return True
    if not provided:
        return False
    return hmac.compare_digest(expected.encode("utf-8"), provided.strip().encode("utf-8"))
