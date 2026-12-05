"""Comprehensive verification suite for AIRA's Python Desktop Automation Engine.

Tests all 10 required scenarios, WhatsApp safety/ambiguity controls,
and strict input/token validation without requiring external network access.
"""

from __future__ import annotations

import asyncio
import unittest
from dataclasses import dataclass, field
from typing import Any

from automation.command_queue import CommandExecutionQueue, ExecutionResult
from automation.config import AutomationConfig, load_config, verify_local_token
from automation.context_store import ExecutionContextStore, TabSnapshot
from automation.engine import AutomationEngine
from automation.validator import extract_canonical_domain, normalize_website_url, validate_action_request


@dataclass
class _HarnessTab:
    tab_id: str
    url: str
    title: str
    scroll_y: int = 0
    focused_input: str | None = None
    search_value: str = ""
    history: list[str] = field(default_factory=list)
    history_idx: int = 0
    visible_results: list[tuple[str, str]] = field(default_factory=list)
    elements: dict[str, int] = field(default_factory=dict)


class _DeterministicBrowserController:
    """In-process browser harness matching PlaywrightBrowserController's exact contract and verification rules."""

    def __init__(
        self,
        context_store: ExecutionContextStore,
        queue: CommandExecutionQueue,
        slow_delay: float = 0.0,
    ) -> None:
        self.context_store = context_store
        self.queue = queue
        self.slow_delay = slow_delay
        self.tabs: list[_HarnessTab] = []
        self.active_index: int = -1
        self.open_call_count: int = 0
        self.tab_created_count: int = 0
        self._whatsapp_contacts = ["Rahul Sharma", "Rahul Verma", "Priya Sen"]
        self._active_wa_chat: str = ""
        self._wa_composed: str = ""
        self.wa_sent_messages: list[tuple[str, str]] = []

    @property
    def is_available(self) -> bool:
        return True

    @property
    def is_running(self) -> bool:
        return len(self.tabs) > 0

    def _sync(self) -> list[TabSnapshot]:
        snaps = [
            TabSnapshot(
                tab_id=t.tab_id,
                index=i + 1,
                title=t.title,
                url=t.url,
                domain=extract_canonical_domain(t.url),
                is_active=(i == self.active_index),
            )
            for i, t in enumerate(self.tabs)
        ]
        self.context_store.update_browser_tabs(snaps)
        return snaps

    async def shutdown(self) -> None:
        self.tabs.clear()
        self.active_index = -1
        self._sync()

    async def get_active_page(self) -> Any:
        return self

    async def sync_context(self) -> list[TabSnapshot]:
        return self._sync()

    async def open_website(self, url: str, domain: str) -> ExecutionResult:
        self.open_call_count += 1
        if self.slow_delay > 0:
            await asyncio.sleep(self.slow_delay)
            self.queue.check_interrupted()

        # Tab reuse by canonical domain
        for idx, tab in enumerate(self.tabs):
            if extract_canonical_domain(tab.url) == domain:
                self.active_index = idx
                self._sync()
                return ExecutionResult(
                    command_id="",
                    action="open_website",
                    ok=True,
                    verified=True,
                    message=f"Focused existing {domain} tab without opening a duplicate.",
                    data={"url": tab.url, "reused_tab": True, "tab_count": len(self.tabs)},
                    context=self.context_store.snapshot(),
                )

        self.tab_created_count += 1
        title = "YouTube" if "youtube.com" in domain else "Google" if "google.com" in domain else domain
        new_tab = _HarnessTab(
            tab_id=f"tab_{self.tab_created_count}",
            url=url,
            title=title,
            history=[url],
            history_idx=0,
            elements={"search": 1, "Subscribe": 2},
        )
        self.tabs.append(new_tab)
        self.active_index = len(self.tabs) - 1
        self._sync()
        return ExecutionResult(
            command_id="",
            action="open_website",
            ok=True,
            verified=True,
            message=f"Opened {title}.",
            data={"url": url, "reused_tab": False, "tab_count": len(self.tabs)},
            context=self.context_store.snapshot(),
        )

    async def focus_search(self, hint: str | None = None) -> ExecutionResult:
        if self.active_index < 0:
            return ExecutionResult("", "focus_search", False, False, "No active browser tab.", error_code="NO_TABS")
        tab = self.tabs[self.active_index]
        tab.focused_input = "searchbox"
        self.context_store.focused_element_role = "searchbox"
        self._sync()
        return ExecutionResult(
            "", "focus_search", True, True, f"Focused search field on {tab.title}.", context=self.context_store.snapshot()
        )

    async def click_element(self, target: str, role: str | None = None) -> ExecutionResult:
        if self.active_index < 0:
            return ExecutionResult("", "click_element", False, False, "No active browser tab.", error_code="NO_TABS")
        tab = self.tabs[self.active_index]
        if "search" in target.lower():
            return await self.focus_search(target)
        count = tab.elements.get(target, 0)
        if count == 0:
            return ExecutionResult(
                "",
                "click_element",
                False,
                False,
                f"Could not reliably locate '{target}' on the current page.",
                error_code="ELEMENT_NOT_FOUND",
                context=self.context_store.snapshot(),
            )
        if count > 1:
            return ExecutionResult(
                "",
                "click_element",
                False,
                False,
                f"Found {count} elements matching '{target}'. Please be more specific.",
                data={"match_count": count},
                error_code="AMBIGUOUS_ELEMENT",
                context=self.context_store.snapshot(),
            )
        return ExecutionResult("", "click_element", True, True, f"Clicked '{target}'.", context=self.context_store.snapshot())

    async def type_text(self, text: str, submit: bool = False, clear_first: bool = True) -> ExecutionResult:
        if self.active_index < 0:
            return ExecutionResult("", "type_text", False, False, "No active tab.", error_code="NO_TABS")
        tab = self.tabs[self.active_index]
        tab.focused_input = "searchbox"
        tab.search_value = text if clear_first else f"{tab.search_value}{text}"
        self.context_store.last_search_query = text
        if submit:
            return await self.submit_search(query=text)
        self._sync()
        return ExecutionResult(
            "",
            "type_text",
            True,
            True,
            f"Typed '{text}'.",
            data={"typed": tab.search_value, "submitted": False},
            context=self.context_store.snapshot(),
        )

    async def submit_search(self, query: str | None = None, url: str | None = None, domain: str | None = None) -> ExecutionResult:
        if url and domain:
            await self.open_website(url, domain)
        if self.active_index < 0:
            return ExecutionResult("", "submit_search", False, False, "No active tab.", error_code="NO_TABS")
        tab = self.tabs[self.active_index]
        active_query = query or tab.search_value
        tab.search_value = active_query
        self.context_store.last_search_query = active_query
        slug = active_query.replace(" ", "+")
        if "youtube.com" in tab.url:
            new_url = f"https://www.youtube.com/results?search_query={slug}"
            tab.visible_results = [
                (f"{active_query} - Official Video 1", "https://www.youtube.com/watch?v=vid1"),
                (f"{active_query} - Live Unplugged 2", "https://www.youtube.com/watch?v=vid2"),
                (f"{active_query} - Best Jukebox 3", "https://www.youtube.com/watch?v=vid3"),
                (f"{active_query} - Acoustic Mix 4", "https://www.youtube.com/watch?v=vid4"),
            ]
        else:
            new_url = f"https://www.google.com/search?q={slug}"
            tab.visible_results = [
                (f"{active_query} Guide 1", "https://example.org/guide-1"),
                (f"{active_query} Docs 2", "https://example.org/docs-2"),
            ]
        tab.url = new_url
        tab.title = f"{active_query} - Search"
        tab.history.append(new_url)
        tab.history_idx = len(tab.history) - 1
        self._sync()
        return ExecutionResult(
            "",
            "submit_search",
            True,
            True,
            f"Submitted search for {active_query}.",
            data={"url": new_url, "result_count": len(tab.visible_results)},
            context=self.context_store.snapshot(),
        )

    async def scroll_page(self, direction: str = "down", amount: str = "medium") -> ExecutionResult:
        if self.active_index < 0:
            return ExecutionResult("", "scroll_page", False, False, "No active tab.", error_code="NO_TABS")
        tab = self.tabs[self.active_index]
        delta = {"small": 350, "medium": 680, "large": 1200}.get(amount, 680)
        before = tab.scroll_y
        if direction == "down":
            tab.scroll_y += delta
        elif direction == "up":
            tab.scroll_y = max(0, tab.scroll_y - delta)
        elif direction == "top":
            tab.scroll_y = 0
        elif direction == "bottom":
            tab.scroll_y = 3000
        return ExecutionResult(
            "",
            "scroll_page",
            True,
            True,
            f"Scrolled {direction}.",
            data={"before_y": before, "after_y": tab.scroll_y, "moved": tab.scroll_y != before},
            context=self.context_store.snapshot(),
        )

    async def open_result(self, index: int = 1, hint: str | None = None) -> ExecutionResult:
        if self.active_index < 0:
            return ExecutionResult("", "open_result", False, False, "No active tab.", error_code="NO_TABS")
        tab = self.tabs[self.active_index]
        if not tab.visible_results:
            return ExecutionResult("", "open_result", False, False, "No results visible.", error_code="NO_RESULTS")
        if index > len(tab.visible_results):
            return ExecutionResult(
                "",
                "open_result",
                False,
                False,
                f"Only {len(tab.visible_results)} results available.",
                error_code="INDEX_OUT_OF_RANGE",
            )
        title, target_url = tab.visible_results[index - 1]
        tab.url = target_url
        tab.title = title
        tab.history.append(target_url)
        tab.history_idx = len(tab.history) - 1
        self._sync()
        return ExecutionResult(
            "",
            "open_result",
            True,
            True,
            f"Opened result #{index}: {title}",
            data={"index": index, "title": title, "url": target_url},
            context=self.context_store.snapshot(),
        )

    async def switch_tab(self, index: int | None = None, direction: str | None = None, query: str | None = None) -> ExecutionResult:
        if not self.tabs:
            return ExecutionResult("", "switch_tab", False, False, "No tabs open.", error_code="NO_TABS")
        if index is not None:
            if not (1 <= index <= len(self.tabs)):
                return ExecutionResult("", "switch_tab", False, False, "Tab out of range.", error_code="INDEX_OUT_OF_RANGE")
            self.active_index = index - 1
        elif query:
            matches = [i for i, t in enumerate(self.tabs) if query.lower() in t.url.lower() or query.lower() in t.title.lower()]
            if not matches:
                return ExecutionResult("", "switch_tab", False, False, f"No tab matches '{query}'.", error_code="TAB_NOT_FOUND")
            self.active_index = matches[0]
        else:
            step = -1 if direction == "previous" else 1
            self.active_index = (self.active_index + step) % len(self.tabs)
        self._sync()
        return ExecutionResult(
            "",
            "switch_tab",
            True,
            True,
            f"Switched to tab #{self.active_index + 1}: {self.tabs[self.active_index].title}.",
            data={"active_tab_index": self.active_index + 1},
            context=self.context_store.snapshot(),
        )

    async def close_tab(self, index: int | None = None) -> ExecutionResult:
        if not self.tabs:
            return ExecutionResult("", "close_tab", False, False, "No open tab.", error_code="NO_TABS")
        target = (index - 1) if index is not None else self.active_index
        closed = self.tabs.pop(target)
        if self.tabs:
            self.active_index = max(0, target - 1)
        else:
            self.active_index = -1
        self._sync()
        return ExecutionResult(
            "",
            "close_tab",
            True,
            True,
            f"Closed tab ({closed.url}).",
            data={"closed_url": closed.url, "remaining_tabs": len(self.tabs)},
            context=self.context_store.snapshot(),
        )

    async def navigate_history(self, direction: str = "back") -> ExecutionResult:
        if self.active_index < 0:
            return ExecutionResult("", "navigate_history", False, False, "No active tab.", error_code="NO_TABS")
        tab = self.tabs[self.active_index]
        if direction == "back" and tab.history_idx > 0:
            tab.history_idx -= 1
            tab.url = tab.history[tab.history_idx]
            self._sync()
            return ExecutionResult("", "navigate_history", True, True, "Navigated back.", data={"url": tab.url})
        return ExecutionResult("", "navigate_history", True, False, f"No {direction} history.")

    async def read_page_content(self, max_chars: int = 1200) -> ExecutionResult:
        if self.active_index < 0:
            return ExecutionResult("", "read_page_content", False, False, "No active tab.", error_code="NO_TABS")
        tab = self.tabs[self.active_index]
        return ExecutionResult(
            "",
            "read_page_content",
            True,
            True,
            f"Read {tab.title}.",
            data={"title": tab.title, "url": tab.url, "excerpt": f"Visible content of {tab.title}"[:max_chars]},
        )

    async def list_tabs(self) -> ExecutionResult:
        tabs = self._sync()
        return ExecutionResult("", "list_tabs", True, True, f"{len(tabs)} tab(s) open.", data={"tabs": [t.to_dict() for t in tabs]})


class TestAiraDesktopAutomation(unittest.IsolatedAsyncioTestCase):
    def _make_engine(self, dedup_window: float = 3.5, slow_delay: float = 0.0) -> tuple[AutomationEngine, _DeterministicBrowserController]:
        cfg = load_config()
        test_cfg = AutomationConfig(
            host=cfg.host,
            port=cfg.port,
            auth_token="test-local-secret",
            browser_profile_dir=cfg.browser_profile_dir,
            headless=True,
            dedup_window_seconds=dedup_window,
            action_timeout_ms=5000,
            allowed_origins=cfg.allowed_origins,
        )
        engine = AutomationEngine(config=test_cfg)
        harness = _DeterministicBrowserController(engine.context_store, engine.queue, slow_delay=slow_delay)
        engine.browser = harness
        engine.whatsapp.browser = harness
        return engine, harness

    async def test_01_and_02_open_youtube_once_and_prevent_duplicate_tabs(self) -> None:
        engine, harness = self._make_engine(dedup_window=2.0)

        # Scenario 1: Open YouTube -> exactly 1 tab opens
        r1 = await engine.execute("open_website", {"url": "youtube"}, command_id="cmd_yt_1")
        self.assertTrue(r1.ok and r1.verified)
        self.assertEqual(len(harness.tabs), 1)
        self.assertEqual(harness.tab_created_count, 1)

        # Scenario 2a: Exact duplicate command_id -> suppressed, never re-executes
        r2 = await engine.execute("open_website", {"url": "youtube"}, command_id="cmd_yt_1")
        self.assertTrue(r2.ok and r2.deduplicated)
        self.assertEqual(harness.open_call_count, 1)
        self.assertEqual(len(harness.tabs), 1)

        # Scenario 2b: Rapid duplicate voice callback with new command_id -> suppressed by semantic dedup
        r3 = await engine.execute("open_website", {"url": "YouTube"}, command_id="cmd_yt_2")
        self.assertTrue(r3.ok and r3.deduplicated)
        self.assertEqual(harness.open_call_count, 1)
        self.assertEqual(len(harness.tabs), 1)

        # Scenario 2c: Even after dedup window expires, existing YouTube tab is reused instead of opening a 2nd tab
        engine.queue._fingerprint_cache.clear()
        r4 = await engine.execute("open_website", {"url": "https://www.youtube.com"}, command_id="cmd_yt_3")
        self.assertTrue(r4.ok and r4.verified)
        self.assertTrue(r4.data.get("reused_tab"))
        self.assertEqual(len(harness.tabs), 1)
        self.assertEqual(harness.tab_created_count, 1)

    async def test_03_to_07_and_10_continuous_voice_workflow(self) -> None:
        engine, harness = self._make_engine()

        # 1. "Aira, open YouTube."
        r1 = await engine.execute("open_website", {"url": "यूट्यूब"}, command_id="wf_1")
        self.assertTrue(r1.ok)
        self.assertEqual(len(harness.tabs), 1)

        # 2. "Click the search button." (no website repeated!)
        r2 = await engine.execute("click_element", {"target": "search button"}, command_id="wf_2")
        self.assertTrue(r2.ok and r2.verified)
        self.assertEqual(engine.context_store.focused_element_role, "searchbox")

        # 3. "Search for Arijit Singh songs." (types into focused search box)
        r3 = await engine.execute("type_text", {"text": "Arijit Singh songs", "submit": False}, command_id="wf_3")
        self.assertTrue(r3.ok and r3.verified)
        self.assertEqual(engine.context_store.last_search_query, "Arijit Singh songs")

        # 4. "Search it." (submits current search)
        r4 = await engine.execute("submit_search", {}, command_id="wf_4")
        self.assertTrue(r4.ok and r4.verified)
        self.assertIn("search_query=Arijit+Singh+songs", engine.context_store.current_url)

        # 5. "Scroll down." (twice consecutively — scrolls allowed to repeat)
        r5a = await engine.execute("scroll_page", {"direction": "down", "amount": "medium"}, command_id="wf_5a")
        r5b = await engine.execute("scroll_page", {"direction": "down", "amount": "medium"}, command_id="wf_5b")
        self.assertTrue(r5a.ok and r5b.ok)
        self.assertEqual(r5b.data["after_y"], 1360)

        # 6. "Open the third video."
        r6 = await engine.execute("open_result", {"index": 3}, command_id="wf_6")
        self.assertTrue(r6.ok and r6.verified)
        self.assertEqual(r6.data["url"], "https://www.youtube.com/watch?v=vid3")
        self.assertIn("Best Jukebox 3", r6.data["title"])

        # Open Google as a 2nd tab and test Scenario 6 (switch tabs) & Scenario 7 (close active tab)
        r7 = await engine.execute("open_website", {"url": "google"}, command_id="wf_7")
        self.assertTrue(r7.ok)
        self.assertEqual(len(harness.tabs), 2)
        self.assertEqual(engine.context_store.active_tab_index, 2)

        r8 = await engine.execute("switch_tab", {"query": "Arijit"}, command_id="wf_8")
        self.assertTrue(r8.ok and r8.verified)
        self.assertEqual(engine.context_store.active_tab_index, 1)

        # Close active YouTube tab -> cleanly returns to remaining Google tab
        r9 = await engine.execute("close_tab", {}, command_id="wf_9")
        self.assertTrue(r9.ok and r9.verified)
        self.assertEqual(len(harness.tabs), 1)
        self.assertEqual(engine.context_store.current_domain, "google.com")

    async def test_08_interrupt_ongoing_action(self) -> None:
        engine, _ = self._make_engine(slow_delay=1.5)
        task = asyncio.create_task(engine.execute("open_website", {"url": "youtube"}, command_id="slow_1"))
        await asyncio.sleep(0.05)
        self.assertTrue(engine.queue.is_busy)

        interrupted = engine.interrupt()
        self.assertTrue(interrupted["interrupted"])

        result = await task
        self.assertFalse(result.ok)
        self.assertTrue(result.interrupted)
        self.assertEqual(result.error_code, "INTERRUPTED")
        self.assertFalse(engine.queue.is_busy)

    async def test_09_unavailable_and_ambiguous_elements_gracefully_handled(self) -> None:
        engine, _ = self._make_engine()
        await engine.execute("open_website", {"url": "youtube"}, command_id="err_setup")

        # Unavailable element
        missing = await engine.execute("click_element", {"target": "NonExistentButton"}, command_id="err_missing")
        self.assertFalse(missing.ok)
        self.assertEqual(missing.error_code, "ELEMENT_NOT_FOUND")

        # Ambiguous element (2 matching Subscribe buttons)
        ambiguous = await engine.execute("click_element", {"target": "Subscribe"}, command_id="err_ambig")
        self.assertFalse(ambiguous.ok)
        self.assertEqual(ambiguous.error_code, "AMBIGUOUS_ELEMENT")

        # Out of range result index
        await engine.execute("submit_search", {"query": "Python"}, command_id="err_search")
        oob = await engine.execute("open_result", {"index": 12}, command_id="err_oob")
        self.assertFalse(oob.ok)
        self.assertEqual(oob.error_code, "INDEX_OUT_OF_RANGE")

    async def test_whatsapp_confirmation_and_security_validation(self) -> None:
        engine, _ = self._make_engine()

        # Sending WhatsApp message without prepared confirmation must fail safely
        blocked = await engine.execute("whatsapp_confirm_send", {}, command_id="wa_block", confirmed=False)
        self.assertFalse(blocked.ok)
        self.assertEqual(blocked.error_code, "NO_PENDING_CONFIRMATION")

        # Security validation: reject disallowed actions, javascript: URLs, and arbitrary shell apps
        bad_action = await engine.execute("exec_python", {"code": "print(1)"}, command_id="sec_1")
        self.assertFalse(bad_action.ok)
        self.assertEqual(bad_action.error_code, "VALIDATION_ERROR")

        bad_url = await engine.execute("open_website", {"url": "javascript:alert(1)"}, command_id="sec_2")
        self.assertFalse(bad_url.ok)
        self.assertEqual(bad_url.error_code, "VALIDATION_ERROR")

        bad_app = await engine.execute("open_app", {"app_name": "powershell -c whoami"}, command_id="sec_3")
        self.assertFalse(bad_app.ok)
        self.assertEqual(bad_app.error_code, "VALIDATION_ERROR")

        # Constant-time local token check
        self.assertTrue(verify_local_token("secret-token", "secret-token"))
        self.assertFalse(verify_local_token("secret-token", "wrong-token"))
        self.assertFalse(verify_local_token("secret-token", None))

        # URL normalization shortcuts
        self.assertEqual(normalize_website_url("YouTube"), "https://www.youtube.com")
        self.assertEqual(normalize_website_url("গুগল"), "https://www.google.com")
        action_type, params = validate_action_request("open_website", {"url": "whatsapp"})
        self.assertEqual(action_type.value, "open_website")
        self.assertEqual(params["domain"], "web.whatsapp.com")


if __name__ == "__main__":
    unittest.main()
