"""Unified AIRA Automation Engine connecting validation, deduplicated queue, browser, WhatsApp, and desktop."""

from __future__ import annotations

from typing import Any

from automation.browser_controller import PlaywrightBrowserController
from automation.command_queue import CommandExecutionQueue, ExecutionResult
from automation.config import AutomationConfig, load_config
from automation.context_store import ExecutionContextStore
from automation.desktop_controller import DesktopController
from automation.validator import ActionType, ValidationError, validate_action_request
from automation.whatsapp_controller import WhatsAppController


# Actions where repeating the same command immediately is genuinely intentional (e.g. scrolling twice)
SEMANTIC_REPEAT_ALLOWED: set[ActionType] = {
    ActionType.SCROLL_PAGE,
    ActionType.NAVIGATE_HISTORY,
    ActionType.SWITCH_TAB,
    ActionType.LIST_TABS,
    ActionType.READ_PAGE_CONTENT,
}


class AutomationEngine:
    def __init__(
        self,
        config: AutomationConfig | None = None,
        browser_controller: Any | None = None,
        desktop_controller: DesktopController | None = None,
    ) -> None:
        self.config = config or load_config()
        self.context_store = ExecutionContextStore()
        self.queue = CommandExecutionQueue(dedup_window_seconds=self.config.dedup_window_seconds)
        self.browser = browser_controller or PlaywrightBrowserController(
            self.config, self.context_store, self.queue
        )
        self.desktop = desktop_controller or DesktopController(self.context_store)
        self.whatsapp = WhatsAppController(
            self.browser, self.desktop, self.context_store, self.queue
        )

    def health(self) -> dict[str, Any]:
        return {
            "status": "ok",
            "service": "aira-desktop-automation",
            "playwright_available": self.browser.is_available,
            "browser_running": self.browser.is_running,
            "busy": self.queue.is_busy,
            "active_command_id": self.queue.active_command_id,
            "desktop": self.desktop.capabilities(),
            "active_tabs": len(self.context_store.open_tabs),
        }

    def get_context(self) -> dict[str, Any]:
        snap = self.context_store.snapshot()
        snap["prompt_summary"] = self.context_store.to_prompt_summary()
        return snap

    def interrupt(self) -> dict[str, Any]:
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
            return ExecutionResult(
                command_id=command_id or "",
                action=action,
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

    async def _dispatch(
        self,
        action_type: ActionType,
        params: dict[str, Any],
        confirmed: bool = False,
    ) -> ExecutionResult:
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

        # WhatsApp Actions
        if action_type == ActionType.WHATSAPP_OPEN:
            return await self.whatsapp.open_whatsapp(params["mode"])
        if action_type == ActionType.WHATSAPP_OPEN_CHAT:
            return await self.whatsapp.open_chat(params["contact"])
        if action_type == ActionType.WHATSAPP_READ_MESSAGES:
            return await self.whatsapp.read_messages(params["limit"])
        if action_type == ActionType.WHATSAPP_PREPARE_MESSAGE:
            return await self.whatsapp.prepare_message(params["contact"], params["message"])
        if action_type == ActionType.WHATSAPP_CONFIRM_SEND:
            return await self.whatsapp.confirm_send(
                confirmation_id=params.get("confirmation_id"),
                explicitly_confirmed=confirmed,
            )

        # Windows Desktop Actions
        if action_type == ActionType.OPEN_APP:
            return await self.desktop.open_app(params["app_name"])
        if action_type == ActionType.FOCUS_WINDOW:
            return await self.desktop.focus_window(params["title"])
        if action_type == ActionType.DESKTOP_SHORTCUT:
            return await self.desktop.desktop_shortcut(params["shortcut"])

        return ExecutionResult(
            command_id="",
            action=action_type.value,
            ok=False,
            verified=False,
            error_code="UNSUPPORTED_ACTION",
            message=f"Unsupported action '{action_type.value}'.",
        )

    async def confirm_pending(self, approve: bool, confirmation_id: str | None = None) -> ExecutionResult:
        if not approve:
            self.context_store.clear_pending_confirmation()
            return ExecutionResult(
                command_id="",
                action="cancel_confirmation",
                ok=True,
                verified=True,
                message="Cancelled pending action.",
                context=self.context_store.snapshot(),
            )
        return await self.execute(
            action=ActionType.WHATSAPP_CONFIRM_SEND.value,
            params={"confirmation_id": confirmation_id} if confirmation_id else {},
            confirmed=True,
        )

    async def shutdown(self) -> None:
        await self.browser.shutdown()
