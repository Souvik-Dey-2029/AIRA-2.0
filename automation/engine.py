"""Unified AIRA Automation Engine connecting BrowserAutomation and WindowsDesktopAutomation.

Architecture:
- BrowserAutomation: PlaywrightBrowserController (tabs, navigation, DOM, verified video playback) + WhatsAppController (Web)
- WindowsDesktopAutomation: WindowsAppManager (app discovery, UIA/Win32 windows, clipboard transfer, Antigravity CLI),
  WhatsAppDesktopAdapter, NotepadController, DesktopFileManager, DesktopController (shortcuts), and experimental CallAssistantMode.
- Single sequential CommandExecutionQueue with deduplication, interruption, timeouts, and structured redacted audit logs.
"""

from __future__ import annotations

import platform
import subprocess
from typing import Any

from automation.browser_controller import PlaywrightBrowserController
from automation.call_assistant import CallAssistantMode
from automation.command_queue import CommandExecutionQueue, ExecutionResult
from automation.config import AutomationConfig, load_config
from automation.context_store import ExecutionContextStore
from automation.desktop_controller import DesktopController
from automation.file_manager import DesktopFileManager
from automation.logging_utils import audit_logger
from automation.notepad_controller import NotepadController
from automation.validator import (
    ALLOWED_SCOPED_COMMANDS,
    ActionType,
    ValidationError,
    validate_action_request,
)
from automation.whatsapp_controller import WhatsAppController
from automation.whatsapp_desktop import WhatsAppDesktopAdapter
from automation.windows_apps import WindowsAppManager


# Actions where repeating the same command immediately is genuinely intentional
SEMANTIC_REPEAT_ALLOWED: set[ActionType] = {
    ActionType.SCROLL_PAGE,
    ActionType.NAVIGATE_HISTORY,
    ActionType.SWITCH_TAB,
    ActionType.LIST_TABS,
    ActionType.READ_PAGE_CONTENT,
    ActionType.VIDEO_CONTROL,
    ActionType.VIDEO_VERIFY_PLAYBACK,
    ActionType.LIST_INSTALLED_APPS,
    ActionType.LIST_OPEN_WINDOWS,
    ActionType.GET_ACTIVE_WINDOW,
    ActionType.GET_WINDOW_STATE,
    ActionType.NOTEPAD_GET_STATE,
    ActionType.NOTEPAD_SWITCH_TAB,
    ActionType.FILE_LIST,
    ActionType.FILE_READ,
    ActionType.FILE_SEARCH,
    ActionType.WHATSAPP_READ_MESSAGES,
    ActionType.WHATSAPP_CANCEL_DRAFT,
    ActionType.WHATSAPP_CALL_CONTROL,
    ActionType.CALL_ASSISTANT_STATUS,
    ActionType.CALL_ASSISTANT_LIST_DEVICES,
    ActionType.CALL_ASSISTANT_TEST_ROUTING,
    ActionType.CALL_ASSISTANT_ENABLE,
    ActionType.CALL_ASSISTANT_DISABLE,
    ActionType.CALL_ASSISTANT_CONSENT,
}


class AutomationEngine:
    def __init__(
        self,
        config: AutomationConfig | None = None,
        browser_controller: Any | None = None,
        desktop_controller: DesktopController | None = None,
        windows_manager: WindowsAppManager | None = None,
        file_manager: DesktopFileManager | None = None,
        notepad_controller: NotepadController | None = None,
        whatsapp_desktop: WhatsAppDesktopAdapter | None = None,
        call_assistant: CallAssistantMode | None = None,
    ) -> None:
        self.config = config or load_config()
        self.context_store = ExecutionContextStore()
        self.queue = CommandExecutionQueue(
            dedup_window_seconds=self.config.dedup_window_seconds,
            default_timeout_seconds=self.config.task_timeout_seconds,
        )

        # BrowserAutomation subsystem
        self.browser = browser_controller or PlaywrightBrowserController(
            self.config, self.context_store, self.queue
        )

        # WindowsDesktopAutomation subsystem
        self.desktop = desktop_controller or DesktopController(self.context_store)
        self.windows = windows_manager or WindowsAppManager(self.context_store)
        self.files = file_manager or DesktopFileManager(self.config, self.context_store)
        self.notepad = notepad_controller or NotepadController(self.windows, self.files, self.context_store)

        # WhatsApp Web (preserved as `self.whatsapp` for backward compatibility) + WhatsApp Desktop adapter
        self.whatsapp = WhatsAppController(
            self.browser, self.desktop, self.context_store, self.queue
        )
        self.whatsapp_desktop = whatsapp_desktop or WhatsAppDesktopAdapter(
            self.windows, self.context_store, self.queue
        )

        # Experimental CallAssistantMode (disabled by default)
        self.call_assistant = call_assistant or CallAssistantMode(self.context_store)

    def health(self) -> dict[str, Any]:
        return {
            "status": "ok",
            "service": "aira-desktop-automation",
            "version": "2.0.0",
            "platform": platform.system(),
            "playwright_available": self.browser.is_available,
            "browser_running": self.browser.is_running,
            "busy": self.queue.is_busy,
            "active_command_id": self.queue.active_command_id,
            "desktop": self.desktop.capabilities(),
            "windows": self.windows.capabilities(),
            "call_assistant": self.call_assistant.capabilities(),
            "active_tabs": len(self.context_store.open_tabs),
        }

    def capabilities(self) -> dict[str, Any]:
        return {
            "platform": platform.system(),
            "browser": {
                "playwright_available": self.browser.is_available,
                "running": self.browser.is_running,
                "verified_video_playback": True,
            },
            "windows_desktop": self.windows.capabilities(),
            "whatsapp": {
                "desktop_installed": self.whatsapp_desktop.is_installed(),
                "web_supported": self.browser.is_available,
            },
            "notepad": {"supported": True, "auto_save": False},
            "files": {
                "approved_roots": [str(p) for p in self.files.approved_roots],
                "sensitive_files_blocked": True,
            },
            "scoped_commands": sorted(ALLOWED_SCOPED_COMMANDS.keys()),
            "call_assistant": self.call_assistant.capabilities(),
        }

    def diagnostics(self) -> dict[str, Any]:
        return {
            "platform": platform.system(),
            "busy": self.queue.is_busy,
            "active_command_id": self.queue.active_command_id,
            "last_uia_snapshot": self.context_store.last_uia_snapshot,
            "recent_audit_events": audit_logger.recent(limit=30),
        }

    def get_context(self) -> dict[str, Any]:
        snap = self.context_store.snapshot()
        snap["prompt_summary"] = self.context_store.to_prompt_summary()
        return snap

    def interrupt(self) -> dict[str, Any]:
        if self.call_assistant.state.enabled:
            self.call_assistant.disable()
        return self.queue.interrupt()

    async def execute(
        self,
        action: str,
        params: dict[str, Any] | None = None,
        command_id: str | None = None,
        confirmed: bool = False,
    ) -> ExecutionResult:
        try:
            action_type, normalized = validate_action_request(action, params)
        except ValidationError as exc:
            audit_logger.log("action.validation_failed", action=action, ok=False, error=str(exc))
            return ExecutionResult(
                command_id=command_id or "",
                action=action,
                target="validator",
                ok=False,
                verified=False,
                error_code="VALIDATION_ERROR",
                message=str(exc),
                context=self.context_store.snapshot(),
            )

        async def _run() -> ExecutionResult:
            res = await self._dispatch(action_type, normalized, confirmed=confirmed)
            self.context_store.record_action(
                command_id=command_id or "",
                action=action_type.value,
                params=normalized,
                ok=res.ok,
                verified=res.verified,
                message=res.message,
                target=res.target,
            )
            audit_logger.log(
                "action.executed",
                action=action_type.value,
                target=res.target,
                ok=res.ok,
                verified=res.verified,
                error_code=res.error_code,
            )
            res.context = self.context_store.snapshot()
            return res

        return await self.queue.execute(
            command_id=command_id,
            action=action_type.value,
            params=normalized,
            runner=_run,
            allow_semantic_repeat=(action_type in SEMANTIC_REPEAT_ALLOWED),
        )

    def _resolve_whatsapp_route(self, requested_mode: str = "auto") -> str:
        """Choose desktop vs web cleanly without silently substituting web when desktop was requested."""
        if requested_mode in {"desktop", "web"}:
            return requested_mode
        active_mode = self.context_store.whatsapp_state.get("mode")
        if active_mode in {"desktop", "web"}:
            return active_mode
        if self.whatsapp_desktop.is_installed():
            return "desktop"
        return "desktop_missing"

    async def _open_project_terminal(self, working_dir: str) -> ExecutionResult:
        try:
            resolved_dir = self.files.resolve_approved_path(working_dir)
        except ValueError as exc:
            return ExecutionResult(
                command_id="",
                action="open_project_terminal",
                target=working_dir,
                ok=False,
                verified=False,
                message=str(exc),
                error_code="PATH_DENIED",
            )

        if not resolved_dir.is_dir():
            return ExecutionResult(
                command_id="",
                action="open_project_terminal",
                target=str(resolved_dir),
                ok=False,
                verified=False,
                message=f"Project directory '{resolved_dir}' does not exist.",
                error_code="FOLDER_NOT_FOUND",
            )

        if not self.windows.backend.is_windows:
            return ExecutionResult(
                command_id="",
                action="open_project_terminal",
                target=str(resolved_dir),
                ok=False,
                verified=False,
                message="Opening a Windows Terminal window requires running on Windows.",
                error_code="WINDOWS_REQUIRED",
            )

        try:
            subprocess.Popen(["wt.exe", "-d", str(resolved_dir)], shell=False)
            self.context_store.update_active_window("Windows Terminal", str(resolved_dir), None)
            return ExecutionResult(
                command_id="",
                action="open_project_terminal",
                target=str(resolved_dir),
                ok=True,
                verified=True,
                verification={"verified": True, "working_dir": str(resolved_dir)},
                message=f"Opened terminal in '{resolved_dir}'.",
                data={"working_dir": str(resolved_dir)},
                context=self.context_store.snapshot(),
            )
        except Exception as exc:
            return ExecutionResult(
                command_id="",
                action="open_project_terminal",
                target=str(resolved_dir),
                ok=False,
                verified=False,
                message=f"Failed to launch Windows Terminal: {exc}",
                error_code="TERMINAL_LAUNCH_FAILED",
            )

    async def _run_scoped_command(
        self,
        command_key: str,
        working_dir: str,
        confirmed: bool = False,
    ) -> ExecutionResult:
        spec = ALLOWED_SCOPED_COMMANDS.get(command_key)
        if not spec:
            return ExecutionResult(
                command_id="",
                action="run_scoped_command",
                target=command_key,
                ok=False,
                verified=False,
                message=f"Command '{command_key}' is not allowlisted.",
                error_code="COMMAND_DISALLOWED",
            )

        try:
            resolved_dir = self.files.resolve_approved_path(working_dir)
        except ValueError as exc:
            return ExecutionResult(
                command_id="",
                action="run_scoped_command",
                target=working_dir,
                ok=False,
                verified=False,
                message=str(exc),
                error_code="PATH_DENIED",
            )

        if not resolved_dir.is_dir():
            return ExecutionResult(
                command_id="",
                action="run_scoped_command",
                target=str(resolved_dir),
                ok=False,
                verified=False,
                message=f"Working directory '{resolved_dir}' does not exist.",
                error_code="FOLDER_NOT_FOUND",
            )

        argv = list(spec["argv"])
        if spec.get("mutates_state") and not confirmed:
            conf = self.context_store.create_pending_confirmation(
                action="run_scoped_command",
                summary=f"Run allowlisted command '{' '.join(argv)}' inside '{resolved_dir}'?",
                payload={"command_key": command_key, "working_dir": str(resolved_dir)},
            )
            return ExecutionResult(
                command_id="",
                action="run_scoped_command",
                target=command_key,
                ok=False,
                verified=False,
                requires_confirmation=True,
                error_code="CONFIRMATION_REQUIRED",
                message=f"Please confirm before running '{' '.join(argv)}' in '{resolved_dir.name}'.",
                data={"confirmation_id": conf.confirmation_id, "argv": argv, "working_dir": str(resolved_dir)},
                context=self.context_store.snapshot(),
            )

        try:
            proc = subprocess.run(
                argv,
                cwd=str(resolved_dir),
                shell=False,
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            self.context_store.clear_pending_confirmation()
            ok = proc.returncode == 0
            stdout_excerpt = (proc.stdout or "").strip()[:1200]
            stderr_excerpt = (proc.stderr or "").strip()[:600]
            return ExecutionResult(
                command_id="",
                action="run_scoped_command",
                target=command_key,
                ok=ok,
                verified=ok,
                error_code=None if ok else "COMMAND_FAILED",
                verification={"returncode": proc.returncode, "working_dir": str(resolved_dir)},
                message=(
                    f"Completed '{' '.join(argv)}' in '{resolved_dir.name}'."
                    if ok
                    else f"Command '{' '.join(argv)}' exited with code {proc.returncode}."
                ),
                data={
                    "command_key": command_key,
                    "working_dir": str(resolved_dir),
                    "returncode": proc.returncode,
                    "stdout": stdout_excerpt,
                    "stderr": stderr_excerpt,
                },
                context=self.context_store.snapshot(),
            )
        except Exception as exc:
            return ExecutionResult(
                command_id="",
                action="run_scoped_command",
                target=command_key,
                ok=False,
                verified=False,
                message=f"Failed to execute '{command_key}': {exc}",
                error_code="COMMAND_ERROR",
            )

    async def _dispatch(
        self,
        action_type: ActionType,
        params: dict[str, Any],
        confirmed: bool = False,
    ) -> ExecutionResult:
        # ---- Browser Automation ----
        if action_type == ActionType.OPEN_WEBSITE:
            return await self.browser.open_website(params["url"], params["domain"])
        if action_type == ActionType.FOCUS_SEARCH:
            return await self.browser.focus_search(params.get("hint"))
        if action_type == ActionType.CLICK_ELEMENT:
            return await self.browser.click_element(params["target"], params.get("role"))
        if action_type == ActionType.TYPE_TEXT:
            return await self.browser.type_text(
                params["text"],
                submit=params.get("submit", False),
                clear_first=params.get("clear_first", True),
            )
        if action_type == ActionType.SUBMIT_SEARCH:
            return await self.browser.submit_search(
                query=params.get("query"),
                url=params.get("url"),
                domain=params.get("domain"),
            )
        if action_type == ActionType.SCROLL_PAGE:
            return await self.browser.scroll_page(params["direction"], params["amount"])
        if action_type == ActionType.OPEN_RESULT:
            return await self.browser.open_result(params["index"], params.get("hint"))
        if action_type == ActionType.SWITCH_TAB:
            return await self.browser.switch_tab(
                index=params.get("index"),
                direction=params.get("direction"),
                query=params.get("query"),
            )
        if action_type == ActionType.CLOSE_TAB:
            return await self.browser.close_tab(params.get("index"))
        if action_type == ActionType.NAVIGATE_HISTORY:
            return await self.browser.navigate_history(params["direction"])
        if action_type == ActionType.READ_PAGE_CONTENT:
            return await self.browser.read_page_content(params["max_chars"])
        if action_type == ActionType.LIST_TABS:
            return await self.browser.list_tabs()

        # ---- Verified Browser Video Playback ----
        if action_type == ActionType.VIDEO_SEARCH_AND_RANK:
            return await self.browser.video_search_and_rank(
                query=params["query"],
                url=params["url"],
                domain=params["domain"],
                auto_play=params.get("auto_play", False),
            )
        if action_type == ActionType.VIDEO_SELECT_AND_PLAY:
            return await self.browser.video_select_and_play(
                index=params["index"],
                title_hint=params.get("title_hint"),
            )
        if action_type == ActionType.VIDEO_CONTROL:
            return await self.browser.video_control(
                command=params["command"],
                seconds=params.get("seconds", 10),
                volume=params.get("volume", 50),
            )
        if action_type == ActionType.VIDEO_VERIFY_PLAYBACK:
            return await self.browser.verify_video_playback()

        # ---- Windows Application Discovery & Window Management ----
        if action_type == ActionType.LIST_INSTALLED_APPS:
            return await self.windows.list_installed_apps(params.get("query"))
        if action_type in {ActionType.LAUNCH_APP, ActionType.OPEN_APP}:
            return await self.windows.launch_app(params["app_name"])
        if action_type == ActionType.LIST_OPEN_WINDOWS:
            return await self.windows.list_open_windows()
        if action_type == ActionType.GET_ACTIVE_WINDOW:
            return await self.windows.get_active_window()
        if action_type == ActionType.FOCUS_WINDOW:
            return await self.windows.focus_window(
                title=params.get("title"),
                handle=params.get("handle"),
            )
        if action_type == ActionType.MINIMIZE_WINDOW:
            return await self.windows.control_window("minimize", params.get("title"), params.get("handle"))
        if action_type == ActionType.MAXIMIZE_WINDOW:
            return await self.windows.control_window("maximize", params.get("title"), params.get("handle"))
        if action_type == ActionType.RESTORE_WINDOW:
            return await self.windows.control_window("restore", params.get("title"), params.get("handle"))
        if action_type == ActionType.CLOSE_WINDOW:
            return await self.windows.control_window("close", params.get("title"), params.get("handle"))
        if action_type == ActionType.GET_WINDOW_STATE:
            return await self.windows.get_window_state(params.get("title"), params.get("handle"))
        if action_type == ActionType.DESKTOP_SHORTCUT:
            return await self.desktop.desktop_shortcut(params["shortcut"])

        # ---- WhatsApp Desktop & Web Workflows ----
        if action_type == ActionType.WHATSAPP_OPEN:
            requested = params.get("mode", "auto")
            if requested == "web":
                res = await self.whatsapp.open_whatsapp("web")
                if res.ok:
                    self.context_store.whatsapp_state["mode"] = "web"
                return res
            if requested == "desktop":
                return await self.whatsapp_desktop.open_desktop_app()
            # "auto": prefer installed Desktop app; NEVER silently open website instead!
            if self.whatsapp_desktop.is_installed():
                return await self.whatsapp_desktop.open_desktop_app()
            return ExecutionResult(
                command_id="",
                action="whatsapp_open",
                target="WhatsApp Desktop",
                ok=False,
                verified=False,
                error_code="APP_NOT_INSTALLED",
                message=(
                    "WhatsApp Desktop is not installed on this PC. "
                    "Would you like me to open WhatsApp Web in your browser instead?"
                ),
                data={"desktop_installed": False, "can_open_web_if_requested": True},
                context=self.context_store.snapshot(),
            )

        if action_type == ActionType.WHATSAPP_SEARCH_CONTACTS:
            route = self._resolve_whatsapp_route(params.get("mode", "auto"))
            if route == "web":
                return await self.whatsapp.open_chat(params["contact"])
            return await self.whatsapp_desktop.search_contacts(params["contact"])

        if action_type == ActionType.WHATSAPP_OPEN_CHAT:
            route = self._resolve_whatsapp_route(params.get("mode", "auto"))
            if route == "web":
                return await self.whatsapp.open_chat(params["contact"])
            return await self.whatsapp_desktop.open_chat(
                params["contact"],
                selection_index=params.get("selection_index"),
            )

        if action_type == ActionType.WHATSAPP_READ_MESSAGES:
            route = self._resolve_whatsapp_route(params.get("mode", "auto"))
            if route == "web":
                return await self.whatsapp.read_messages(params["limit"])
            return await self.whatsapp_desktop.read_messages(params["limit"])

        if action_type == ActionType.WHATSAPP_PREPARE_MESSAGE:
            route = self._resolve_whatsapp_route(params.get("mode", "auto"))
            if route == "web":
                return await self.whatsapp.prepare_message(params["contact"], params["message"])
            return await self.whatsapp_desktop.prepare_message(params["contact"], params["message"])

        if action_type == ActionType.WHATSAPP_CONFIRM_SEND:
            pending = self.context_store.pending_confirmation
            if pending and pending.payload.get("mode") == "desktop":
                return await self.whatsapp_desktop.confirm_send(
                    confirmation_id=params.get("confirmation_id"),
                    explicitly_confirmed=confirmed,
                )
            if self.context_store.whatsapp_state.get("mode") == "desktop" and pending is None:
                return await self.whatsapp_desktop.confirm_send(
                    confirmation_id=params.get("confirmation_id"),
                    explicitly_confirmed=confirmed,
                )
            return await self.whatsapp.confirm_send(
                confirmation_id=params.get("confirmation_id"),
                explicitly_confirmed=confirmed,
            )

        if action_type == ActionType.WHATSAPP_CANCEL_DRAFT:
            return await self.whatsapp_desktop.cancel_draft(clear_composer=params.get("clear_composer", False))

        if action_type == ActionType.WHATSAPP_PREPARE_CALL:
            return await self.whatsapp_desktop.prepare_call(params["contact"], params["call_type"])

        if action_type == ActionType.WHATSAPP_CONFIRM_CALL:
            return await self.whatsapp_desktop.confirm_call(
                confirmation_id=params.get("confirmation_id"),
                explicitly_confirmed=confirmed,
            )

        if action_type == ActionType.WHATSAPP_CALL_CONTROL:
            return await self.whatsapp_desktop.control_call(params["command"])

        # ---- Notepad & Document Writing ----
        if action_type == ActionType.NOTEPAD_OPEN:
            return await self.notepad.open_notepad()
        if action_type == ActionType.NOTEPAD_NEW_DOCUMENT:
            return await self.notepad.new_document()
        if action_type == ActionType.NOTEPAD_WRITE_TEXT:
            return await self.notepad.write_text(
                text=params["text"],
                mode=params["mode"],
                new_document=params.get("new_document", False),
            )
        if action_type == ActionType.NOTEPAD_SWITCH_TAB:
            return await self.notepad.switch_tab(params.get("index"), params.get("title"))
        if action_type == ActionType.NOTEPAD_CLOSE_TAB:
            return await self.notepad.close_tab(
                index=params.get("index"),
                discard_unsaved=params.get("discard_unsaved", False),
                confirmed=confirmed,
            )
        if action_type == ActionType.NOTEPAD_GET_STATE:
            return await self.notepad.get_state()
        if action_type in {ActionType.NOTEPAD_SAVE, ActionType.NOTEPAD_SAVE_AS}:
            return await self.notepad.save_document(
                filename=params["filename"],
                folder=params.get("folder", "Desktop"),
                confirmed=confirmed,
            )
        if action_type == ActionType.NOTEPAD_OPEN_FILE:
            return await self.notepad.open_saved_file(params["path"], params.get("folder"))

        # ---- Cross-Application Clipboard, Antigravity & Scoped Terminal ----
        if action_type == ActionType.CLIPBOARD_TRANSFER:
            return await self.windows.transfer_clipboard_to_target(
                target_app=params["target_app"],
                text=params.get("text"),
                source_app=params.get("source_app"),
                preview_only=params.get("preview_only", False),
            )
        if action_type == ActionType.OPEN_ANTIGRAVITY_CLI:
            return await self.windows.open_antigravity_cli(params.get("working_dir"))
        if action_type == ActionType.OPEN_PROJECT_TERMINAL:
            return await self._open_project_terminal(params["working_dir"])
        if action_type == ActionType.RUN_SCOPED_COMMAND:
            return await self._run_scoped_command(
                command_key=params["command_key"],
                working_dir=params["working_dir"],
                confirmed=confirmed,
            )

        # ---- Scoped Desktop File Manager ----
        if action_type == ActionType.FILE_LIST:
            return await self.files.list_files(params.get("folder", "Desktop"))
        if action_type == ActionType.FILE_READ:
            return await self.files.read_file(
                params["path"],
                folder=params.get("folder"),
                max_chars=params.get("max_chars", 4000),
            )
        if action_type == ActionType.FILE_SEARCH:
            return await self.files.search_files(params["query"], params.get("folder", "Documents"))
        if action_type == ActionType.FILE_CREATE:
            return await self.files.create_file(
                filename=params["filename"],
                content=params.get("content", ""),
                folder=params.get("folder", "Documents"),
                confirmed=confirmed,
            )
        if action_type == ActionType.FILE_COPY:
            return await self.files.copy_or_move(
                params["source"], params["destination"], move=False, confirmed=confirmed
            )
        if action_type == ActionType.FILE_MOVE:
            return await self.files.copy_or_move(
                params["source"], params["destination"], move=True, confirmed=confirmed
            )
        if action_type == ActionType.FILE_DELETE:
            return await self.files.delete_file(
                params["path"], folder=params.get("folder"), confirmed=confirmed
            )
        if action_type == ActionType.FILE_DOWNLOAD:
            return await self.files.download_file(
                url=params["url"],
                filename=params.get("filename"),
                folder=params.get("folder"),
                confirmed=confirmed,
            )

        # ---- Experimental Call Assistant Mode ----
        if action_type == ActionType.CALL_ASSISTANT_STATUS:
            return self.call_assistant.status()
        if action_type == ActionType.CALL_ASSISTANT_LIST_DEVICES:
            return self.call_assistant.list_devices()
        if action_type == ActionType.CALL_ASSISTANT_CONFIGURE:
            return self.call_assistant.configure(
                input_device=params.get("input_device"),
                output_device=params.get("output_device"),
                virtual_mic_device=params.get("virtual_mic_device"),
                echo_cancellation=params.get("echo_cancellation"),
                vad_enabled=params.get("vad_enabled"),
            )
        if action_type == ActionType.CALL_ASSISTANT_TEST_ROUTING:
            return self.call_assistant.test_routing()
        if action_type == ActionType.CALL_ASSISTANT_ENABLE:
            return self.call_assistant.enable()
        if action_type == ActionType.CALL_ASSISTANT_DISABLE:
            return self.call_assistant.disable()
        if action_type == ActionType.CALL_ASSISTANT_CONSENT:
            return self.call_assistant.record_consent(
                consented=params["consented"],
                participant_response=params.get("participant_response"),
            )

        return ExecutionResult(
            command_id="",
            action=action_type.value,
            ok=False,
            verified=False,
            error_code="UNSUPPORTED_ACTION",
            message=f"Unsupported action '{action_type.value}'.",
        )

    async def confirm_pending(self, approve: bool, confirmation_id: str | None = None) -> ExecutionResult:
        pending = self.context_store.pending_confirmation
        if not approve:
            self.context_store.clear_pending_confirmation()
            return ExecutionResult(
                command_id="",
                action="cancel_confirmation",
                target="confirmation",
                ok=True,
                verified=True,
                message="Cancelled pending action.",
                context=self.context_store.snapshot(),
            )

        if not pending or pending.consumed:
            return ExecutionResult(
                command_id="",
                action="confirm_pending",
                target="confirmation",
                ok=False,
                verified=False,
                error_code="NO_PENDING_CONFIRMATION",
                message="There is no pending action waiting for confirmation.",
                context=self.context_store.snapshot(),
            )

        if confirmation_id and pending.confirmation_id != confirmation_id:
            return ExecutionResult(
                command_id="",
                action="confirm_pending",
                target="confirmation",
                ok=False,
                verified=False,
                error_code="CONFIRMATION_MISMATCH",
                message="Confirmation ID does not match the active pending action.",
                context=self.context_store.snapshot(),
            )

        action_name = pending.action
        payload = dict(pending.payload or {})
        if action_name in {"whatsapp_confirm_send", "whatsapp_confirm_call"}:
            payload = {"confirmation_id": pending.confirmation_id}

        return await self.execute(
            action=action_name,
            params=payload,
            confirmed=True,
        )

    async def shutdown(self) -> None:
        if self.call_assistant.state.enabled:
            self.call_assistant.disable()
        await self.browser.shutdown()
