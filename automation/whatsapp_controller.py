"""Policy-respecting WhatsApp Web & Desktop automation controller.

- Never bypasses login, QR scan, 2FA, or CAPTCHA.
- Never guesses when multiple contacts match ambiguously.
- Always requires explicit user confirmation before sending a message.
- Prevents duplicate sends by consuming one-time confirmation IDs.
"""

from __future__ import annotations

import asyncio
from typing import Any

from automation.browser_controller import PlaywrightBrowserController
from automation.command_queue import CommandExecutionQueue, ExecutionResult
from automation.context_store import ExecutionContextStore
from automation.desktop_controller import DesktopController

WHATSAPP_WEB_URL = "https://web.whatsapp.com"
WHATSAPP_DOMAIN = "web.whatsapp.com"


class WhatsAppController:
    def __init__(
        self,
        browser: PlaywrightBrowserController,
        desktop: DesktopController,
        context_store: ExecutionContextStore,
        queue: CommandExecutionQueue,
    ) -> None:
        self.browser = browser
        self.desktop = desktop
        self.context_store = context_store
        self.queue = queue

    async def open_whatsapp(self, mode: str = "web") -> ExecutionResult:
        if mode == "desktop":
            return await self.desktop.open_app("whatsapp")

        res = await self.browser.open_website(WHATSAPP_WEB_URL, WHATSAPP_DOMAIN)
        if not res.ok:
            return res

        # Check honestly whether WhatsApp Web is awaiting QR login
        page = await self.browser.get_active_page()
        needs_login = await self._is_login_required(page)
        if needs_login:
            return ExecutionResult(
                command_id="",
                action="whatsapp_open",
                ok=True,
                verified=True,
                message="Opened WhatsApp Web. Please scan the QR code to sign in before messaging.",
                data={**res.data, "login_required": True},
                context=self.context_store.snapshot(),
            )

        return ExecutionResult(
            command_id="",
            action="whatsapp_open",
            ok=True,
            verified=True,
            message="WhatsApp Web is open and ready.",
            data={**res.data, "login_required": False},
            context=self.context_store.snapshot(),
        )

    async def _is_login_required(self, page: Any) -> bool:
        try:
            qr = page.locator('canvas[aria-label*="Scan" i], div[data-testid="qrcode"]').first
            return await qr.is_visible(timeout=1200)
        except Exception:
            return False

    async def _ensure_whatsapp_ready(self) -> tuple[Any | None, ExecutionResult | None]:
        open_res = await self.open_whatsapp("web")
        if not open_res.ok:
            return None, open_res
        if open_res.data.get("login_required"):
            return None, ExecutionResult(
                command_id="",
                action="whatsapp_open_chat",
                ok=False,
                verified=False,
                error_code="LOGIN_REQUIRED",
                message="WhatsApp Web requires you to scan the QR code first.",
                context=self.context_store.snapshot(),
            )
        page = await self.browser.get_active_page()
        return page, None

    async def open_chat(self, contact: str) -> ExecutionResult:
        page, err = await self._ensure_whatsapp_ready()
        if err or page is None:
            return err  # type: ignore[return-value]

        self.queue.check_interrupted()
        search_box = page.locator(
            'div[contenteditable="true"][data-tab="3"], div[role="textbox"][aria-label*="Search" i]'
        ).first

        try:
            await search_box.click(timeout=5000)
            await page.keyboard.press("Control+A")
            await page.keyboard.press("Backspace")
            await page.keyboard.type(contact, delay=25)
            await asyncio.sleep(0.8)
        except Exception as exc:
            return ExecutionResult(
                command_id="",
                action="whatsapp_open_chat",
                ok=False,
                verified=False,
                error_code="SEARCH_UNAVAILABLE",
                message=f"Could not access WhatsApp search bar: {exc}",
                context=self.context_store.snapshot(),
            )

        self.queue.check_interrupted()

        # Inspect visible matching contact titles to avoid opening an ambiguous contact
        matches_locator = page.locator('#pane-side span[title]')
        total = await matches_locator.count()
        matched_names: list[tuple[Any, str]] = []
        lower_query = contact.lower().strip()

        for i in range(min(total, 15)):
            el = matches_locator.nth(i)
            try:
                title = (await el.get_attribute("title") or "").strip()
                if title and lower_query in title.lower():
                    matched_names.append((el, title))
            except Exception:
                continue

        if not matched_names:
            return ExecutionResult(
                command_id="",
                action="whatsapp_open_chat",
                ok=False,
                verified=False,
                error_code="CONTACT_NOT_FOUND",
                message=f"No WhatsApp contact found matching '{contact}'.",
                context=self.context_store.snapshot(),
            )

        # Deduplicate titles while preserving order
        unique_matches: list[tuple[Any, str]] = []
        seen: set[str] = set()
        for el, title in matched_names:
            if title.lower() not in seen:
                seen.add(title.lower())
                unique_matches.append((el, title))

        exact_matches = [item for item in unique_matches if item[1].lower() == lower_query]
        if len(exact_matches) == 1:
            chosen_el, chosen_name = exact_matches[0]
        elif len(unique_matches) == 1:
            chosen_el, chosen_name = unique_matches[0]
        else:
            candidates = [name for _, name in unique_matches[:5]]
            return ExecutionResult(
                command_id="",
                action="whatsapp_open_chat",
                ok=False,
                verified=False,
                error_code="AMBIGUOUS_CONTACT",
                message=f"Multiple WhatsApp contacts match '{contact}': {', '.join(candidates)}. Please specify the full contact name.",
                data={"candidates": candidates},
                context=self.context_store.snapshot(),
            )

        await chosen_el.click(timeout=4000)
        await asyncio.sleep(0.4)
        await self.browser.sync_context()

        return ExecutionResult(
            command_id="",
            action="whatsapp_open_chat",
            ok=True,
            verified=True,
            message=f"Opened WhatsApp conversation with {chosen_name}.",
            data={"contact": chosen_name},
            context=self.context_store.snapshot(),
        )

    async def read_messages(self, limit: int = 5) -> ExecutionResult:
        page, err = await self._ensure_whatsapp_ready()
        if err or page is None:
            return err  # type: ignore[return-value]

        self.queue.check_interrupted()
        messages = await page.evaluate(
            """(maxItems) => {
                const header = document.querySelector('#main header span[title]');
                const contact = header ? header.getAttribute('title') : '';
                const bubbles = Array.from(document.querySelectorAll('#main .message-in, #main .message-out'));
                return {
                    contact,
                    messages: bubbles.slice(-maxItems).map(el => ({
                        direction: el.classList.contains('message-out') ? 'outgoing' : 'incoming',
                        text: (el.innerText || '').trim().slice(0, 400)
                    }))
                };
            }""",
            limit,
        )

        if not messages.get("contact"):
            return ExecutionResult(
                command_id="",
                action="whatsapp_read_messages",
                ok=False,
                verified=False,
                error_code="NO_ACTIVE_CHAT",
                message="No WhatsApp conversation is currently open to read.",
                context=self.context_store.snapshot(),
            )

        return ExecutionResult(
            command_id="",
            action="whatsapp_read_messages",
            ok=True,
            verified=True,
            message=f"Read {len(messages.get('messages', []))} recent message(s) from {messages['contact']}.",
            data=messages,
            context=self.context_store.snapshot(),
        )

    async def prepare_message(self, contact: str, message: str) -> ExecutionResult:
        chat_res = await self.open_chat(contact)
        if not chat_res.ok:
            chat_res.action = "whatsapp_prepare_message"
            return chat_res

        confirmed_contact = str(chat_res.data.get("contact") or contact)
        page = await self.browser.get_active_page()
        self.queue.check_interrupted()

        compose_box = page.locator(
            '#main footer div[contenteditable="true"][role="textbox"], #main footer div[contenteditable="true"][data-tab="10"]'
        ).first
        try:
            await compose_box.click(timeout=4000)
            await page.keyboard.press("Control+A")
            await page.keyboard.press("Backspace")
            await page.keyboard.type(message, delay=18)
        except Exception as exc:
            return ExecutionResult(
                command_id="",
                action="whatsapp_prepare_message",
                ok=False,
                verified=False,
                error_code="COMPOSE_UNAVAILABLE",
                message=f"Could not type message in WhatsApp compose box: {exc}",
                context=self.context_store.snapshot(),
            )

        conf = self.context_store.create_pending_confirmation(
            action="whatsapp_confirm_send",
            recipient=confirmed_contact,
            message=message,
            summary=f"Send WhatsApp message to '{confirmed_contact}': \"{message}\"",
        )

        return ExecutionResult(
            command_id="",
            action="whatsapp_prepare_message",
            ok=True,
            verified=True,
            requires_confirmation=True,
            message=(
                f"Prepared WhatsApp message for {confirmed_contact}: \"{message}\". "
                "Please confirm if I should send it."
            ),
            data={
                "confirmation_id": conf.confirmation_id,
                "recipient": confirmed_contact,
                "message": message,
            },
            context=self.context_store.snapshot(),
        )

    async def confirm_send(self, confirmation_id: str | None = None, explicitly_confirmed: bool = False) -> ExecutionResult:
        pending = self.context_store.pending_confirmation
        if not pending or pending.consumed:
            return ExecutionResult(
                command_id="",
                action="whatsapp_confirm_send",
                ok=False,
                verified=False,
                error_code="NO_PENDING_CONFIRMATION",
                message="There is no prepared WhatsApp message waiting for confirmation.",
                context=self.context_store.snapshot(),
            )

        if not explicitly_confirmed:
            return ExecutionResult(
                command_id="",
                action="whatsapp_confirm_send",
                ok=False,
                verified=False,
                requires_confirmation=True,
                error_code="CONFIRMATION_REQUIRED",
                message=f"Explicit user confirmation is required before sending to {pending.recipient}.",
                data={"confirmation_id": pending.confirmation_id, "recipient": pending.recipient},
                context=self.context_store.snapshot(),
            )

        if confirmation_id and confirmation_id != pending.confirmation_id:
            return ExecutionResult(
                command_id="",
                action="whatsapp_confirm_send",
                ok=False,
                verified=False,
                error_code="CONFIRMATION_MISMATCH",
                message="Confirmation ID does not match the prepared WhatsApp message.",
                context=self.context_store.snapshot(),
            )

        page = await self.browser.get_active_page()
        self.queue.check_interrupted()

        # Verify active chat header still matches the confirmed recipient before sending
        active_contact = await page.evaluate(
            """() => {
                const header = document.querySelector('#main header span[title]');
                return header ? (header.getAttribute('title') || '').trim() : '';
            }"""
        )
        if active_contact and active_contact.lower() != pending.recipient.lower():
            return ExecutionResult(
                command_id="",
                action="whatsapp_confirm_send",
                ok=False,
                verified=False,
                error_code="RECIPIENT_MISMATCH",
                message=f"Active WhatsApp chat changed to '{active_contact}', expected '{pending.recipient}'. Aborted send for safety.",
                context=self.context_store.snapshot(),
            )

        # Mark consumed before clicking Send so no duplicate send can ever fire
        pending.consumed = True
        send_button = page.locator('button[aria-label="Send"], span[data-icon="send"]').first
        try:
            if await send_button.is_visible(timeout=2000):
                await send_button.click(timeout=4000)
            else:
                await page.keyboard.press("Enter")
            await asyncio.sleep(0.6)
        except Exception as exc:
            return ExecutionResult(
                command_id="",
                action="whatsapp_confirm_send",
                ok=False,
                verified=False,
                error_code="SEND_FAILED",
                message=f"Failed to click Send in WhatsApp: {exc}",
                context=self.context_store.snapshot(),
            )

        self.context_store.clear_pending_confirmation()
        return ExecutionResult(
            command_id="",
            action="whatsapp_confirm_send",
            ok=True,
            verified=True,
            message=f"Sent WhatsApp message to {pending.recipient}.",
            data={"recipient": pending.recipient, "message": pending.message},
            context=self.context_store.snapshot(),
        )
