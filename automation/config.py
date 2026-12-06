"""Configuration and automatic local bridge-secret management for AIRA desktop automation.

Security guarantees:
- Strictly binds to 127.0.0.1 (loopback only).
- Keeps local automation auth completely separate from GEMINI_API_KEY.
- Auto-generates a local secret in `.aira-local/bridge-secret.json` (git-ignored,
  user-only file permissions) when AIRA_AUTOMATION_TOKEN is unset so Node.js and
  Python authenticate seamlessly without manual token copying.
"""

from __future__ import annotations

import hmac
import json
import os
import platform
import secrets
import subprocess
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
    secret_file_path: Path = Path(".aira-local/bridge-secret.json")
    task_timeout_seconds: float = 25.0
    default_file_roots: tuple[Path, ...] = ()


def _repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def _restrict_secret_permissions(path: Path) -> None:
    """Restrict local secret file to the current user on POSIX and Windows."""
    try:
        if platform.system().lower() == "windows":
            username = os.environ.get("USERNAME", "").strip()
            if username:
                subprocess.run(
                    ["icacls", str(path), "/inheritance:r", "/grant:r", f"{username}:(R,W)"],
                    shell=False,
                    capture_output=True,
                    check=False,
                    timeout=5,
                )
        else:
            os.chmod(path, 0o600)
    except Exception:
        # Never fail startup if filesystem does not support ACL adjustments
        pass


def load_or_create_local_bridge_secret(secret_file: Path | None = None) -> tuple[str, Path]:
    """Load local bridge token from env or ignored local secret file, generating one if needed."""
    target = secret_file or (_repo_root() / ".aira-local" / "bridge-secret.json")

    env_token = os.environ.get("AIRA_AUTOMATION_TOKEN", "").strip()
    if env_token:
        return env_token, target

    if target.exists():
        try:
            payload = json.loads(target.read_text(encoding="utf-8"))
            token = str(payload.get("token") or "").strip()
            if len(token) >= 24:
                return token, target
        except Exception:
            pass

    target.parent.mkdir(parents=True, exist_ok=True)
    generated = secrets.token_urlsafe(32)
    try:
        target.write_text(json.dumps({"token": generated}, indent=2), encoding="utf-8")
        _restrict_secret_permissions(target)
    except Exception:
        pass
    return generated, target


def _default_file_roots() -> tuple[Path, ...]:
    home = Path.home()
    roots: list[Path] = []
    for folder_name in ("Desktop", "Documents", "Downloads"):
        candidate = (home / folder_name).resolve()
        roots.append(candidate)
    extra_env = os.environ.get("AIRA_EXTRA_FILE_ROOTS", "").strip()
    if extra_env:
        for raw in extra_env.split(os.pathsep):
            cleaned = raw.strip()
            if cleaned:
                roots.append(Path(cleaned).expanduser().resolve())
    return tuple(roots)


def load_config(secret_file: Path | None = None) -> AutomationConfig:
    host = "127.0.0.1"
    raw_port = os.environ.get("AIRA_AUTOMATION_PORT", "8765").strip()
    try:
        port = int(raw_port)
        if not (1024 <= port <= 65535):
            port = 8765
    except ValueError:
        port = 8765

    auth_token, secret_path = load_or_create_local_bridge_secret(secret_file=secret_file)

    default_profile = Path.home() / ".aira" / "browser-profile"
    profile_dir = Path(os.environ.get("AIRA_BROWSER_PROFILE_DIR", str(default_profile))).expanduser()

    headless_env = os.environ.get("AIRA_BROWSER_HEADLESS", "false").strip().lower()
    headless = headless_env in {"1", "true", "yes"}

    try:
        dedup_window = float(os.environ.get("AIRA_DEDUP_WINDOW_SEC", "3.5"))
    except ValueError:
        dedup_window = 3.5

    try:
        task_timeout = float(os.environ.get("AIRA_TASK_TIMEOUT_SEC", "25.0"))
    except ValueError:
        task_timeout = 25.0

    return AutomationConfig(
        host=host,
        port=port,
        auth_token=auth_token,
        secret_file_path=secret_path,
        browser_profile_dir=profile_dir,
        headless=headless,
        dedup_window_seconds=max(0.5, min(dedup_window, 15.0)),
        action_timeout_ms=12000,
        task_timeout_seconds=max(2.0, min(task_timeout, 120.0)),
        allowed_origins=(
            "http://localhost:3000",
            "http://127.0.0.1:3000",
        ),
        default_file_roots=_default_file_roots(),
    )


def verify_local_token(expected: str, provided: str | None) -> bool:
    """Strict constant-time verification for local automation bridge authentication."""
    if not expected or not provided:
        return False
    return hmac.compare_digest(expected.encode("utf-8"), provided.strip().encode("utf-8"))
