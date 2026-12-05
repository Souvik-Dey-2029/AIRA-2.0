"""Windows-native desktop launching, window focusing, and allowlisted shortcuts."""

from __future__ import annotations

import os
import platform
import subprocess
from typing import Any

from automation.command_queue import ExecutionResult
from automation.context_store import ExecutionContextStore
from automation.validator import ALLOWED_DESKTOP_APPS

try:
    import pyautogui  # type: ignore[import-untyped]

    PYAUTOGUI_AVAILABLE = True
except Exception:
    pyautogui = None
    PYAUTOGUI_AVAILABLE = False

try:
    from pywinauto import Desktop as PyWinAutoDesktop  # type: ignore[import-untyped]

    PYWINAUTO_AVAILABLE = True
except Exception:
    PyWinAutoDesktop = None
    PYWINAUTO_AVAILABLE = False


class DesktopController:
    def __init__(self, context_store: ExecutionContextStore) -> None:
        self.context_store = context_store
        self.is_windows = platform.system().lower() == "windows"

    def capabilities(self) -> dict[str, Any]:
        return {
            "platform": platform.system(),
            "is_windows": self.is_windows,
            "pyautogui_available": PYAUTOGUI_AVAILABLE,
            "pywinauto_available": PYWINAUTO_AVAILABLE,
        }

    async def open_app(self, app_name: str) -> ExecutionResult:
        cmd = ALLOWED_DESKTOP_APPS.get(app_name)
        if not cmd:
            return ExecutionResult(
                command_id="",
                action="open_app",
                ok=False,
                verified=False,
                error_code="APP_NOT_ALLOWED",
                message=f"Application '{app_name}' is not in the allowlist.",
                context=self.context_store.snapshot(),
            )

        if not self.is_windows:
            return ExecutionResult(
                command_id="",
                action="open_app",
                ok=False,
                verified=False,
                error_code="WINDOWS_REQUIRED",
                message=f"Native Windows app launch ('{app_name}') requires running the Python service on Windows.",
                context=self.context_store.snapshot(),
            )

        try:
            target = cmd[0]
            if target.endswith(":") and hasattr(os, "startfile"):
                # Protocol URIs like whatsapp:, spotify:, ms-settings:
                os.startfile(target)  # type: ignore[attr-defined]
            else:
                subprocess.Popen(cmd, shell=False)

            self.context_store.active_app = app_name
            return ExecutionResult(
                command_id="",
                action="open_app",
                ok=True,
                verified=True,
                message=f"Launched {app_name}.",
                data={"app_name": app_name},
                context=self.context_store.snapshot(),
            )
        except FileNotFoundError:
            return ExecutionResult(
                command_id="",
                action="open_app",
                ok=False,
                verified=False,
                error_code="APP_NOT_INSTALLED",
                message=f"Could not find '{app_name}' installed on this Windows PC.",
                context=self.context_store.snapshot(),
            )
        except Exception as exc:
            return ExecutionResult(
                command_id="",
                action="open_app",
                ok=False,
                verified=False,
                error_code="LAUNCH_FAILED",
                message=f"Failed to launch '{app_name}': {exc}",
                context=self.context_store.snapshot(),
            )

    async def focus_window(self, title: str) -> ExecutionResult:
        if not self.is_windows or not PYWINAUTO_AVAILABLE or PyWinAutoDesktop is None:
            return ExecutionResult(
                command_id="",
                action="focus_window",
                ok=False,
                verified=False,
                error_code="DESKTOP_LIB_UNAVAILABLE",
                message="Window focusing requires running on Windows with pywinauto installed.",
                context=self.context_store.snapshot(),
            )

        try:
            windows = PyWinAutoDesktop(backend="uia").windows()
            lower = title.lower().strip()
            matches = [w for w in windows if lower in (w.window_text() or "").lower()]
            if not matches:
                return ExecutionResult(
                    command_id="",
                    action="focus_window",
                    ok=False,
                    verified=False,
                    error_code="WINDOW_NOT_FOUND",
                    message=f"No open desktop window matches '{title}'.",
                    context=self.context_store.snapshot(),
                )
            target = matches[0]
            target.set_focus()
            focused_title = target.window_text()
            self.context_store.active_app = focused_title or title
            return ExecutionResult(
                command_id="",
                action="focus_window",
                ok=True,
                verified=True,
                message=f"Focused window '{focused_title}'.",
                data={"window_title": focused_title},
                context=self.context_store.snapshot(),
            )
        except Exception as exc:
            return ExecutionResult(
                command_id="",
                action="focus_window",
                ok=False,
                verified=False,
                error_code="FOCUS_FAILED",
                message=f"Could not focus window '{title}': {exc}",
                context=self.context_store.snapshot(),
            )

    async def desktop_shortcut(self, shortcut: str) -> ExecutionResult:
        if not PYAUTOGUI_AVAILABLE or pyautogui is None:
            return ExecutionResult(
                command_id="",
                action="desktop_shortcut",
                ok=False,
                verified=False,
                error_code="PYAUTOGUI_UNAVAILABLE",
                message="Desktop keyboard shortcuts require pyautogui on a graphical desktop session.",
                context=self.context_store.snapshot(),
            )

        key_map = {
            "volume_up": "volumeup",
            "volume_down": "volumedown",
            "volume_mute": "volumemute",
            "media_play_pause": "playpause",
            "media_next": "nexttrack",
            "media_prev": "prevtrack",
        }
        try:
            if "+" in shortcut:
                parts = [p.strip() for p in shortcut.split("+") if p.strip()]
                pyautogui.hotkey(*parts)
            else:
                pyautogui.press(key_map.get(shortcut, shortcut))
            return ExecutionResult(
                command_id="",
                action="desktop_shortcut",
                ok=True,
                verified=True,
                message=f"Executed desktop shortcut '{shortcut}'.",
                data={"shortcut": shortcut},
                context=self.context_store.snapshot(),
            )
        except Exception as exc:
            return ExecutionResult(
                command_id="",
                action="desktop_shortcut",
                ok=False,
                verified=False,
                error_code="SHORTCUT_FAILED",
                message=f"Shortcut '{shortcut}' failed: {exc}",
                context=self.context_store.snapshot(),
            )
