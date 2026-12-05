"""Live execution context store for continuous voice-controlled workflows."""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Any


@dataclass
class TabSnapshot:
    tab_id: str
    index: int
    title: str
    url: str
    domain: str
    is_active: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "tab_id": self.tab_id,
            "index": self.index,
            "title": self.title,
            "url": self.url,
            "domain": self.domain,
            "is_active": self.is_active,
        }


@dataclass
class ActionRecord:
    command_id: str
    action: str
    params: dict[str, Any]
    ok: bool
    verified: bool
    message: str
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {
            "command_id": self.command_id,
            "action": self.action,
            "params": self.params,
            "ok": self.ok,
            "verified": self.verified,
            "message": self.message,
            "timestamp": self.timestamp,
        }


@dataclass
class PendingConfirmation:
    confirmation_id: str
    action: str
    recipient: str
    message: str
    summary: str
    created_at: float = field(default_factory=time.time)
    consumed: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "confirmation_id": self.confirmation_id,
            "action": self.action,
            "recipient": self.recipient,
            "message": self.message,
            "summary": self.summary,
            "created_at": self.created_at,
            "consumed": self.consumed,
        }


class ExecutionContextStore:
    """Maintains persistent browser/desktop context across sequential voice commands."""

    def __init__(self, max_recent_actions: int = 12) -> None:
        self.active_app: str = "none"
        self.active_tab_id: str | None = None
        self.active_tab_index: int | None = None
        self.current_url: str = ""
        self.current_title: str = ""
        self.current_domain: str = ""
        self.open_tabs: list[TabSnapshot] = []
        self.last_search_query: str = ""
        self.focused_element_role: str = ""
        self.pending_user_intent: str = ""
        self.pending_confirmation: PendingConfirmation | None = None
        self.recent_actions: list[ActionRecord] = []
        self._max_recent = max_recent_actions

    def update_browser_tabs(self, tabs: list[TabSnapshot]) -> None:
        self.open_tabs = tabs
        active = next((t for t in tabs if t.is_active), None)
        if active:
            self.active_app = "browser"
            self.active_tab_id = active.tab_id
            self.active_tab_index = active.index
            self.current_url = active.url
            self.current_title = active.title
            self.current_domain = active.domain
        else:
            self.active_tab_id = None
            self.active_tab_index = None
            self.current_url = ""
            self.current_title = ""
            self.current_domain = ""

    def record_action(
        self,
        command_id: str,
        action: str,
        params: dict[str, Any],
        ok: bool,
        verified: bool,
        message: str,
    ) -> None:
        self.recent_actions.append(
            ActionRecord(
                command_id=command_id,
                action=action,
                params=params,
                ok=ok,
                verified=verified,
                message=message,
            )
        )
        if len(self.recent_actions) > self._max_recent:
            self.recent_actions = self.recent_actions[-self._max_recent :]

    def create_pending_confirmation(
        self,
        action: str,
        recipient: str,
        message: str,
        summary: str,
    ) -> PendingConfirmation:
        conf = PendingConfirmation(
            confirmation_id=f"conf_{uuid.uuid4().hex[:10]}",
            action=action,
            recipient=recipient,
            message=message,
            summary=summary,
        )
        self.pending_confirmation = conf
        self.pending_user_intent = f"awaiting_confirmation:{action}"
        return conf

    def clear_pending_confirmation(self) -> None:
        self.pending_confirmation = None
        if self.pending_user_intent.startswith("awaiting_confirmation:"):
            self.pending_user_intent = ""

    def snapshot(self) -> dict[str, Any]:
        return {
            "active_app": self.active_app,
            "active_tab_id": self.active_tab_id,
            "active_tab_index": self.active_tab_index,
            "current_url": self.current_url,
            "current_title": self.current_title,
            "current_domain": self.current_domain,
            "open_tabs": [t.to_dict() for t in self.open_tabs],
            "last_search_query": self.last_search_query,
            "focused_element_role": self.focused_element_role,
            "pending_user_intent": self.pending_user_intent,
            "pending_confirmation": (
                self.pending_confirmation.to_dict()
                if self.pending_confirmation and not self.pending_confirmation.consumed
                else None
            ),
            "recent_actions": [r.to_dict() for r in self.recent_actions[-6:]],
        }

    def to_prompt_summary(self) -> str:
        """Compact summary injected into Gemini system context so follow-up commands stay seamless."""
        if not self.open_tabs and self.active_app == "none":
            return "No active browser tab or desktop window controlled yet."

        lines = [
            f"Active app: {self.active_app}",
        ]
        if self.current_url:
            lines.append(
                f"Active tab (#{self.active_tab_index}): {self.current_title or 'Untitled'} — {self.current_url}"
            )
        if self.open_tabs:
            tab_list = ", ".join(
                f"[{t.index}{'*' if t.is_active else ''}] {t.domain or t.title or 'blank'}"
                for t in self.open_tabs
            )
            lines.append(f"Open tabs ({len(self.open_tabs)}): {tab_list}")
        if self.last_search_query:
            lines.append(f"Last search query: {self.last_search_query}")
        if self.pending_confirmation and not self.pending_confirmation.consumed:
            lines.append(
                f"Pending user confirmation ({self.pending_confirmation.confirmation_id}): "
                f"{self.pending_confirmation.summary}"
            )
        if self.recent_actions:
            last = self.recent_actions[-1]
            lines.append(f"Last action: {last.action} -> {'OK' if last.ok else 'FAILED'} ({last.message})")
        return "\n".join(lines)
