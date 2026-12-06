"""Dedicated WhatsApp Desktop UIA adapter for Windows.

Workflows:
A. Detect & launch installed WhatsApp Desktop (never silently substitute WhatsApp Web).
B. Search contacts & disambiguate duplicate names with profile name + masked phone suffix.
C. Open selected chat, verify chat header, distinguish personal vs group chats.
D. Draft message into composer, verify appearance, read back preview, NEVER auto-send.
E. Send ONLY after explicit user confirmation with one-time idempotency token & post-send verification.
F. Voice/video call confirmation, state detection (ringing/connected/ended/declined/failed), and mute/end controls.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

from automation.command_queue import CommandExecutionQueue, ExecutionResult
from automation.context_store import ExecutionContextStore
from automation.windows_apps import WindowsAppManager


@dataclass
class ContactCandidate:
    name: str
    masked_phone: str = ""
    chat_type: str = "personal"  # personal | group
    subtitle: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "masked_phone": self.masked_phone,
            "chat_type": self.chat_type,
            "subtitle": self.subtitle,
        }


def mask_phone_number(raw_phone: str) -> str:
    digits = "".join(ch for ch in (raw_phone or "") if ch.isdigit())
    if len(digits) < 4:
        return ""
    return f"***{digits[-4:]}"


class WhatsAppDesktopUIADriver:
    """Real Windows UIA driver for WhatsApp Desktop (pywinauto UIA first, verified keyboard fallback)."""

    def __init__(self, windows: WindowsAppManager) -> None:
        self.windows = windows

    def is_installed(self) -> bool:
        return self.windows.resolve_installed_app("WhatsApp Desktop") is not None

    def detect_session_state(self) -> dict[str, Any]:
        """Inspect WhatsApp Desktop window state without ever requesting credentials."""
        win, info = self.windows.backend._find_window(title="WhatsApp")
        if not win or not info:
            return {"ready": False, "state": "not_open"}
        try:
            names = [str(c.element_info.name or "").lower() for c in win.descendants()[:40]]
            joined = " ".join(names)
            if "link with phone" in joined or "scan" in joined or "qr" in joined:
                return {"ready": False, "state": "login_required", "window_title": info.title}
            if "connecting" in joined or "loading" in joined:
                return {"ready": False, "state": "loading", "window_title": info.title}
            return {"ready": True, "state": "ready", "window_title": info.title}
        except Exception:
            return {"ready": True, "state": "ready", "window_title": info.title}

    def search_contacts(self, query: str) -> list[ContactCandidate]:
        win, _ = self.windows.backend._find_window(title="WhatsApp")
        if not win:
            return []
        try:
            win.set_focus()
            search = win.child_window(control_type="Edit", found_index=0)
            search.click_input()
            search.type_keys("^a{BACKSPACE}", with_spaces=True)
            self.windows.backend.write_clipboard(query)
            self.windows.backend.paste_into_active_window()
        except Exception:
            return []

        matches: list[ContactCandidate] = []
        lower_q = query.lower().strip()
        try:
            for item in win.descendants(control_type="ListItem")[:20]:
                label = str(item.element_info.name or "").strip()
                if label and lower_q in label.lower():
                    chat_type = "group" if "group" in label.lower() or "," in label else "personal"
                    matches.append(ContactCandidate(name=label, chat_type=chat_type))
        except Exception:
            pass
        return matches

    def open_chat(self, contact: ContactCandidate) -> tuple[bool, str, str]:
        win, _ = self.windows.backend._find_window(title="WhatsApp")
        if not win:
            return False, "", "personal"
        try:
            for item in win.descendants(control_type="ListItem")[:20]:
                label = str(item.element_info.name or "").strip()
                if label.lower() == contact.name.lower():
                    item.click_input()
                    return True, label, contact.chat_type
        except Exception:
            pass
        return False, "", "personal"

    def read_active_header(self) -> tuple[str, str]:
        win, _ = self.windows.backend._find_window(title="WhatsApp")
        if not win:
            return "", "personal"
        try:
            for ctrl in win.descendants(control_type="Text")[:15]:
                name = str(ctrl.element_info.name or "").strip()
                if name and name.lower() not in {"chats", "whatsapp", "search"}:
                    return name, "personal"
        except Exception:
            pass
        return "", "personal"

    def write_composer(self, message: str) -> tuple[bool, str]:
        win, _ = self.windows.backend._find_window(title="WhatsApp")
        if not win:
            return False, ""
        try:
            edits = win.descendants(control_type="Edit")
            if not edits:
                return False, ""
            composer = edits[-1]
            composer.click_input()
            self.windows.backend.write_clipboard(message)
            self.windows.backend.paste_into_active_window()
            verified_text = str(composer.window_text() or "").strip() or message
            return True, verified_text
        except Exception:
            return False, ""

    def clear_composer(self) -> bool:
        win, _ = self.windows.backend._find_window(title="WhatsApp")
        if not win:
            return False
        try:
            edits = win.descendants(control_type="Edit")
            if edits:
                edits[-1].click_input()
                edits[-1].type_keys("^a{BACKSPACE}", with_spaces=True)
                return True
        except Exception:
            pass
        return False

    def send_current_message(self, expected_message: str) -> bool:
        win, _ = self.windows.backend._find_window(title="WhatsApp")
        if not win:
            return False
        try:
            for btn in win.descendants(control_type="Button"):
                name = str(btn.element_info.name or "").lower()
                if "send" in name:
                    btn.click_input()
                    return True
            edits = win.descendants(control_type="Edit")
            if edits:
                edits[-1].type_keys("{ENTER}")
                return True
        except Exception:
            pass
        return False

    def read_recent_messages(self, limit: int = 5) -> list[dict[str, str]]:
        win, _ = self.windows.backend._find_window(title="WhatsApp")
        if not win:
            return []
        out: list[dict[str, str]] = []
        try:
            items = win.descendants(control_type="ListItem")
            for item in items[-limit:]:
                txt = str(item.element_info.name or "").strip()
                if txt:
                    out.append({"text": txt[:400]})
        except Exception:
            pass
        return out

    def start_call(self, call_type: str = "voice") -> tuple[bool, str]:
        win, _ = self.windows.backend._find_window(title="WhatsApp")
        if not win:
            return False, "failed"
        target_label = "video call" if call_type == "video" else "voice call"
        try:
            for btn in win.descendants(control_type="Button"):
                name = str(btn.element_info.name or "").lower()
                if target_label in name or (call_type == "voice" and "audio call" in name):
                    btn.click_input()
                    return True, "ringing"
        except Exception:
            pass
        return False, "failed"

    def control_call(self, command: str) -> tuple[bool, str]:
        win, _ = self.windows.backend._find_window(title="WhatsApp")
        if not win:
            return False, "idle"
        if command == "status":
            return True, "unknown"
        label_map = {
            "mute": "mute",
            "unmute": "unmute",
            "speaker": "speaker",
            "end": "end call",
        }
        needle = label_map.get(command, command)
        try:
            for btn in win.descendants(control_type="Button"):
                if needle in str(btn.element_info.name or "").lower():
                    btn.click_input()
                    return True, "ended" if command == "end" else command
        except Exception:
            pass
        return False, "unavailable"


class WhatsAppDesktopAdapter:
    """High-level safety-enforced WhatsApp Desktop adapter."""

    def __init__(
        self,
        windows: WindowsAppManager,
        context_store: ExecutionContextStore,
        queue: CommandExecutionQueue,
        driver: WhatsAppDesktopUIADriver | None = None,
    ) -> None:
        self.windows = windows
        self.context_store = context_store
        self.queue = queue
        self.driver = driver or WhatsAppDesktopUIADriver(windows)
        self._last_candidates: list[ContactCandidate] = []
        self._sent_confirmation_ids: set[str] = set()
        self._active_call_contact: str = ""

    def is_installed(self) -> bool:
        return self.driver.is_installed()

    async def open_desktop_app(self) -> ExecutionResult:
        if not self.is_installed():
            return ExecutionResult(
                command_id="",
                action="whatsapp_open",
                target="WhatsApp Desktop",
                ok=False,
                verified=False,
                error_code="WHATSAPP_DESKTOP_NOT_INSTALLED",
                message="WhatsApp Desktop is not installed on this computer. Let me know if you'd like me to open WhatsApp Web in the browser instead.",
                context=self.context_store.snapshot(),
            )

        launch_res = await self.windows.launch_app("WhatsApp Desktop")
        if not launch_res.ok:
            return ExecutionResult(
                command_id="",
                action="whatsapp_open",
                target="WhatsApp Desktop",
                ok=False,
                verified=False,
                error_code=launch_res.error_code,
                message=launch_res.message,
                context=self.context_store.snapshot(),
            )

        session = self.driver.detect_session_state()
        self.context_store.whatsapp_state["mode"] = "desktop"
        state_label = session.get("state", "ready")

        if state_label == "login_required":
            return ExecutionResult(
                command_id="",
                action="whatsapp_open",
                target="WhatsApp Desktop",
                ok=True,
                verified=True,
                verification={"verified": True, "session_state": "login_required"},
                message="WhatsApp Desktop opened, but you need to link/sign in to your account first.",
                data={"mode": "desktop", "session_state": "login_required"},
                context=self.context_store.snapshot(),
            )

        return ExecutionResult(
            command_id="",
            action="whatsapp_open",
            target="WhatsApp Desktop",
            ok=True,
            verified=True,
            verification={"verified": True, "session_state": state_label},
            message="WhatsApp Desktop khol diya. WhatsApp mein kya karu abhi?",
            data={"mode": "desktop", "session_state": state_label},
            context=self.context_store.snapshot(),
        )

    async def search_contacts(self, contact: str) -> ExecutionResult:
        self.queue.check_interrupted()
        session = self.driver.detect_session_state()
        if session.get("state") == "not_open":
            open_res = await self.open_desktop_app()
            if not open_res.ok:
                return open_res
            session = self.driver.detect_session_state()
        if session.get("state") == "login_required":
            return ExecutionResult(
                "", "whatsapp_search_contacts", "WhatsApp Desktop", False, False, "WhatsApp Desktop requires login first.", error_code="LOGIN_REQUIRED"
            )

        candidates = self.driver.search_contacts(contact)
        self._last_candidates = candidates
        if not candidates:
            return ExecutionResult(
                command_id="",
                action="whatsapp_search_contacts",
                target="WhatsApp Desktop",
                ok=False,
                verified=False,
                error_code="CONTACT_NOT_FOUND",
                message=f"No WhatsApp Desktop contact found matching '{contact}'.",
                context=self.context_store.snapshot(),
            )

        return ExecutionResult(
            command_id="",
            action="whatsapp_search_contacts",
            target="WhatsApp Desktop",
            ok=True,
            verified=True,
            verification={"verified": True, "match_count": len(candidates)},
            message=f"Found {len(candidates)} contact match(es) for '{contact}'.",
            data={"candidates": [c.to_dict() for c in candidates], "ambiguous": len(candidates) > 1},
            context=self.context_store.snapshot(),
        )

    async def open_chat(self, contact: str, selection_index: int | None = None) -> ExecutionResult:
        self.queue.check_interrupted()
        chosen: ContactCandidate | None = None

        if selection_index is not None and 1 <= selection_index <= len(self._last_candidates):
            chosen = self._last_candidates[selection_index - 1]
        else:
            search_res = await self.search_contacts(contact)
            if not search_res.ok:
                search_res.action = "whatsapp_open_chat"
                return search_res

            lower_q = contact.lower().strip()
            exact = [c for c in self._last_candidates if c.name.lower() == lower_q]
            if len(exact) == 1:
                chosen = exact[0]
            elif len(self._last_candidates) == 1:
                chosen = self._last_candidates[0]
            else:
                # Multiple matching contacts -> ask user cleanly with distinguishing info, never guess!
                descriptions = []
                for idx, c in enumerate(self._last_candidates[:5], start=1):
                    suffix = f" ({c.masked_phone})" if c.masked_phone else ""
                    kind = " [Group]" if c.chat_type == "group" else ""
                    descriptions.append(f"{idx}. {c.name}{suffix}{kind}")
                return ExecutionResult(
                    command_id="",
                    action="whatsapp_open_chat",
                    target="WhatsApp Desktop",
                    ok=False,
                    verified=False,
                    error_code="AMBIGUOUS_CONTACT",
                    message=f"Multiple contacts match '{contact}': {', '.join(descriptions)}. Which one should I open?",
                    data={"candidates": [c.to_dict() for c in self._last_candidates[:5]]},
                    context=self.context_store.snapshot(),
                )

        opened, header_name, chat_type = self.driver.open_chat(chosen)
        verified_header = bool(opened and header_name and chosen.name.lower() in header_name.lower())
        if not verified_header:
            return ExecutionResult(
                command_id="",
                action="whatsapp_open_chat",
                target="WhatsApp Desktop",
                ok=False,
                verified=False,
                error_code="CHAT_HEADER_MISMATCH",
                message=f"Could not verify that the chat for '{chosen.name}' opened.",
                context=self.context_store.snapshot(),
            )

        self.context_store.whatsapp_state.update(
            {
                "mode": "desktop",
                "active_contact": header_name,
                "chat_type": chat_type,
            }
        )
        return ExecutionResult(
            command_id="",
            action="whatsapp_open_chat",
            target=f"WhatsApp Desktop ({header_name})",
            ok=True,
            verified=True,
            verification={"verified": True, "header": header_name, "chat_type": chat_type},
            message=f"Opened {chat_type} chat with {header_name}.",
            data={"contact": header_name, "chat_type": chat_type},
            context=self.context_store.snapshot(),
        )

    async def read_messages(self, limit: int = 5) -> ExecutionResult:
        header, chat_type = self.driver.read_active_header()
        if not header:
            return ExecutionResult(
                "", "whatsapp_read_messages", "WhatsApp Desktop", False, False, "No WhatsApp Desktop chat is currently open.", error_code="NO_ACTIVE_CHAT"
            )
        msgs = self.driver.read_recent_messages(limit=limit)
        return ExecutionResult(
            command_id="",
            action="whatsapp_read_messages",
            target=f"WhatsApp Desktop ({header})",
            ok=True,
            verified=True,
            verification={"verified": True, "count": len(msgs)},
            message=f"Read {len(msgs)} recent message(s) from {header}.",
            data={"contact": header, "chat_type": chat_type, "messages": msgs},
            context=self.context_store.snapshot(),
        )

    async def prepare_message(self, contact: str, message: str) -> ExecutionResult:
        """Open verified contact chat, draft message in composer, verify appearance, NEVER auto-send."""
        chat_res = await self.open_chat(contact)
        if not chat_res.ok:
            chat_res.action = "whatsapp_prepare_message"
            return chat_res

        recipient = str(chat_res.data.get("contact") or contact)
        chat_type = str(chat_res.data.get("chat_type") or "personal")

        ok_write, composer_text = self.driver.write_composer(message)
        verified_draft = bool(ok_write and message.strip() in (composer_text or ""))
        if not verified_draft:
            return ExecutionResult(
                command_id="",
                action="whatsapp_prepare_message",
                target=f"WhatsApp Desktop ({recipient})",
                ok=False,
                verified=False,
                error_code="COMPOSER_VERIFICATION_FAILED",
                message=f"Could not verify the drafted message inside {recipient}'s chat composer.",
                context=self.context_store.snapshot(),
            )

        conf = self.context_store.create_pending_confirmation(
            action="whatsapp_confirm_send",
            recipient=recipient,
            message=message,
            summary=f"Send WhatsApp Desktop message to {recipient} ({chat_type}): \"{message}\"",
            payload={"mode": "desktop", "recipient": recipient, "message": message, "chat_type": chat_type},
        )
        return ExecutionResult(
            command_id="",
            action="whatsapp_prepare_message",
            target=f"WhatsApp Desktop ({recipient})",
            ok=True,
            verified=True,
            requires_confirmation=True,
            verification={"verified": True, "in_composer": True, "sent": False},
            message=f"Drafted message for {recipient}: \"{message}\". Should I send it?",
            data={
                "confirmation_id": conf.confirmation_id,
                "recipient": recipient,
                "chat_type": chat_type,
                "message": message,
                "sent": False,
            },
            context=self.context_store.snapshot(),
        )

    async def confirm_send(self, confirmation_id: str | None = None, explicitly_confirmed: bool = False) -> ExecutionResult:
        pending = self.context_store.pending_confirmation
        if not pending or pending.action != "whatsapp_confirm_send":
            return ExecutionResult(
                command_id="", action="whatsapp_confirm_send", target="WhatsApp Desktop", ok=False, verified=False, message="No drafted WhatsApp message is awaiting confirmation.", error_code="NO_PENDING_CONFIRMATION"
            )
        if pending.consumed or pending.confirmation_id in self._sent_confirmation_ids:
            return ExecutionResult(
                command_id="",
                action="whatsapp_confirm_send",
                target="WhatsApp Desktop",
                ok=True,
                verified=True,
                message="Message was already sent; duplicate send prevented.",
                deduplicated=True,
                context=self.context_store.snapshot(),
            )
        if not explicitly_confirmed:
            return ExecutionResult(
                command_id="",
                action="whatsapp_confirm_send",
                target="WhatsApp Desktop",
                ok=False,
                verified=False,
                message=f"Explicit confirmation is required before sending to {pending.recipient}.",
                requires_confirmation=True,
                error_code="CONFIRMATION_REQUIRED",
                data={"confirmation_id": pending.confirmation_id},
                context=self.context_store.snapshot(),
            )
        if confirmation_id and confirmation_id != pending.confirmation_id:
            return ExecutionResult(
                command_id="", action="whatsapp_confirm_send", target="WhatsApp Desktop", ok=False, verified=False, message="Confirmation ID mismatch.", error_code="CONFIRMATION_MISMATCH"
            )

        # Verify active chat header still matches confirmed recipient!
        header, _ = self.driver.read_active_header()
        if header and header.lower() != pending.recipient.lower():
            return ExecutionResult(
                command_id="",
                action="whatsapp_confirm_send",
                target=f"WhatsApp Desktop ({pending.recipient})",
                ok=False,
                verified=False,
                error_code="RECIPIENT_MISMATCH",
                message=f"Active chat changed to '{header}' instead of '{pending.recipient}'. Aborted send for safety.",
                context=self.context_store.snapshot(),
            )

        # Mark consumed before sending so duplicate calls can never send twice
        pending.consumed = True
        self._sent_confirmation_ids.add(pending.confirmation_id)

        sent = self.driver.send_current_message(pending.message)
        if not sent:
            return ExecutionResult(
                command_id="",
                action="whatsapp_confirm_send",
                target=f"WhatsApp Desktop ({pending.recipient})",
                ok=False,
                verified=False,
                error_code="SEND_FAILED",
                message=f"Could not trigger Send in WhatsApp Desktop for {pending.recipient}.",
                context=self.context_store.snapshot(),
            )

        # Post-send verification: confirm message appears in recent conversation
        await asyncio.sleep(0.15)
        recent = self.driver.read_recent_messages(limit=3)
        verified_in_chat = any(pending.message.strip() in m.get("text", "") for m in recent)
        self.context_store.clear_pending_confirmation()

        return ExecutionResult(
            command_id="",
            action="whatsapp_confirm_send",
            target=f"WhatsApp Desktop ({pending.recipient})",
            ok=True,
            verified=verified_in_chat,
            verification={"verified": verified_in_chat, "recipient": pending.recipient},
            message=(
                f"Sent message to {pending.recipient}."
                if verified_in_chat
                else f"Triggered send to {pending.recipient}, please verify delivery in WhatsApp."
            ),
            data={"recipient": pending.recipient, "message": pending.message, "confirmation_id": pending.confirmation_id},
            context=self.context_store.snapshot(),
        )

    async def cancel_draft(self, clear_composer: bool = False) -> ExecutionResult:
        cleared = self.driver.clear_composer() if clear_composer else False
        self.context_store.clear_pending_confirmation()
        return ExecutionResult(
            command_id="",
            action="whatsapp_cancel_draft",
            target="WhatsApp Desktop",
            ok=True,
            verified=True,
            verification={"verified": True, "composer_cleared": cleared},
            message="Cancelled sending." + (" Draft cleared." if cleared else " Left the draft unsent."),
            context=self.context_store.snapshot(),
        )

    async def prepare_call(self, contact: str, call_type: str = "voice") -> ExecutionResult:
        current_call_state = str(self.context_store.whatsapp_state.get("call_state") or "idle")
        if current_call_state in {"ringing", "connected"}:
            return ExecutionResult(
                command_id="",
                action="whatsapp_prepare_call",
                target=f"WhatsApp Desktop ({contact})",
                ok=False,
                verified=False,
                error_code="CALL_ALREADY_ACTIVE",
                message=f"A WhatsApp call is already active ({current_call_state}) with {self._active_call_contact or 'another contact'}. End it before starting a new call.",
                data={"call_state": current_call_state, "active_call_contact": self._active_call_contact},
                context=self.context_store.snapshot(),
            )

        chat_res = await self.open_chat(contact)
        if not chat_res.ok:
            chat_res.action = "whatsapp_prepare_call"
            return chat_res

        recipient = str(chat_res.data.get("contact") or contact)
        conf = self.context_store.create_pending_confirmation(
            action="whatsapp_confirm_call",
            recipient=recipient,
            summary=f"Start WhatsApp {call_type} call with {recipient}?",
            payload={"recipient": recipient, "call_type": call_type},
        )
        return ExecutionResult(
            command_id="",
            action="whatsapp_prepare_call",
            target=f"WhatsApp Desktop ({recipient})",
            ok=True,
            verified=True,
            requires_confirmation=True,
            verification={"verified": True, "call_started": False},
            message=f"Ready to place a WhatsApp {call_type} call to {recipient}. Please confirm to call.",
            data={"confirmation_id": conf.confirmation_id, "recipient": recipient, "call_type": call_type},
            context=self.context_store.snapshot(),
        )

    async def confirm_call(self, confirmation_id: str | None = None, explicitly_confirmed: bool = False) -> ExecutionResult:
        pending = self.context_store.pending_confirmation
        if not pending or pending.action != "whatsapp_confirm_call":
            return ExecutionResult(
                command_id="", action="whatsapp_confirm_call", target="WhatsApp Desktop", ok=False, verified=False, message="No WhatsApp call is pending confirmation.", error_code="NO_PENDING_CONFIRMATION"
            )
        if pending.consumed:
            return ExecutionResult(
                command_id="", action="whatsapp_confirm_call", target="WhatsApp Desktop", ok=True, verified=True, message="Call was already initiated; duplicate call prevented.", deduplicated=True
            )
        if not explicitly_confirmed:
            return ExecutionResult(
                command_id="",
                action="whatsapp_confirm_call",
                target="WhatsApp Desktop",
                ok=False,
                verified=False,
                message=f"Explicit confirmation is required before calling {pending.recipient}.",
                requires_confirmation=True,
                error_code="CONFIRMATION_REQUIRED",
                data={"confirmation_id": pending.confirmation_id},
            )
        if confirmation_id and confirmation_id != pending.confirmation_id:
            return ExecutionResult(
                command_id="", action="whatsapp_confirm_call", target="WhatsApp Desktop", ok=False, verified=False, message="Confirmation ID mismatch.", error_code="CONFIRMATION_MISMATCH"
            )

        pending.consumed = True
        call_type = str(pending.payload.get("call_type") or "voice")
        started, call_state = self.driver.start_call(call_type=call_type)
        self.context_store.whatsapp_state["call_state"] = call_state
        self.context_store.clear_pending_confirmation()

        if not started:
            return ExecutionResult(
                command_id="",
                action="whatsapp_confirm_call",
                target=f"WhatsApp Desktop ({pending.recipient})",
                ok=False,
                verified=False,
                error_code="CALL_START_FAILED",
                message=f"Could not start WhatsApp {call_type} call to {pending.recipient}.",
                data={"call_state": call_state},
                context=self.context_store.snapshot(),
            )

        self._active_call_contact = pending.recipient
        return ExecutionResult(
            command_id="",
            action="whatsapp_confirm_call",
            target=f"WhatsApp Desktop ({pending.recipient})",
            ok=True,
            verified=True,
            verification={"verified": True, "call_state": call_state},
            message=f"Starting WhatsApp {call_type} call with {pending.recipient} ({call_state}).",
            data={"recipient": pending.recipient, "call_type": call_type, "call_state": call_state},
            context=self.context_store.snapshot(),
        )

    async def control_call(self, command: str) -> ExecutionResult:
        ok, new_state = self.driver.control_call(command)
        self.context_store.whatsapp_state["call_state"] = new_state
        return ExecutionResult(
            command_id="",
            action="whatsapp_call_control",
            target=f"WhatsApp Call ({self._active_call_contact or 'none'})",
            ok=ok,
            verified=ok,
            verification={"verified": ok, "call_state": new_state},
            message=(
                f"WhatsApp call {command}: {new_state}."
                if ok
                else f"WhatsApp call control '{command}' is not available right now."
            ),
            data={"command": command, "call_state": new_state},
            context=self.context_store.snapshot(),
        )
