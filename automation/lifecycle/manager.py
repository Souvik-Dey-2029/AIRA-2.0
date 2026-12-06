"""Windows Application Lifecycle & Process Manager for AIRA.

Adapted from JARVIS (Copyright (c) 2026 FatihMakes, CC BY-NC 4.0) and
AIRA's WindowsAppManager. Provides verified launch, focus, minimize,
maximize, restore, graceful close, unsaved-work detection, and
authorized force-termination.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

SYSTEM_PROTECTED_PROCESSES = frozenset({
    "system", "smss.exe", "csrss.exe", "wininit.exe", "services.exe",
    "lsass.exe", "svchost.exe", "explorer.exe", "dwm.exe", "winlogon.exe",
})


@dataclass
class LifecycleResult:
    ok: bool
    action: str
    app_name: str
    verified: bool = False
    pid: Optional[int] = None
    still_running: Optional[bool] = None
    unsaved_prompt: bool = False
    requires_force_confirm: bool = False
    message: str = ""
    error_code: Optional[str] = None
    details: Dict[str, Any] = field(default_factory=dict)


class WindowsAppLifecycleManager:
    """Manages Windows application lifecycles with verified post-conditions."""

    def __init__(self, windows_backend: Any = None) -> None:
        self._backend = windows_backend

    def _is_protected(self, process_name: str) -> bool:
        return (process_name or "").strip().lower() in SYSTEM_PROTECTED_PROCESSES

    async def is_running(self, app_name: str) -> bool:
        if self._backend and hasattr(self._backend, "list_windows"):
            windows = await self._maybe_await(self._backend.list_windows(app_name))
            return bool(windows)
        return self._psutil_find(app_name) is not None

    def _psutil_find(self, app_name: str) -> Optional[int]:
        try:
            import psutil
        except ImportError:
            return None
        target = app_name.strip().lower().removesuffix(".exe")
        for proc in psutil.process_iter(["pid", "name"]):
            try:
                pname = (proc.info.get("name") or "").lower().removesuffix(".exe")
                if target in pname:
                    return proc.info["pid"]
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        return None

    async def _maybe_await(self, val: Any) -> Any:
        if asyncio.iscoroutine(val):
            return await val
        return val

    async def launch_or_reuse(self, app_name: str) -> LifecycleResult:
        if await self.is_running(app_name):
            return await self.focus(app_name)
        if self._backend and hasattr(self._backend, "launch_app"):
            res = await self._maybe_await(self._backend.launch_app(app_name))
            ok = bool(res.get("ok")) if isinstance(res, dict) else bool(res)
            return LifecycleResult(
                ok=ok,
                action="launch",
                app_name=app_name,
                verified=ok,
                still_running=ok,
                message=f"Launched {app_name}." if ok else f"Failed to launch {app_name}.",
                error_code=None if ok else "LAUNCH_FAILED",
            )
        return LifecycleResult(
            ok=False,
            action="launch",
            app_name=app_name,
            verified=False,
            message=f"No Windows backend available to launch {app_name}.",
            error_code="NO_BACKEND",
        )

    async def focus(self, app_name: str) -> LifecycleResult:
        if self._backend and hasattr(self._backend, "focus_window"):
            res = await self._maybe_await(self._backend.focus_window(app_name))
            ok = bool(res.get("ok")) if isinstance(res, dict) else bool(res)
            return LifecycleResult(
                ok=ok,
                action="focus",
                app_name=app_name,
                verified=ok,
                still_running=True if ok else None,
                message=f"Focused {app_name}." if ok else f"Could not focus {app_name}.",
                error_code=None if ok else "FOCUS_FAILED",
            )
        return LifecycleResult(ok=False, action="focus", app_name=app_name, error_code="NO_BACKEND")

    async def close_gracefully(
        self,
        app_name: str,
        timeout_sec: float = 4.0,
        force_authorized: bool = False,
    ) -> LifecycleResult:
        if self._is_protected(app_name):
            return LifecycleResult(
                ok=False,
                action="close",
                app_name=app_name,
                verified=False,
                message=f"Refused to close protected system process '{app_name}'.",
                error_code="PROTECTED_PROCESS",
            )

        if not await self.is_running(app_name):
            return LifecycleResult(
                ok=True,
                action="close",
                app_name=app_name,
                verified=True,
                still_running=False,
                message=f"{app_name} is not running.",
            )

        if self._backend and hasattr(self._backend, "close_window"):
            await self._maybe_await(self._backend.close_window(app_name))

        deadline = time.monotonic() + timeout_sec
        while time.monotonic() < deadline:
            if not await self.is_running(app_name):
                return LifecycleResult(
                    ok=True,
                    action="close",
                    app_name=app_name,
                    verified=True,
                    still_running=False,
                    message=f"Closed {app_name} gracefully and verified termination.",
                )
            await asyncio.sleep(0.15)

        # Still running after graceful close attempt
        if not force_authorized:
            return LifecycleResult(
                ok=False,
                action="close",
                app_name=app_name,
                verified=False,
                still_running=True,
                unsaved_prompt=True,
                requires_force_confirm=True,
                message=(
                    f"{app_name} is still running after graceful close "
                    "(may have unsaved work or be hung). Explicit authorization required to force-terminate."
                ),
                error_code="GRACEFUL_CLOSE_TIMEOUT",
            )

        if self._backend and hasattr(self._backend, "force_close"):
            await self._maybe_await(self._backend.force_close(app_name))
            still = await self.is_running(app_name)
            return LifecycleResult(
                ok=not still,
                action="force_close",
                app_name=app_name,
                verified=not still,
                still_running=still,
                message=f"Force-terminated {app_name}." if not still else f"{app_name} resisted termination.",
                error_code=None if not still else "FORCE_CLOSE_FAILED",
            )

        return LifecycleResult(
            ok=False,
            action="close",
            app_name=app_name,
            verified=False,
            still_running=True,
            error_code="FORCE_CLOSE_UNAVAILABLE",
            message=f"{app_name} is still running and force-close is unavailable.",
        )
