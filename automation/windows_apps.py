"""Windows Application Discovery, Window Management, and UIA/Win32 Desktop Automation Engine.

Uses Windows UI Automation (UIA) first via pywinauto, with Win32 fallback for compatible apps.
Discovers installed Windows apps dynamically across Start Menu shortcuts, App Execution Aliases,
Registry App Paths, packaged Start Apps, and known executable paths.
"""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from automation.command_queue import ExecutionResult
from automation.context_store import ExecutionContextStore
from automation.logging_utils import audit_logger

try:
    from pywinauto import Desktop as PyWinAutoDesktop  # type: ignore[import-untyped]

    PYWINAUTO_AVAILABLE = True
except Exception:
    PyWinAutoDesktop = None
    PYWINAUTO_AVAILABLE = False

try:
    import pyperclip  # type: ignore[import-untyped]

    PYPERCLIP_AVAILABLE = True
except Exception:
    pyperclip = None
    PYPERCLIP_AVAILABLE = False

try:
    import pyautogui  # type: ignore[import-untyped]

    PYAUTOGUI_AVAILABLE = True
except Exception:
    pyautogui = None
    PYAUTOGUI_AVAILABLE = False


@dataclass
class InstalledApp:
    name: str
    normalized_name: str
    source: str  # start_menu | execution_alias | packaged_app | registry | known_path | path_lookup
    launch_target: str
    launch_kind: str  # executable | shortcut | aumid | protocol
    aliases: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "source": self.source,
            "launch_kind": self.launch_kind,
            "launch_target": self.launch_target,
        }


@dataclass
class WindowInfo:
    handle: int
    title: str
    app_name: str
    process_id: int
    state: str  # normal | minimized | maximized
    is_active: bool = False
    backend: str = "uia"
    is_hung: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "handle": self.handle,
            "title": self.title,
            "app_name": self.app_name,
            "process_id": self.process_id,
            "state": self.state,
            "is_active": self.is_active,
            "backend": self.backend,
            "is_hung": self.is_hung,
        }


# Well-known alias mappings so voice variations ("WhatsApp Desktop", "VS Code", "Antigravity") match reliably
APP_ALIAS_MAP: dict[str, tuple[str, ...]] = {
    "whatsapp": ("whatsapp", "whatsapp desktop", "whatsapp beta", "व्हाट्सएप", "হোয়াটসঅ্যাপ"),
    "notepad": ("notepad", "नोटपैड", "নোটপ্যাড"),
    "antigravity": ("antigravity", "anti gravity", "antigravity ide"),
    "chrome": ("chrome", "google chrome", "क्रोम"),
    "edge": ("edge", "microsoft edge"),
    "vscode": ("vscode", "vs code", "visual studio code", "code"),
    "calculator": ("calculator", "calc"),
    "explorer": ("explorer", "file explorer", "windows explorer"),
    "terminal": ("terminal", "windows terminal", "wt"),
    "spotify": ("spotify",),
    "paint": ("paint", "mspaint"),
}


class WindowsSystemBackend:
    """Real Windows OS adapter using Start Menu / Registry / AppX / UIA (pywinauto) with Win32 fallback."""

    def __init__(self) -> None:
        self.is_windows = platform.system().lower() == "windows"
        self._clipboard_fallback: str = ""

    def discover_installed_apps(self) -> list[InstalledApp]:
        apps: dict[str, InstalledApp] = {}
        if not self.is_windows:
            return []

        # 1. Windows App Execution Aliases (%LOCALAPPDATA%\Microsoft\WindowsApps)
        local_app_data = os.environ.get("LOCALAPPDATA", "")
        if local_app_data:
            win_apps = Path(local_app_data) / "Microsoft" / "WindowsApps"
            if win_apps.is_dir():
                for exe in win_apps.glob("*.exe"):
                    stem = exe.stem.lower()
                    apps[stem] = InstalledApp(
                        name=exe.stem,
                        normalized_name=stem,
                        source="execution_alias",
                        launch_target=str(exe),
                        launch_kind="executable",
                    )

        # 2. Windows Start Menu shortcuts (.lnk)
        start_dirs = [
            Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
            Path(os.environ.get("PROGRAMDATA", "C:\\ProgramData")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
        ]
        for sdir in start_dirs:
            if not sdir.is_dir():
                continue
            for lnk in sdir.rglob("*.lnk"):
                norm = lnk.stem.lower().strip()
                if norm and norm not in apps:
                    apps[norm] = InstalledApp(
                        name=lnk.stem,
                        normalized_name=norm,
                        source="start_menu",
                        launch_target=str(lnk),
                        launch_kind="shortcut",
                    )

        # 3. Registered Packaged Apps (UWP/MSIX like WhatsApp Desktop, Notepad, Calculator)
        try:
            proc = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-NonInteractive",
                    "-Command",
                    "Get-StartApps | ConvertTo-Json -Compress",
                ],
                shell=False,
                capture_output=True,
                text=True,
                timeout=6,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                import json

                raw_items = json.loads(proc.stdout)
                if isinstance(raw_items, dict):
                    raw_items = [raw_items]
                for item in raw_items or []:
                    name = str(item.get("Name") or "").strip()
                    app_id = str(item.get("AppID") or "").strip()
                    if name and app_id:
                        norm = name.lower()
                        apps[norm] = InstalledApp(
                            name=name,
                            normalized_name=norm,
                            source="packaged_app",
                            launch_target=f"shell:AppsFolder\\{app_id}",
                            launch_kind="aumid",
                        )
        except Exception:
            pass

        # 4. Registry App Paths & PATH lookup for core Windows / developer executables
        try:
            import winreg  # type: ignore[import-not-found]

            for root_hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                try:
                    with winreg.OpenKey(root_hive, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths") as key:
                        idx = 0
                        while True:
                            try:
                                sub_name = winreg.EnumKey(key, idx)
                                idx += 1
                            except OSError:
                                break
                            try:
                                with winreg.OpenKey(key, sub_name) as sub:
                                    exe_path, _ = winreg.QueryValueEx(sub, None)
                                    if exe_path and Path(str(exe_path).strip('"')).exists():
                                        stem = Path(sub_name).stem.lower()
                                        apps.setdefault(
                                            stem,
                                            InstalledApp(
                                                name=Path(sub_name).stem,
                                                normalized_name=stem,
                                                source="registry",
                                                launch_target=str(exe_path).strip('"'),
                                                launch_kind="executable",
                                            ),
                                        )
                            except OSError:
                                continue
                except OSError:
                    continue
        except ImportError:
            pass

        # 5. Known executable locations & PATH binaries (including Antigravity / VS Code / Notepad)
        known_candidates: list[tuple[str, list[str]]] = [
            ("Notepad", ["notepad.exe"]),
            ("Calculator", ["calc.exe"]),
            ("File Explorer", ["explorer.exe"]),
            ("Google Chrome", ["chrome.exe", r"C:\Program Files\Google\Chrome\Application\chrome.exe"]),
            ("Microsoft Edge", ["msedge.exe", r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"]),
            ("VS Code", ["code.cmd", "code.exe", str(Path(local_app_data) / "Programs" / "Microsoft VS Code" / "Code.exe")]),
            (
                "Antigravity",
                [
                    "antigravity.exe",
                    "antigravity.cmd",
                    str(Path(local_app_data) / "Programs" / "Antigravity" / "Antigravity.exe"),
                    str(Path(local_app_data) / "Programs" / "antigravity" / "Antigravity.exe"),
                ],
            ),
            ("Windows Terminal", ["wt.exe"]),
        ]
        for display_name, candidates in known_candidates:
            norm = display_name.lower()
            if norm in apps:
                continue
            for cand in candidates:
                resolved = shutil.which(cand) or (cand if Path(cand).exists() else None)
                if resolved:
                    apps[norm] = InstalledApp(
                        name=display_name,
                        normalized_name=norm,
                        source="known_path",
                        launch_target=resolved,
                        launch_kind="executable",
                    )
                    break

        return sorted(apps.values(), key=lambda a: a.name.lower())

    def launch_installed_app(self, app: InstalledApp) -> tuple[bool, str]:
        if not self.is_windows:
            return False, f"Native Windows launch for '{app.name}' requires running on Windows."
        try:
            if app.launch_kind == "aumid":
                low_name = app.name.lower().strip()
                if low_name == "notepad":
                    subprocess.Popen(["notepad.exe"], shell=False)
                elif low_name == "calculator":
                    subprocess.Popen(["calc.exe"], shell=False)
                elif hasattr(os, "startfile"):
                    os.startfile(app.launch_target)  # type: ignore[attr-defined]
                else:
                    subprocess.Popen(["explorer.exe", app.launch_target], shell=False)
            elif app.launch_kind in {"shortcut", "protocol"} and hasattr(os, "startfile"):
                os.startfile(app.launch_target)  # type: ignore[attr-defined]
            else:
                subprocess.Popen([app.launch_target], shell=False)
            return True, f"Launched {app.name}."
        except Exception as exc:
            return False, f"Failed to launch {app.name}: {exc}"

    def _query_windows(self, backend: str = "uia") -> list[tuple[Any, WindowInfo]]:
        if not self.is_windows or not PYWINAUTO_AVAILABLE or PyWinAutoDesktop is None:
            return []
        results: list[tuple[Any, WindowInfo]] = []
        try:
            desktop = PyWinAutoDesktop(backend=backend)
            for win in desktop.windows(visible_only=True):
                try:
                    title = (win.window_text() or "").strip()
                    if not title:
                        continue
                    handle = int(win.handle)
                    pid = int(win.process_id())
                    state = "normal"
                    try:
                        if win.is_minimized():
                            state = "minimized"
                        elif win.is_maximized():
                            state = "maximized"
                    except Exception:
                        pass
                    is_active = False
                    try:
                        is_active = bool(win.has_keyboard_focus())
                    except Exception:
                        pass
                    app_guess = title.split(" - ")[-1].strip() if " - " in title else title
                    results.append(
                        (
                            win,
                            WindowInfo(
                                handle=handle,
                                title=title,
                                app_name=app_guess,
                                process_id=pid,
                                state=state,
                                is_active=is_active,
                                backend=backend,
                            ),
                        )
                    )
                except Exception:
                    continue
        except Exception:
            return []
        return results

    def _query_win32_enum(self) -> list[tuple[Any, WindowInfo]]:
        """Enumerate visible top-level application windows via Win32 EnumWindows."""
        if not self.is_windows:
            return []
        try:
            import ctypes
            import ctypes.wintypes
            import psutil  # type: ignore[import-untyped]
        except Exception:
            return []

        user32 = ctypes.windll.user32
        fg_hwnd = int(user32.GetForegroundWindow() or 0)
        excluded_classes = {"Progman", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "WorkerW"}
        results: list[tuple[Any, WindowInfo]] = []

        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)

        def _cb(hwnd: int, _lparam: int) -> bool:
            try:
                if not user32.IsWindowVisible(hwnd):
                    return True
                length = user32.GetWindowTextLengthW(hwnd)
                if length <= 0:
                    return True
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                title = (buf.value or "").strip()
                if not title:
                    return True

                cls_buf = ctypes.create_unicode_buffer(256)
                user32.GetClassNameW(hwnd, cls_buf, 256)
                if cls_buf.value in excluded_classes:
                    return True

                pid = ctypes.wintypes.DWORD()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                pid_int = int(pid.value)
                app_name = title.split(" - ")[-1].strip() if " - " in title else title
                try:
                    app_name = psutil.Process(pid_int).name()
                except Exception:
                    pass

                state = "normal"
                if user32.IsIconic(hwnd):
                    state = "minimized"
                elif user32.IsZoomed(hwnd):
                    state = "maximized"

                is_hung = False
                try:
                    is_hung = bool(user32.IsHungAppWindow(hwnd))
                except Exception:
                    pass

                results.append(
                    (
                        hwnd,
                        WindowInfo(
                            handle=int(hwnd),
                            title=title,
                            app_name=app_name,
                            process_id=pid_int,
                            state=state,
                            is_active=(int(hwnd) == fg_hwnd),
                            backend="win32_enum",
                            is_hung=is_hung,
                        ),
                    )
                )
            except Exception:
                pass
            return True

        user32.EnumWindows(WNDENUMPROC(_cb), 0)
        return results

    def list_open_windows(self) -> list[WindowInfo]:
        items = self._query_windows("uia")
        if not items:
            items = self._query_windows("win32")
        if not items:
            items = self._query_win32_enum()
        return [info for _, info in items]

    def _find_window(
        self,
        title: str | None = None,
        handle: int | None = None,
        pid: int | None = None,
        process_name: str | None = None,
    ) -> tuple[Any | None, WindowInfo | None]:
        for backend in ("uia", "win32"):
            items = self._query_windows(backend)
            if handle is not None:
                for win, info in items:
                    if info.handle == handle:
                        return win, info
            if pid is not None:
                for win, info in items:
                    if info.process_id == pid:
                        return win, info
            if process_name:
                pn = process_name.lower().strip()
                for win, info in items:
                    if pn in info.app_name.lower():
                        return win, info
            if title:
                q = title.lower().strip()
                for win, info in items:
                    if q in info.title.lower() or q in info.app_name.lower():
                        return win, info
            elif items:
                for win, info in items:
                    if info.is_active:
                        return win, info
                return items[0]
        # Fallback to direct Win32 EnumWindows if pywinauto backends missed the target
        enum_items = self._query_win32_enum()
        if handle is not None:
            for win, info in enum_items:
                if info.handle == handle:
                    return win, info
        if pid is not None:
            for win, info in enum_items:
                if info.process_id == pid:
                    return win, info
        if process_name:
            pn = process_name.lower().strip()
            for win, info in enum_items:
                if pn in info.app_name.lower():
                    return win, info
        if title:
            q = title.lower().strip()
            for win, info in enum_items:
                if q in info.title.lower() or q in info.app_name.lower():
                    return win, info
        elif enum_items:
            for win, info in enum_items:
                if info.is_active:
                    return win, info
            return enum_items[0]
        return None, None

    def focus_window(self, title: str | None = None, handle: int | None = None) -> tuple[bool, WindowInfo | None, str]:
        win, info = self._find_window(title=title, handle=handle)
        if not win or not info:
            return False, None, f"Could not find open window matching '{title or handle}'."
        try:
            if isinstance(win, int):
                import ctypes
                user32 = ctypes.windll.user32
                kernel32 = ctypes.windll.kernel32
                if info.state == "minimized":
                    user32.ShowWindow(win, 9)  # SW_RESTORE
                else:
                    user32.ShowWindow(win, 5)  # SW_SHOW
                fg_before = int(user32.GetForegroundWindow() or 0)
                if fg_before and fg_before != win:
                    fg_tid = user32.GetWindowThreadProcessId(fg_before, None)
                    cur_tid = kernel32.GetCurrentThreadId()
                    if fg_tid and cur_tid and fg_tid != cur_tid:
                        user32.AttachThreadInput(cur_tid, fg_tid, True)
                        user32.BringWindowToTop(win)
                        user32.SetForegroundWindow(win)
                        user32.AttachThreadInput(cur_tid, fg_tid, False)
                    else:
                        user32.BringWindowToTop(win)
                        user32.SetForegroundWindow(win)
                else:
                    user32.BringWindowToTop(win)
                    user32.SetForegroundWindow(win)
                fg = int(user32.GetForegroundWindow() or 0)
                if fg != info.handle:
                    return False, info, f"Attempted to focus '{info.title}', but foreground window is {fg}."
            else:
                if info.state == "minimized":
                    win.restore()
                win.set_focus()
                if self.is_windows:
                    import ctypes
                    fg = int(ctypes.windll.user32.GetForegroundWindow() or 0)
                    if fg and fg != info.handle:
                        return False, info, f"Attempted to focus '{info.title}', but foreground window is {fg}."
            info.state = "normal" if info.state == "minimized" else info.state
            info.is_active = True
            return True, info, f"Focused '{info.title}'."
        except Exception as exc:
            return False, info, f"Failed to focus '{info.title}': {exc}"

    def set_window_state(
        self,
        action: str,
        title: str | None = None,
        handle: int | None = None,
    ) -> tuple[bool, WindowInfo | None, str]:
        win, info = self._find_window(title=title, handle=handle)
        if not win or not info:
            return False, None, f"Could not find open window matching '{title or handle}'."
        try:
            if isinstance(win, int):
                import ctypes
                user32 = ctypes.windll.user32
                if action == "minimize":
                    user32.ShowWindow(win, 6)  # SW_MINIMIZE
                    info.state = "minimized"
                elif action == "maximize":
                    user32.ShowWindow(win, 3)  # SW_MAXIMIZE
                    info.state = "maximized"
                elif action == "restore":
                    user32.ShowWindow(win, 9)  # SW_RESTORE
                    info.state = "normal"
                elif action == "close":
                    WM_CLOSE = 0x0010
                    user32.PostMessageW(win, WM_CLOSE, 0, 0)
                    return True, info, f"Sent graceful close to '{info.title}'."
                return True, info, f"Window '{info.title}' state is now {info.state}."

            if action == "minimize":
                win.minimize()
                info.state = "minimized"
            elif action == "maximize":
                win.maximize()
                info.state = "maximized"
            elif action == "restore":
                win.restore()
                info.state = "normal"
            elif action == "close":
                # Graceful close (WM_CLOSE) — never force-kill unrelated processes!
                win.close()
                return True, info, f"Sent graceful close to '{info.title}'."
            return True, info, f"Window '{info.title}' state is now {info.state}."
        except Exception as exc:
            return False, info, f"Could not {action} '{info.title}': {exc}"

    def inspect_uia_snapshot(self, title: str | None = None) -> dict[str, Any]:
        """Capture lightweight diagnostic UIA snapshot on desktop failures (no sensitive text)."""
        win, info = self._find_window(title=title)
        if not win or not info:
            return {"found": False, "query": title or "", "open_window_count": len(self.list_open_windows())}
        controls: list[dict[str, str]] = []
        try:
            for child in win.descendants()[:20]:
                try:
                    controls.append(
                        {
                            "control_type": str(child.element_info.control_type or ""),
                            "name": str(child.element_info.name or "")[:60],
                        }
                    )
                except Exception:
                    continue
        except Exception:
            pass
        return {"found": True, "window": info.to_dict(), "sample_controls": controls}

    def read_clipboard(self) -> str:
        if PYPERCLIP_AVAILABLE and pyperclip is not None:
            try:
                return str(pyperclip.paste() or "")
            except Exception:
                pass
        return self._clipboard_fallback

    def write_clipboard(self, text: str) -> bool:
        self._clipboard_fallback = text
        if PYPERCLIP_AVAILABLE and pyperclip is not None:
            try:
                pyperclip.copy(text)
                return True
            except Exception:
                return False
        return not self.is_windows

    def paste_into_active_window(self) -> bool:
        if PYAUTOGUI_AVAILABLE and pyautogui is not None:
            try:
                pyautogui.hotkey("ctrl", "v")
                time.sleep(0.15)
                return True
            except Exception:
                return False
        return False


class WindowsAppManager:
    """High-level WindowsDesktopAutomation engine for app discovery, launching, window control, and clipboard."""

    def __init__(
        self,
        context_store: ExecutionContextStore,
        backend: WindowsSystemBackend | None = None,
    ) -> None:
        self.context_store = context_store
        self.backend = backend or WindowsSystemBackend()
        self._app_cache: list[InstalledApp] = []
        self._cache_ts: float = 0.0

    def capabilities(self) -> dict[str, Any]:
        return {
            "platform": platform.system(),
            "is_windows": self.backend.is_windows,
            "pywinauto_available": PYWINAUTO_AVAILABLE,
            "pyautogui_available": PYAUTOGUI_AVAILABLE,
            "pyperclip_available": PYPERCLIP_AVAILABLE,
        }

    def get_installed_apps(self, force_refresh: bool = False) -> list[InstalledApp]:
        if force_refresh or not self._app_cache or (time.monotonic() - self._cache_ts > 60.0):
            self._app_cache = self.backend.discover_installed_apps()
            self._cache_ts = time.monotonic()
        return list(self._app_cache)

    def resolve_installed_app(self, query: str) -> InstalledApp | None:
        apps = self.get_installed_apps()
        q = query.lower().strip()
        if not q:
            return None

        # Expand aliases
        candidate_terms = {q}
        for canonical, aliases in APP_ALIAS_MAP.items():
            if q == canonical or q in aliases:
                candidate_terms.add(canonical)
                candidate_terms.update(aliases)

        # 1. Exact match
        for app in apps:
            if app.normalized_name in candidate_terms or app.name.lower() in candidate_terms:
                return app

        # 2. Substring match
        for term in sorted(candidate_terms, key=len, reverse=True):
            for app in apps:
                if term in app.normalized_name or term in app.name.lower():
                    return app
        return None

    async def list_installed_apps(self, query: str | None = None) -> ExecutionResult:
        apps = self.get_installed_apps(force_refresh=True)
        if query:
            q = query.lower().strip()
            apps = [a for a in apps if q in a.name.lower() or q in a.normalized_name]
        return ExecutionResult(
            command_id="",
            action="list_installed_apps",
            target="windows",
            ok=True,
            verified=True,
            verification={"verified": True, "count": len(apps)},
            message=f"Discovered {len(apps)} installed Windows application(s).",
            data={"apps": [a.to_dict() for a in apps[:50]], "total": len(apps)},
            context=self.context_store.snapshot(),
        )

    async def launch_app(self, app_name: str) -> ExecutionResult:
        # Check if a matching window is already open — focus instead of duplicating when appropriate
        open_windows = self.backend.list_open_windows()
        q_lower = app_name.lower().strip()
        for w in open_windows:
            if q_lower in w.title.lower() or q_lower in w.app_name.lower():
                ok, info, msg = self.backend.focus_window(handle=w.handle)
                if ok and info:
                    self.context_store.update_active_window(info.app_name, info.title, info.handle)
                    return ExecutionResult(
                        command_id="",
                        action="launch_app",
                        target=info.app_name,
                        ok=True,
                        verified=True,
                        verification={"verified": True, "reused_window": True, "handle": info.handle},
                        message=f"{info.app_name} is already open; brought it to the front.",
                        data={"window": info.to_dict(), "reused_window": True},
                        context=self.context_store.snapshot(),
                    )

        app = self.resolve_installed_app(app_name)
        if app is None:
            if not self.backend.is_windows:
                return ExecutionResult(
                    command_id="",
                    action="launch_app",
                    target=app_name,
                    ok=False,
                    verified=False,
                    error_code="WINDOWS_REQUIRED",
                    message=f"Launching '{app_name}' requires the local Python automation service running on Windows.",
                    context=self.context_store.snapshot(),
                )
            return ExecutionResult(
                command_id="",
                action="launch_app",
                target=app_name,
                ok=False,
                verified=False,
                error_code="APP_NOT_FOUND",
                message=f"Could not find '{app_name}' installed on this Windows computer.",
                context=self.context_store.snapshot(),
            )

        launched, msg = self.backend.launch_installed_app(app)
        if not launched:
            return ExecutionResult(
                command_id="",
                action="launch_app",
                target=app.name,
                ok=False,
                verified=False,
                error_code="LAUNCH_FAILED",
                message=msg,
                context=self.context_store.snapshot(),
            )

        # Verify window readiness after launch
        verified_window: WindowInfo | None = None
        for _ in range(8):
            windows = self.backend.list_open_windows()
            for w in windows:
                if app.normalized_name in w.title.lower() or app.normalized_name in w.app_name.lower() or q_lower in w.title.lower():
                    verified_window = w
                    break
            if verified_window:
                break
            time.sleep(0.25)

        if verified_window:
            self.context_store.update_active_window(app.name, verified_window.title, verified_window.handle)
        else:
            self.context_store.update_active_window(app.name, app.name, None)

        audit_logger.log("launch_app", app=app.name, verified=bool(verified_window))
        return ExecutionResult(
            command_id="",
            action="launch_app",
            target=app.name,
            ok=True,
            verified=bool(verified_window),
            verification={
                "verified": bool(verified_window),
                "window_title": verified_window.title if verified_window else None,
            },
            message=(
                f"Opened {app.name}."
                if verified_window
                else f"Started {app.name}, though its window has not appeared yet."
            ),
            data={
                "app": app.to_dict(),
                "window": verified_window.to_dict() if verified_window else None,
            },
            context=self.context_store.snapshot(),
        )

    async def list_open_windows(self) -> ExecutionResult:
        windows = self.backend.list_open_windows()
        return ExecutionResult(
            command_id="",
            action="list_open_windows",
            target="windows",
            ok=True,
            verified=True,
            verification={"verified": True, "count": len(windows)},
            message=f"{len(windows)} open window(s) detected.",
            data={"windows": [w.to_dict() for w in windows]},
            context=self.context_store.snapshot(),
        )

    async def get_active_window(self) -> ExecutionResult:
        windows = self.backend.list_open_windows()
        active = next((w for w in windows if w.is_active), None)
        if not active:
            return ExecutionResult(
                command_id="",
                action="get_active_window",
                target="windows",
                ok=False,
                verified=False,
                error_code="NO_ACTIVE_WINDOW",
                message="No active Windows application window could be identified.",
                context=self.context_store.snapshot(),
            )
        self.context_store.update_active_window(active.app_name, active.title, active.handle)
        return ExecutionResult(
            command_id="",
            action="get_active_window",
            target=active.app_name,
            ok=True,
            verified=True,
            verification={"verified": True, "handle": active.handle},
            message=f"Active window is '{active.title}'.",
            data={"window": active.to_dict()},
            context=self.context_store.snapshot(),
        )

    async def focus_window(self, title: str | None = None, handle: int | None = None) -> ExecutionResult:
        ok, info, msg = self.backend.focus_window(title=title, handle=handle)
        if not ok or not info:
            self.context_store.last_uia_snapshot = self.backend.inspect_uia_snapshot(title)
            return ExecutionResult(
                command_id="",
                action="focus_window",
                target=title or str(handle or ""),
                ok=False,
                verified=False,
                error_code="WINDOW_NOT_FOUND",
                message=msg,
                context=self.context_store.snapshot(),
            )
        self.context_store.update_active_window(info.app_name, info.title, info.handle)
        return ExecutionResult(
            command_id="",
            action="focus_window",
            target=info.app_name,
            ok=True,
            verified=True,
            verification={"verified": True, "handle": info.handle, "is_active": info.is_active},
            message=msg,
            data={"window": info.to_dict()},
            context=self.context_store.snapshot(),
        )

    async def control_window(self, verb: str, title: str | None = None, handle: int | None = None) -> ExecutionResult:
        target_title = title or self.context_store.active_window_title or None
        target_handle = handle if handle is not None else (None if title else self.context_store.active_window_handle)

        ok, info, msg = self.backend.set_window_state(verb, title=target_title, handle=target_handle)
        action_name = f"{verb}_window"
        if not ok or not info:
            self.context_store.last_uia_snapshot = self.backend.inspect_uia_snapshot(target_title)
            return ExecutionResult(
                command_id="",
                action=action_name,
                target=target_title or "window",
                ok=False,
                verified=False,
                error_code="WINDOW_ACTION_FAILED",
                message=msg,
                context=self.context_store.snapshot(),
            )

        if verb == "close":
            # Verify window closed gracefully
            remaining = [w for w in self.backend.list_open_windows() if w.handle == info.handle]
            verified_closed = len(remaining) == 0
            if verified_closed and self.context_store.active_window_handle == info.handle:
                self.context_store.update_active_window("none", "", None)
            return ExecutionResult(
                command_id="",
                action="close_window",
                target=info.app_name,
                ok=True,
                verified=verified_closed,
                verification={"verified": verified_closed, "graceful_close": True},
                message=(
                    f"Closed '{info.title}'."
                    if verified_closed
                    else f"Requested close on '{info.title}', but the window is still open (it may have unsaved changes)."
                ),
                data={"window": info.to_dict()},
                context=self.context_store.snapshot(),
            )

        if verb in {"maximize", "restore"}:
            self.context_store.update_active_window(info.app_name, info.title, info.handle)

        return ExecutionResult(
            command_id="",
            action=action_name,
            target=info.app_name,
            ok=True,
            verified=True,
            verification={"verified": True, "state": info.state, "handle": info.handle},
            message=msg,
            data={"window": info.to_dict()},
            context=self.context_store.snapshot(),
        )

    async def get_window_state(self, title: str | None = None, handle: int | None = None) -> ExecutionResult:
        target_title = title or self.context_store.active_window_title or None
        windows = self.backend.list_open_windows()
        match = None
        if handle is not None:
            match = next((w for w in windows if w.handle == handle), None)
        elif target_title:
            q = target_title.lower()
            match = next((w for w in windows if q in w.title.lower() or q in w.app_name.lower()), None)
        if not match:
            return ExecutionResult(
                command_id="",
                action="get_window_state",
                target=target_title or "",
                ok=False,
                verified=False,
                error_code="WINDOW_NOT_FOUND",
                message=f"Window '{target_title or handle}' is not currently open.",
                context=self.context_store.snapshot(),
            )
        return ExecutionResult(
            command_id="",
            action="get_window_state",
            target=match.app_name,
            ok=True,
            verified=True,
            verification={"verified": True, "state": match.state},
            message=f"'{match.title}' is {match.state}.",
            data={"window": match.to_dict()},
            context=self.context_store.snapshot(),
        )

    async def transfer_clipboard_to_target(
        self,
        target_app: str,
        text: str | None = None,
        source_app: str | None = None,
        preview_only: bool = False,
    ) -> ExecutionResult:
        """Copy explicit text (or existing clipboard) into a verified target application window."""
        payload_text = text if text is not None else self.backend.read_clipboard()
        if not payload_text.strip():
            return ExecutionResult(
                command_id="",
                action="clipboard_transfer",
                target=target_app,
                ok=False,
                verified=False,
                error_code="EMPTY_SOURCE_CONTENT",
                message="No source text or clipboard content was provided to transfer.",
                context=self.context_store.snapshot(),
            )

        preview = payload_text[:160] + ("..." if len(payload_text) > 160 else "")
        if preview_only:
            return ExecutionResult(
                command_id="",
                action="clipboard_transfer",
                target=target_app,
                ok=True,
                verified=True,
                requires_confirmation=True,
                message=f"Ready to paste into {target_app}. Preview: \"{preview}\". Should I proceed?",
                data={"preview": preview, "length": len(payload_text), "target_app": target_app},
                context=self.context_store.snapshot(),
            )

        # Verify destination window exists and focus it first
        focus_res = await self.focus_window(title=target_app)
        if not focus_res.ok:
            # Try launching target app if it's installed (e.g. Antigravity)
            launch_res = await self.launch_app(target_app)
            if not launch_res.ok:
                return ExecutionResult(
                    command_id="",
                    action="clipboard_transfer",
                    target=target_app,
                    ok=False,
                    verified=False,
                    error_code="TARGET_WINDOW_UNAVAILABLE",
                    message=f"Could not find or launch destination application '{target_app}'.",
                    context=self.context_store.snapshot(),
                )

        wrote = self.backend.write_clipboard(payload_text)
        pasted = self.backend.paste_into_active_window() if wrote else False
        verified_clip = self.backend.read_clipboard() == payload_text
        verified = bool(wrote and pasted and verified_clip)

        return ExecutionResult(
            command_id="",
            action="clipboard_transfer",
            target=target_app,
            ok=verified,
            verified=verified,
            verification={
                "verified": verified,
                "clipboard_matched": verified_clip,
                "paste_dispatched": pasted,
                "source_app": source_app or "chat",
            },
            message=(
                f"Pasted {len(payload_text)} characters into {target_app}."
                if verified
                else f"Could not verify paste into {target_app}; make sure the editor input is focused on Windows."
            ),
            data={"target_app": target_app, "length": len(payload_text), "preview": preview},
            context=self.context_store.snapshot(),
        )

    async def open_antigravity_cli(self, working_dir: str | None = None) -> ExecutionResult:
        """Launch Antigravity CLI only if genuinely installed on PATH (distinct from Antigravity IDE)."""
        if not self.backend.is_windows:
            return ExecutionResult(
                command_id="",
                action="open_antigravity_cli",
                target="antigravity-cli",
                ok=False,
                verified=False,
                error_code="WINDOWS_REQUIRED",
                message="Opening Antigravity CLI requires running on Windows.",
                context=self.context_store.snapshot(),
            )
        cli_bin = shutil.which("antigravity") or shutil.which("agy")
        if not cli_bin:
            return ExecutionResult(
                command_id="",
                action="open_antigravity_cli",
                target="antigravity-cli",
                ok=False,
                verified=False,
                error_code="CLI_NOT_INSTALLED",
                message="Antigravity CLI is not installed or not found on PATH.",
                context=self.context_store.snapshot(),
            )
        try:
            subprocess.Popen(["wt.exe", "-d", working_dir or str(Path.home()), cli_bin], shell=False)
            self.context_store.update_active_window("Antigravity CLI", "Antigravity CLI", None)
            return ExecutionResult(
                command_id="",
                action="open_antigravity_cli",
                target="antigravity-cli",
                ok=True,
                verified=True,
                verification={"verified": True, "cli_path": cli_bin},
                message="Opened Antigravity CLI.",
                data={"cli_path": cli_bin, "working_dir": working_dir or str(Path.home())},
                context=self.context_store.snapshot(),
            )
        except Exception as exc:
            return ExecutionResult(
                command_id="",
                action="open_antigravity_cli",
                target="antigravity-cli",
                ok=False,
                verified=False,
                error_code="CLI_LAUNCH_FAILED",
                message=f"Failed to launch Antigravity CLI: {exc}",
                context=self.context_store.snapshot(),
            )
