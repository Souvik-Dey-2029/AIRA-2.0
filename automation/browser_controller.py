"""Persistent Playwright browser controller with DOM/accessibility-first locators and tab reuse."""

from __future__ import annotations

import asyncio
import base64
import difflib
import re
import uuid
from typing import Any

from automation.command_queue import CommandExecutionQueue, ExecutionResult
from automation.config import AutomationConfig
from automation.context_store import ExecutionContextStore, TabSnapshot
from automation.validator import extract_canonical_domain

try:
    from playwright.async_api import BrowserContext, Page, Playwright, async_playwright

    PLAYWRIGHT_AVAILABLE = True
except ImportError:
    BrowserContext = Any  # type: ignore[misc,assignment]
    Page = Any  # type: ignore[misc,assignment]
    Playwright = Any  # type: ignore[misc,assignment]
    async_playwright = None  # type: ignore[assignment]
    PLAYWRIGHT_AVAILABLE = False


VIDEO_BLOCKER_PATTERNS = (
    ("AGE_RESTRICTED", re.compile(r"sign in to confirm your age|age-restricted|confirm your age", re.I)),
    ("LOGIN_REQUIRED", re.compile(r"sign in to watch|log in to continue|sign in to continue watching", re.I)),
    ("PAYWALL_OR_RENTAL", re.compile(r"buy or rent|members-only|join this channel|subscribe to watch|available to rent", re.I)),
    ("DRM_OR_GEO_BLOCKED", re.compile(r"not available in your country|video unavailable|drm|content is protected", re.I)),
)


def _tokenize_title(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9\u0900-\u097f\u0980-\u09ff]+", (text or "").lower()) if len(t) > 1}


def score_video_candidate(query: str, title: str, channel: str = "") -> float:
    """Compute a deterministic 0.0–1.0 relevance score between spoken query and video title/channel."""
    q_norm = re.sub(r"\s+", " ", (query or "").strip().lower())
    t_norm = re.sub(r"\s+", " ", (title or "").strip().lower())
    c_norm = re.sub(r"\s+", " ", (channel or "").strip().lower())
    if not q_norm or not t_norm:
        return 0.0
    if q_norm == t_norm:
        return 1.0

    q_tokens = _tokenize_title(q_norm)
    t_tokens = _tokenize_title(f"{t_norm} {c_norm}")
    overlap = (len(q_tokens & t_tokens) / max(1, len(q_tokens))) if q_tokens else 0.0
    seq_ratio = difflib.SequenceMatcher(None, q_norm, t_norm).ratio()
    exact_phrase_bonus = 0.22 if q_norm in t_norm else 0.0
    score = (0.58 * overlap) + (0.42 * seq_ratio) + exact_phrase_bonus
    return round(min(1.0, score), 4)


def rank_video_candidates(query: str, candidates: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], bool]:
    """Rank extracted search results by relevance and detect genuine ambiguity."""
    scored: list[dict[str, Any]] = []
    for raw_idx, item in enumerate(candidates, start=1):
        title = str(item.get("title") or "").strip()
        channel = str(item.get("channel") or "").strip()
        if not title:
            continue
        score = score_video_candidate(query, title, channel)
        scored.append(
            {
                "original_index": raw_idx,
                "title": title,
                "channel": channel,
                "duration": str(item.get("duration") or "").strip(),
                "url": str(item.get("url") or "").strip(),
                "score": score,
            }
        )

    scored.sort(key=lambda c: (-c["score"], c["original_index"]))
    for rank_idx, item in enumerate(scored, start=1):
        item["rank"] = rank_idx
        item["index"] = rank_idx

    if not scored:
        return [], True
    if len(scored) == 1:
        return scored, scored[0]["score"] < 0.35

    top = scored[0]["score"]
    second = scored[1]["score"]
    exact_top = scored[0]["title"].strip().lower() == re.sub(r"\s+", " ", (query or "").strip().lower())
    # Ambiguous if top score is weak OR top two are closely tied (unless #1 is an exact title match)
    ambiguous = top < 0.45 or (not exact_top and (top - second) < 0.08)
    return scored, ambiguous


def detect_video_blocker_text(page_text: str) -> tuple[str | None, str | None]:
    """Inspect visible player/page text for login, age, paywall, or DRM restrictions."""
    snippet = (page_text or "")[:3000]
    for code, pattern in VIDEO_BLOCKER_PATTERNS:
        m = pattern.search(snippet)
        if m:
            return code, m.group(0)
    return None, None


def evaluate_playback_samples(sample_before: dict[str, Any], sample_after: dict[str, Any]) -> tuple[bool, str, dict[str, Any]]:
    """Verify real HTML5 video playback from two time-separated DOM samples."""
    if not sample_after.get("hasVideo"):
        return False, "No active HTML5 video player element was found on the page.", {"has_video": False}
    if sample_after.get("error"):
        return False, f"Video player reported an error: {sample_after.get('error')}.", {"error": sample_after.get("error")}

    ready_state = int(sample_after.get("readyState", 0) or 0)
    paused = bool(sample_after.get("paused", True))
    t0 = float(sample_before.get("currentTime", 0.0) or 0.0)
    t1 = float(sample_after.get("currentTime", 0.0) or 0.0)
    delta = round(t1 - t0, 3)

    verification = {
        "has_video": True,
        "ready_state": ready_state,
        "paused": paused,
        "time_before": round(t0, 3),
        "time_after": round(t1, 3),
        "time_delta_sec": delta,
        "muted": bool(sample_after.get("muted", False)),
        "volume": round(float(sample_after.get("volume", 1.0) or 0.0), 2),
        "duration": sample_after.get("duration"),
    }

    if paused:
        return False, "Video page opened, but the player is still paused.", verification
    if ready_state < 2:
        return False, "Video player is still loading/buffering and has not started active playback yet.", verification
    if delta <= 0.12:
        return False, "Video player is unpaused, but playback position did not advance.", verification

    return True, f"Verified active video playback (advanced {delta:.2f}s).", verification


class PlaywrightBrowserController:
    """Controls a single persistent Chromium session across continuous voice commands."""

    def __init__(
        self,
        config: AutomationConfig,
        context_store: ExecutionContextStore,
        queue: CommandExecutionQueue,
    ) -> None:
        self.config = config
        self.context_store = context_store
        self.queue = queue
        self._playwright: Playwright | None = None
        self._browser_context: BrowserContext | None = None
        self._pages: list[Page] = []
        self._page_ids: dict[int, str] = {}
        self._active_page: Page | None = None

    @property
    def is_available(self) -> bool:
        return PLAYWRIGHT_AVAILABLE

    @property
    def is_running(self) -> bool:
        return self._browser_context is not None and len(self._live_pages()) > 0

    def _live_pages(self) -> list[Page]:
        if not self._browser_context:
            return []
        live = [p for p in self._browser_context.pages if not p.is_closed()]
        self._pages = live
        for page in live:
            if id(page) not in self._page_ids:
                self._page_ids[id(page)] = f"tab_{uuid.uuid4().hex[:8]}"
        if self._active_page and self._active_page.is_closed():
            self._active_page = live[-1] if live else None
        if self._active_page is None and live:
            self._active_page = live[0]
        return live

    async def ensure_started(self) -> None:
        if not PLAYWRIGHT_AVAILABLE or async_playwright is None:
            raise RuntimeError(
                "Playwright is not installed. Run 'pip install -r automation/requirements.txt' "
                "and 'playwright install chromium'."
            )

        self.queue.check_interrupted()

        if self._browser_context is not None:
            if self._live_pages():
                return
            try:
                page = await self._browser_context.new_page()
                self._active_page = page
                await self.sync_context()
                return
            except Exception:
                await self.shutdown()

        self.config.browser_profile_dir.mkdir(parents=True, exist_ok=True)
        self._playwright = await async_playwright().start()
        self._browser_context = await self._playwright.chromium.launch_persistent_context(
            user_data_dir=str(self.config.browser_profile_dir),
            headless=self.config.headless,
            viewport={"width": 1366, "height": 840},
            args=["--disable-blink-features=AutomationControlled"],
        )

        # Track user-opened or target=_blank pages automatically
        self._browser_context.on("page", self._on_new_page)

        pages = self._live_pages()
        if not pages:
            self._active_page = await self._browser_context.new_page()
        else:
            self._active_page = pages[0]
        await self.sync_context()

    def _on_new_page(self, page: Page) -> None:
        self._page_ids[id(page)] = f"tab_{uuid.uuid4().hex[:8]}"
        self._active_page = page

    async def shutdown(self) -> None:
        try:
            if self._browser_context:
                await self._browser_context.close()
        except Exception:
            pass
        try:
            if self._playwright:
                await self._playwright.stop()
        except Exception:
            pass
        self._browser_context = None
        self._playwright = None
        self._pages = []
        self._active_page = None
        self.context_store.update_browser_tabs([])

    async def sync_context(self) -> list[TabSnapshot]:
        pages = self._live_pages()
        snapshots: list[TabSnapshot] = []
        for idx, page in enumerate(pages, start=1):
            url = page.url or "about:blank"
            try:
                title = await page.title()
            except Exception:
                title = ""
            snapshots.append(
                TabSnapshot(
                    tab_id=self._page_ids.get(id(page), f"tab_{idx}"),
                    index=idx,
                    title=title or url,
                    url=url,
                    domain=extract_canonical_domain(url),
                    is_active=(page == self._active_page),
                )
            )
        self.context_store.update_browser_tabs(snapshots)
        return snapshots

    async def get_active_page(self) -> Page:
        await self.ensure_started()
        pages = self._live_pages()
        if not pages:
            assert self._browser_context is not None
            self._active_page = await self._browser_context.new_page()
        elif self._active_page is None or self._active_page.is_closed():
            self._active_page = pages[-1]
        assert self._active_page is not None
        return self._active_page

    async def capture_screenshot_fallback(self) -> str | None:
        """Capture base64 PNG of active viewport when visual fallback is needed."""
        try:
            page = await self.get_active_page()
            raw = await page.screenshot(type="png", full_page=False)
            return base64.b64encode(raw).decode("ascii")
        except Exception:
            return None

    async def open_website(self, url: str, domain: str) -> ExecutionResult:
        await self.ensure_started()
        self.queue.check_interrupted()

        pages = self._live_pages()

        # 1. Reuse existing tab for the same website/domain instead of opening a duplicate tab!
        for page in pages:
            page_domain = extract_canonical_domain(page.url)
            if domain and page_domain and page_domain == domain:
                self._active_page = page
                await page.bring_to_front()
                await self.sync_context()
                return ExecutionResult(
                    command_id="",
                    action="open_website",
                    ok=True,
                    verified=True,
                    message=f"Focused existing {domain} tab without opening a duplicate.",
                    data={
                        "url": page.url,
                        "title": self.context_store.current_title,
                        "reused_tab": True,
                        "tab_count": len(self.context_store.open_tabs),
                    },
                    context=self.context_store.snapshot(),
                )

        # 2. Reuse an empty about:blank tab if present; otherwise open exactly one new tab
        target_page: Page | None = None
        for page in pages:
            if (page.url or "").strip() in {"", "about:blank", "chrome://newtab/"}:
                target_page = page
                break

        if target_page is None:
            assert self._browser_context is not None
            target_page = await self._browser_context.new_page()

        self._active_page = target_page
        await target_page.bring_to_front()
        await target_page.goto(url, wait_until="domcontentloaded", timeout=self.config.action_timeout_ms)
        self.queue.check_interrupted()
        await self.sync_context()

        loaded_domain = extract_canonical_domain(target_page.url)
        verified = bool(loaded_domain) and (loaded_domain == domain or domain in loaded_domain or url in target_page.url)
        return ExecutionResult(
            command_id="",
            action="open_website",
            ok=True,
            verified=verified,
            message=f"Opened {self.context_store.current_title or domain}.",
            data={
                "url": target_page.url,
                "title": self.context_store.current_title,
                "reused_tab": False,
                "tab_count": len(self.context_store.open_tabs),
            },
            context=self.context_store.snapshot(),
        )

    async def _locate_search_input(self, page: Page) -> Any | None:
        """DOM + accessibility-first search box discovery across YouTube, Google, and generic sites."""
        domain = extract_canonical_domain(page.url)

        candidate_selectors: list[str] = []
        if "youtube.com" in domain:
            candidate_selectors.extend([
                'input[name="search_query"]',
                'input#search',
                'ytd-searchbox input',
                'input[aria-label*="Search" i]',
            ])
        elif "google." in domain:
            candidate_selectors.extend([
                'textarea[name="q"]',
                'input[name="q"]',
                '[role="combobox"][aria-label*="Search" i]',
            ])
        elif "whatsapp.com" in domain:
            candidate_selectors.extend([
                'div[contenteditable="true"][data-tab="3"]',
                'div[role="textbox"][aria-label*="Search" i]',
            ])

        # Generic accessible search locators
        candidate_selectors.extend([
            'input[type="search"]',
            '[role="searchbox"]',
            'input[aria-label*="search" i]',
            'input[placeholder*="search" i]',
            'textarea[aria-label*="search" i]',
        ])

        for selector in candidate_selectors:
            loc = page.locator(selector).first
            try:
                if await loc.is_visible(timeout=900):
                    return loc
            except Exception:
                continue

        # Fallback: Playwright accessibility role locator
        try:
            role_loc = page.get_by_role("searchbox").first
            if await role_loc.is_visible(timeout=900):
                return role_loc
        except Exception:
            pass

        return None

    async def focus_search(self, hint: str | None = None) -> ExecutionResult:
        page = await self.get_active_page()
        await page.bring_to_front()
        self.queue.check_interrupted()

        search_loc = await self._locate_search_input(page)
        if search_loc is None:
            screenshot = await self.capture_screenshot_fallback()
            return ExecutionResult(
                command_id="",
                action="focus_search",
                ok=False,
                verified=False,
                error_code="ELEMENT_NOT_FOUND",
                message=f"Could not find a visible search box on {self.context_store.current_title or page.url}.",
                data={"has_visual_fallback": bool(screenshot)},
                context=self.context_store.snapshot(),
            )

        await search_loc.click(timeout=4000)
        await search_loc.focus()
        self.context_store.focused_element_role = "searchbox"
        await self.sync_context()

        return ExecutionResult(
            command_id="",
            action="focus_search",
            ok=True,
            verified=True,
            message=f"Focused the search field on {self.context_store.current_domain or 'the current page'}.",
            data={"url": page.url},
            context=self.context_store.snapshot(),
        )

    async def click_element(self, target: str, role: str | None = None) -> ExecutionResult:
        page = await self.get_active_page()
        await page.bring_to_front()
        self.queue.check_interrupted()

        lower_target = target.lower().strip()
        if any(word in lower_target for word in ("search box", "search bar", "search button", "search input", "search")):
            res = await self.focus_search(hint=target)
            if res.ok:
                return res

        # 1. Accessibility role + accessible name first
        roles_to_try = [role] if role else ["button", "link", "tab", "menuitem", "textbox", "searchbox"]
        for r in roles_to_try:
            if not r:
                continue
            try:
                loc = page.get_by_role(r, name=target, exact=False)
                count = await loc.count()
                if count == 1:
                    await loc.first.scroll_into_view_if_needed(timeout=3000)
                    await loc.first.click(timeout=4000)
                    await self.sync_context()
                    return ExecutionResult(
                        command_id="",
                        action="click_element",
                        ok=True,
                        verified=True,
                        message=f"Clicked '{target}'.",
                        data={"role": r, "url": page.url},
                        context=self.context_store.snapshot(),
                    )
                if count > 1:
                    # Prefer visible exact match if unique
                    exact_loc = page.get_by_role(r, name=target, exact=True)
                    if await exact_loc.count() == 1:
                        await exact_loc.first.click(timeout=4000)
                        await self.sync_context()
                        return ExecutionResult(
                            command_id="",
                            action="click_element",
                            ok=True,
                            verified=True,
                            message=f"Clicked '{target}'.",
                            data={"role": r, "url": page.url},
                            context=self.context_store.snapshot(),
                        )
                    return ExecutionResult(
                        command_id="",
                        action="click_element",
                        ok=False,
                        verified=False,
                        error_code="AMBIGUOUS_ELEMENT",
                        message=f"Found {count} elements matching '{target}'. Please be more specific.",
                        data={"match_count": count},
                        context=self.context_store.snapshot(),
                    )
            except Exception:
                continue

        # 2. Label / Placeholder / Visible text fallback
        for finder in (
            lambda: page.get_by_label(target, exact=False),
            lambda: page.get_by_placeholder(target, exact=False),
            lambda: page.get_by_text(target, exact=False),
        ):
            try:
                loc = finder()
                count = await loc.count()
                if count == 1 and await loc.first.is_visible(timeout=1000):
                    await loc.first.click(timeout=4000)
                    await self.sync_context()
                    return ExecutionResult(
                        command_id="",
                        action="click_element",
                        ok=True,
                        verified=True,
                        message=f"Clicked '{target}'.",
                        data={"url": page.url},
                        context=self.context_store.snapshot(),
                    )
                if count > 1:
                    return ExecutionResult(
                        command_id="",
                        action="click_element",
                        ok=False,
                        verified=False,
                        error_code="AMBIGUOUS_ELEMENT",
                        message=f"Multiple elements match '{target}' ({count} matches). Please clarify which one.",
                        data={"match_count": count},
                        context=self.context_store.snapshot(),
                    )
            except Exception:
                continue

        screenshot = await self.capture_screenshot_fallback()
        return ExecutionResult(
            command_id="",
            action="click_element",
            ok=False,
            verified=False,
            error_code="ELEMENT_NOT_FOUND",
            message=f"Could not reliably locate '{target}' on the current page.",
            data={"has_visual_fallback": bool(screenshot)},
            context=self.context_store.snapshot(),
        )

    async def type_text(self, text: str, submit: bool = False, clear_first: bool = True) -> ExecutionResult:
        page = await self.get_active_page()
        await page.bring_to_front()
        self.queue.check_interrupted()

        # Check if an editable element is currently focused
        is_editable = await page.evaluate(
            """() => {
                const el = document.activeElement;
                if (!el) return false;
                const tag = (el.tagName || '').toLowerCase();
                return tag === 'input' || tag === 'textarea' || el.isContentEditable;
            }"""
        )

        target_loc = None
        if not is_editable:
            target_loc = await self._locate_search_input(page)
            if target_loc is None:
                return ExecutionResult(
                    command_id="",
                    action="type_text",
                    ok=False,
                    verified=False,
                    error_code="NO_EDITABLE_FIELD",
                    message="No text field or search box is focused on the current page.",
                    context=self.context_store.snapshot(),
                )
            await target_loc.click(timeout=4000)
            await target_loc.focus()

        if clear_first:
            await page.keyboard.press("Control+A")
            await page.keyboard.press("Backspace")

        await page.keyboard.type(text, delay=18)
        self.queue.check_interrupted()

        # Verify that the active input actually contains the dictated text
        typed_value = await page.evaluate(
            """() => {
                const el = document.activeElement;
                if (!el) return '';
                return (el.value !== undefined ? el.value : el.innerText || '').trim();
            }"""
        )
        verified = text.lower() in (typed_value or "").lower()
        self.context_store.last_search_query = text

        if submit:
            await page.keyboard.press("Enter")
            try:
                await page.wait_for_load_state("domcontentloaded", timeout=5000)
            except Exception:
                await asyncio.sleep(0.8)

        await self.sync_context()
        return ExecutionResult(
            command_id="",
            action="type_text",
            ok=True,
            verified=verified,
            message=f"Typed '{text}'{' and submitted search' if submit else ''}.",
            data={"typed": typed_value, "submitted": submit, "url": page.url},
            context=self.context_store.snapshot(),
        )

    async def submit_search(self, query: str | None = None, url: str | None = None, domain: str | None = None) -> ExecutionResult:
        if url and domain:
            open_res = await self.open_website(url, domain)
            if not open_res.ok:
                return open_res

        page = await self.get_active_page()
        await page.bring_to_front()
        self.queue.check_interrupted()

        if query:
            search_loc = await self._locate_search_input(page)
            if search_loc is None:
                return ExecutionResult(
                    command_id="",
                    action="submit_search",
                    ok=False,
                    verified=False,
                    error_code="ELEMENT_NOT_FOUND",
                    message="Could not find the search box to enter your query.",
                    context=self.context_store.snapshot(),
                )
            await search_loc.click(timeout=4000)
            await search_loc.fill(query)
            self.context_store.last_search_query = query

        prev_url = page.url
        await page.keyboard.press("Enter")
        try:
            await page.wait_for_load_state("domcontentloaded", timeout=6000)
        except Exception:
            pass
        await asyncio.sleep(0.6)
        self.queue.check_interrupted()
        await self.sync_context()

        verified = page.url != prev_url or bool(query and query.lower() in (page.url.lower() + " " + self.context_store.current_title.lower()))
        return ExecutionResult(
            command_id="",
            action="submit_search",
            ok=True,
            verified=verified,
            message=f"Submitted search{f' for {query}' if query else ''}.",
            data={"url": page.url, "title": self.context_store.current_title},
            context=self.context_store.snapshot(),
        )

    async def scroll_page(self, direction: str = "down", amount: str = "medium") -> ExecutionResult:
        page = await self.get_active_page()
        await page.bring_to_front()
        self.queue.check_interrupted()

        pixels = {"small": 350, "medium": 680, "large": 1200}.get(amount, 680)
        before_y = await page.evaluate("() => window.scrollY")

        if direction == "top":
            await page.evaluate("() => window.scrollTo({ top: 0, behavior: 'smooth' })")
        elif direction == "bottom":
            await page.evaluate("() => window.scrollTo({ top: document.body.scrollHeight, behavior: 'smooth' })")
        elif direction == "up":
            await page.evaluate("(dy) => window.scrollBy({ top: -dy, behavior: 'smooth' })", pixels)
        else:
            await page.evaluate("(dy) => window.scrollBy({ top: dy, behavior: 'smooth' })", pixels)

        await asyncio.sleep(0.35)
        after_y = await page.evaluate("() => window.scrollY")
        moved = after_y != before_y

        return ExecutionResult(
            command_id="",
            action="scroll_page",
            ok=True,
            verified=True,
            message=(
                f"Scrolled {direction}."
                if moved
                else f"Already at the {'top' if direction in {'up', 'top'} else 'bottom'} of the page."
            ),
            data={"before_y": before_y, "after_y": after_y, "moved": moved},
            context=self.context_store.snapshot(),
        )

    async def open_result(self, index: int = 1, hint: str | None = None) -> ExecutionResult:
        page = await self.get_active_page()
        await page.bring_to_front()
        self.queue.check_interrupted()

        domain = extract_canonical_domain(page.url)
        selector = "main a[href]"
        if "youtube.com" in domain:
            selector = "ytd-video-renderer a#video-title, ytd-rich-item-renderer a#video-title-link"
        elif "google." in domain:
            selector = "div#search a:has(h3)"

        locator = page.locator(selector)
        total = await locator.count()

        visible_items: list[tuple[Any, str]] = []
        for i in range(min(total, 30)):
            item = locator.nth(i)
            try:
                if await item.is_visible(timeout=250):
                    label = ((await item.inner_text()) or (await item.get_attribute("title")) or "").strip()
                    if label:
                        visible_items.append((item, label))
            except Exception:
                continue

        if not visible_items:
            return ExecutionResult(
                command_id="",
                action="open_result",
                ok=False,
                verified=False,
                error_code="NO_RESULTS",
                message="No clickable search results or videos are visible on this page.",
                context=self.context_store.snapshot(),
            )

        if index > len(visible_items):
            return ExecutionResult(
                command_id="",
                action="open_result",
                ok=False,
                verified=False,
                error_code="INDEX_OUT_OF_RANGE",
                message=f"Only {len(visible_items)} visible results found; cannot open result #{index}.",
                data={"visible_count": len(visible_items)},
                context=self.context_store.snapshot(),
            )

        target_item, target_title = visible_items[index - 1]
        prev_url = page.url
        await target_item.scroll_into_view_if_needed(timeout=3000)
        await target_item.click(timeout=5000)
        try:
            await page.wait_for_load_state("domcontentloaded", timeout=6000)
        except Exception:
            pass
        await asyncio.sleep(0.5)
        self.queue.check_interrupted()
        await self.sync_context()

        verified = page.url != prev_url
        return ExecutionResult(
            command_id="",
            action="open_result",
            ok=True,
            verified=verified,
            message=f"Opened result #{index}: {target_title[:90]}",
            data={"index": index, "title": target_title, "url": page.url},
            context=self.context_store.snapshot(),
        )

    async def switch_tab(
        self,
        index: int | None = None,
        direction: str | None = None,
        query: str | None = None,
    ) -> ExecutionResult:
        await self.ensure_started()
        pages = self._live_pages()
        if not pages:
            return ExecutionResult(
                command_id="",
                action="switch_tab",
                ok=False,
                verified=False,
                error_code="NO_TABS",
                message="No browser tabs are open.",
                context=self.context_store.snapshot(),
            )

        target_page: Page | None = None
        current_idx = pages.index(self._active_page) if self._active_page in pages else 0

        if index is not None:
            if 1 <= index <= len(pages):
                target_page = pages[index - 1]
            else:
                return ExecutionResult(
                    command_id="",
                    action="switch_tab",
                    ok=False,
                    verified=False,
                    error_code="INDEX_OUT_OF_RANGE",
                    message=f"Only {len(pages)} tab(s) open; cannot switch to tab #{index}.",
                    context=self.context_store.snapshot(),
                )
        elif query:
            q = query.lower().strip()
            matches: list[Page] = []
            for p in pages:
                try:
                    t = (await p.title()).lower()
                except Exception:
                    t = ""
                if q in (p.url or "").lower() or q in t:
                    matches.append(p)
            if len(matches) == 1:
                target_page = matches[0]
            elif len(matches) > 1:
                return ExecutionResult(
                    command_id="",
                    action="switch_tab",
                    ok=False,
                    verified=False,
                    error_code="AMBIGUOUS_TAB",
                    message=f"Multiple tabs match '{query}'. Please specify the tab number.",
                    context=self.context_store.snapshot(),
                )
            else:
                return ExecutionResult(
                    command_id="",
                    action="switch_tab",
                    ok=False,
                    verified=False,
                    error_code="TAB_NOT_FOUND",
                    message=f"No open tab matches '{query}'.",
                    context=self.context_store.snapshot(),
                )
        else:
            if direction == "previous":
                target_page = pages[(current_idx - 1) % len(pages)]
            elif direction == "last":
                target_page = pages[-1]
            else:
                target_page = pages[(current_idx + 1) % len(pages)]

        assert target_page is not None
        self._active_page = target_page
        await target_page.bring_to_front()
        await self.sync_context()

        return ExecutionResult(
            command_id="",
            action="switch_tab",
            ok=True,
            verified=True,
            message=f"Switched to tab #{self.context_store.active_tab_index}: {self.context_store.current_title}.",
            data={"active_tab_index": self.context_store.active_tab_index, "url": target_page.url},
            context=self.context_store.snapshot(),
        )

    async def close_tab(self, index: int | None = None) -> ExecutionResult:
        pages = self._live_pages()
        if not pages:
            return ExecutionResult(
                command_id="",
                action="close_tab",
                ok=False,
                verified=False,
                error_code="NO_TABS",
                message="No open browser tab to close.",
                context=self.context_store.snapshot(),
            )

        if index is not None:
            if not (1 <= index <= len(pages)):
                return ExecutionResult(
                    command_id="",
                    action="close_tab",
                    ok=False,
                    verified=False,
                    error_code="INDEX_OUT_OF_RANGE",
                    message=f"Tab #{index} does not exist.",
                    context=self.context_store.snapshot(),
                )
            target_idx = index - 1
        else:
            target_idx = pages.index(self._active_page) if self._active_page in pages else len(pages) - 1

        closing_page = pages[target_idx]
        closed_url = closing_page.url
        prev_count = len(pages)

        await closing_page.close()
        remaining = self._live_pages()
        if remaining:
            next_idx = max(0, target_idx - 1)
            self._active_page = remaining[next_idx]
            await self._active_page.bring_to_front()
        else:
            self._active_page = None

        await self.sync_context()
        verified = len(remaining) == prev_count - 1
        return ExecutionResult(
            command_id="",
            action="close_tab",
            ok=True,
            verified=verified,
            message=(
                f"Closed tab ({closed_url}). Now on {self.context_store.current_title or 'previous tab'}."
                if remaining
                else f"Closed the last open tab ({closed_url})."
            ),
            data={"closed_url": closed_url, "remaining_tabs": len(remaining)},
            context=self.context_store.snapshot(),
        )

    async def navigate_history(self, direction: str = "back") -> ExecutionResult:
        page = await self.get_active_page()
        await page.bring_to_front()
        prev_url = page.url

        if direction == "forward":
            await page.go_forward(wait_until="domcontentloaded", timeout=6000)
        else:
            await page.go_back(wait_until="domcontentloaded", timeout=6000)

        await self.sync_context()
        changed = page.url != prev_url
        return ExecutionResult(
            command_id="",
            action="navigate_history",
            ok=True,
            verified=changed,
            message=(
                f"Navigated {direction} to {self.context_store.current_title or page.url}."
                if changed
                else f"No {direction} history available on this tab."
            ),
            data={"url": page.url, "changed": changed},
            context=self.context_store.snapshot(),
        )

    async def read_page_content(self, max_chars: int = 1200) -> ExecutionResult:
        page = await self.get_active_page()
        self.queue.check_interrupted()
        text = await page.evaluate(
            """(limit) => {
                const headings = Array.from(document.querySelectorAll('h1, h2, h3'))
                    .map(el => (el.innerText || '').trim())
                    .filter(Boolean)
                    .slice(0, 8);
                const main = document.querySelector('main') || document.body;
                const bodyText = (main ? main.innerText : '').replace(/\\s+/g, ' ').trim();
                return {
                    headings,
                    excerpt: bodyText.slice(0, limit)
                };
            }""",
            max_chars,
        )
        await self.sync_context()
        return ExecutionResult(
            command_id="",
            action="read_page_content",
            ok=True,
            verified=True,
            message=f"Read visible content from {self.context_store.current_title or page.url}.",
            data={
                "title": self.context_store.current_title,
                "url": page.url,
                "headings": text.get("headings", []),
                "excerpt": text.get("excerpt", ""),
            },
            context=self.context_store.snapshot(),
        )

    async def list_tabs(self) -> ExecutionResult:
        tabs = await self.sync_context()
        return ExecutionResult(
            command_id="",
            action="list_tabs",
            target="browser",
            ok=True,
            verified=True,
            message=f"{len(tabs)} browser tab(s) currently open.",
            data={"tabs": [t.to_dict() for t in tabs]},
            context=self.context_store.snapshot(),
        )

    # ------------------------------------------------------------------
    # Verified Browser Video Search, Ranking, Playback & Controls
    # ------------------------------------------------------------------

    async def _extract_video_candidates(self, page: Page) -> list[dict[str, Any]]:
        """Extract visible video search results (title, channel, duration, URL) from YouTube or generic video sites."""
        domain = extract_canonical_domain(page.url)
        if "youtube.com" in domain:
            raw = await page.evaluate(
                """() => {
                    const out = [];
                    const renderers = document.querySelectorAll('ytd-video-renderer, ytd-rich-item-renderer');
                    for (const el of renderers) {
                        if (out.length >= 15) break;
                        const link = el.querySelector('a#video-title, a#video-title-link');
                        if (!link || !link.href) continue;
                        const rect = link.getBoundingClientRect();
                        if (rect.width === 0 || rect.height === 0) continue;
                        const title = (link.getAttribute('title') || link.innerText || '').trim();
                        if (!title) continue;
                        const channelEl = el.querySelector('ytd-channel-name a, #channel-info a, #text.ytd-channel-name');
                        const durEl = el.querySelector('span.ytd-thumbnail-overlay-time-status-renderer, badge-shape .badge-shape-wiz__text');
                        out.push({
                            title,
                            channel: channelEl ? (channelEl.innerText || '').trim() : '',
                            duration: durEl ? (durEl.innerText || '').trim() : '',
                            url: link.href,
                        });
                    }
                    return out;
                }"""
            )
            return list(raw or [])

        raw = await page.evaluate(
            """() => {
                const out = [];
                const links = document.querySelectorAll('main a[href], article a[href], a[href*="watch"], a[href*="video"]');
                const seen = new Set();
                for (const a of links) {
                    if (out.length >= 15) break;
                    if (!a.href || seen.has(a.href)) continue;
                    const rect = a.getBoundingClientRect();
                    if (rect.width === 0 || rect.height === 0) continue;
                    const title = (a.getAttribute('title') || a.innerText || '').trim();
                    if (title.length < 3) continue;
                    seen.add(a.href);
                    out.push({ title, channel: '', duration: '', url: a.href });
                }
                return out;
            }"""
        )
        return list(raw or [])

    async def _read_video_element_state(self, page: Page) -> dict[str, Any]:
        """Inspect active HTML5 <video> element state in the current page."""
        return await page.evaluate(
            """() => {
                const videos = Array.from(document.querySelectorAll('video'));
                const active = videos.find(v => v.offsetWidth > 50 && v.offsetHeight > 50) || videos[0];
                if (!active) {
                    return { hasVideo: false };
                }
                return {
                    hasVideo: true,
                    readyState: active.readyState,
                    paused: active.paused,
                    ended: active.ended,
                    currentTime: Number(active.currentTime || 0),
                    duration: Number.isFinite(active.duration) ? Number(active.duration) : null,
                    muted: Boolean(active.muted),
                    volume: Number(active.volume || 0),
                    error: active.error ? (active.error.message || ('MediaError ' + active.error.code)) : null,
                };
            }"""
        )

    async def _detect_page_playback_blocker(self, page: Page) -> tuple[str | None, str | None]:
        """Check visible player overlays and page text for paywall, DRM, login, or age restrictions."""
        try:
            text = await page.evaluate(
                """() => {
                    const selectors = [
                        '#error-screen',
                        'yt-player-error-message-renderer',
                        '.ytp-error',
                        '[role="dialog"]',
                        'main',
                    ];
                    const chunks = [];
                    for (const sel of selectors) {
                        const el = document.querySelector(sel);
                        if (el && el.innerText) chunks.push(el.innerText.slice(0, 800));
                    }
                    return chunks.join(' \\n ');
                }"""
            )
            return detect_video_blocker_text(str(text or ""))
        except Exception:
            return None, None

    async def verify_video_playback(self, sample_interval_sec: float = 0.75) -> ExecutionResult:
        """Verify that an HTML5 video element exists, is unpaused, readyState >= 2, and currentTime advances."""
        page = await self.get_active_page()
        await page.bring_to_front()
        self.queue.check_interrupted()

        blocker_code, blocker_match = await self._detect_page_playback_blocker(page)
        if blocker_code:
            return ExecutionResult(
                command_id="",
                action="video_verify_playback",
                target="browser",
                ok=False,
                verified=False,
                error_code=blocker_code,
                verification={"blocker": blocker_code, "matched_text": blocker_match},
                message=f"Video playback is blocked on this page ({blocker_code.lower().replace('_', ' ')}: '{blocker_match}').",
                data={"url": page.url, "title": self.context_store.current_title, "blocker": blocker_code},
                context=self.context_store.snapshot(),
            )

        sample_before = await self._read_video_element_state(page)
        await asyncio.sleep(max(0.25, min(sample_interval_sec, 2.0)))
        self.queue.check_interrupted()
        sample_after = await self._read_video_element_state(page)

        playing, msg, verification = evaluate_playback_samples(sample_before, sample_after)
        await self.sync_context()
        return ExecutionResult(
            command_id="",
            action="video_verify_playback",
            target="browser",
            ok=playing,
            verified=playing,
            error_code=None if playing else "PLAYBACK_NOT_STARTED",
            verification=verification,
            message=msg,
            data={"url": page.url, "title": self.context_store.current_title, "playback": verification},
            context=self.context_store.snapshot(),
        )

    async def video_search_and_rank(
        self,
        query: str,
        url: str = "https://www.youtube.com",
        domain: str = "youtube.com",
        auto_play: bool = False,
    ) -> ExecutionResult:
        """Search a video site, rank real results by title relevance, and ask if ambiguous."""
        search_res = await self.submit_search(query=query, url=url, domain=domain)
        if not search_res.ok:
            return search_res

        page = await self.get_active_page()
        self.queue.check_interrupted()

        # Wait briefly for YouTube/site result cards to populate
        try:
            if "youtube.com" in extract_canonical_domain(page.url):
                await page.wait_for_selector("ytd-video-renderer a#video-title", timeout=6000)
        except Exception:
            await asyncio.sleep(0.8)

        raw_candidates = await self._extract_video_candidates(page)
        ranked, ambiguous = rank_video_candidates(query, raw_candidates)
        top_candidates = ranked[:8]
        self.context_store.last_video_candidates = top_candidates
        await self.sync_context()

        if not top_candidates:
            return ExecutionResult(
                command_id="",
                action="video_search_and_rank",
                target="browser",
                ok=False,
                verified=False,
                error_code="NO_RESULTS",
                message=f"Could not find any playable video results for '{query}'.",
                data={"query": query, "candidates": []},
                context=self.context_store.snapshot(),
            )

        if auto_play and not ambiguous:
            play_res = await self.video_select_and_play(index=1)
            play_res.data["ranked_candidates"] = top_candidates[:5]
            return play_res

        preview_lines = [f"{c['rank']}. {c['title']}" + (f" ({c['channel']})" if c.get("channel") else "") for c in top_candidates[:4]]
        if ambiguous:
            msg = (
                f"Found multiple matching videos for '{query}'. Which one should I play? "
                + " | ".join(preview_lines)
            )
        else:
            msg = (
                f"Top match for '{query}' is #{top_candidates[0]['rank']}: {top_candidates[0]['title']}. "
                "Say play it or pick a number."
            )

        return ExecutionResult(
            command_id="",
            action="video_search_and_rank",
            target="browser",
            ok=True,
            verified=True,
            verification={"result_count": len(top_candidates), "ambiguous": ambiguous},
            message=msg,
            data={
                "query": query,
                "ambiguous": ambiguous,
                "candidates": top_candidates,
                "url": page.url,
            },
            context=self.context_store.snapshot(),
        )

    async def video_select_and_play(self, index: int = 1, title_hint: str | None = None) -> ExecutionResult:
        """Select a ranked or visible video result, trigger visible playback, and verify playback actually advances."""
        page = await self.get_active_page()
        await page.bring_to_front()
        self.queue.check_interrupted()

        candidates = list(self.context_store.last_video_candidates or [])
        if not candidates:
            extracted = await self._extract_video_candidates(page)
            if title_hint:
                candidates, _ = rank_video_candidates(title_hint, extracted)
            else:
                candidates = [
                    {**c, "rank": i}
                    for i, c in enumerate(extracted, start=1)
                ]
            self.context_store.last_video_candidates = candidates[:8]

        if not candidates:
            return ExecutionResult(
                command_id="",
                action="video_select_and_play",
                target="browser",
                ok=False,
                verified=False,
                error_code="NO_RESULTS",
                message="No video search results are available to select.",
                context=self.context_store.snapshot(),
            )

        selected: dict[str, Any] | None = None
        if title_hint:
            rescored, _ = rank_video_candidates(title_hint, candidates)
            if rescored and rescored[0]["score"] >= 0.35:
                selected = rescored[0]
        if selected is None:
            if not (1 <= index <= len(candidates)):
                return ExecutionResult(
                    command_id="",
                    action="video_select_and_play",
                    target="browser",
                    ok=False,
                    verified=False,
                    error_code="INDEX_OUT_OF_RANGE",
                    message=f"Only {len(candidates)} video result(s) found; cannot select #{index}.",
                    data={"candidate_count": len(candidates)},
                    context=self.context_store.snapshot(),
                )
            selected = candidates[index - 1]

        target_url = str(selected.get("url") or "").strip()
        target_title = str(selected.get("title") or "").strip()
        if not target_url:
            return ExecutionResult(
                command_id="",
                action="video_select_and_play",
                target="browser",
                ok=False,
                verified=False,
                error_code="INVALID_RESULT_URL",
                message=f"Selected video '{target_title}' has no navigable URL.",
                context=self.context_store.snapshot(),
            )

        await page.goto(target_url, wait_until="domcontentloaded", timeout=self.config.action_timeout_ms)
        self.queue.check_interrupted()

        try:
            await page.wait_for_selector("video", timeout=7000)
        except Exception:
            await asyncio.sleep(0.8)

        # Check for honest playback blockers first (paywall, age gate, login wall, DRM)
        blocker_code, blocker_match = await self._detect_page_playback_blocker(page)
        if blocker_code:
            await self.sync_context()
            return ExecutionResult(
                command_id="",
                action="video_select_and_play",
                target="browser",
                ok=False,
                verified=False,
                error_code=blocker_code,
                verification={"blocker": blocker_code, "matched_text": blocker_match},
                message=f"Opened '{target_title}', but playback is blocked ({blocker_code.lower().replace('_', ' ')}).",
                data={"title": target_title, "url": page.url, "blocker": blocker_code},
                context=self.context_store.snapshot(),
            )

        # Ensure playback is started if autoplay didn't begin automatically
        initial_state = await self._read_video_element_state(page)
        if initial_state.get("hasVideo") and initial_state.get("paused"):
            clicked_play = False
            for selector in (
                "button.ytp-large-play-button",
                "button.ytp-play-button",
                'button[aria-label*="Play" i]',
                '[role="button"][aria-label*="Play" i]',
            ):
                try:
                    loc = page.locator(selector).first
                    if await loc.is_visible(timeout=800):
                        await loc.click(timeout=3000)
                        clicked_play = True
                        break
                except Exception:
                    continue
            if not clicked_play:
                try:
                    await page.evaluate(
                        """async () => {
                            const v = document.querySelector('video');
                            if (v && v.paused) {
                                try { await v.play(); } catch (e) {}
                            }
                        }"""
                    )
                except Exception:
                    pass

        # Mandatory real playback verification (never claim playing if only page opened!)
        verify_res = await self.verify_video_playback(sample_interval_sec=0.8)
        await self.sync_context()

        if not verify_res.verified:
            return ExecutionResult(
                command_id="",
                action="video_select_and_play",
                target="browser",
                ok=False,
                verified=False,
                error_code=verify_res.error_code or "PLAYBACK_NOT_STARTED",
                verification=verify_res.verification,
                message=f"Opened '{target_title}', but verified playback did not start: {verify_res.message}",
                data={"title": target_title, "url": page.url, "playback": verify_res.verification},
                context=self.context_store.snapshot(),
            )

        return ExecutionResult(
            command_id="",
            action="video_select_and_play",
            target="browser",
            ok=True,
            verified=True,
            verification=verify_res.verification,
            message=f"Now playing '{target_title}' (verified active playback).",
            data={"title": target_title, "url": page.url, "playback": verify_res.verification},
            context=self.context_store.snapshot(),
        )

    async def video_control(
        self,
        command: str,
        seconds: int = 10,
        volume: int = 50,
    ) -> ExecutionResult:
        """Control an active browser video player and verify post-action state."""
        if command == "close_video_tab":
            return await self.close_tab()
        if command == "return_to_results":
            return await self.navigate_history("back")

        page = await self.get_active_page()
        await page.bring_to_front()
        self.queue.check_interrupted()

        before = await self._read_video_element_state(page)
        if not before.get("hasVideo"):
            return ExecutionResult(
                command_id="",
                action="video_control",
                target="browser",
                ok=False,
                verified=False,
                error_code="NO_VIDEO_PLAYER",
                message="No video player is active in the current browser tab.",
                context=self.context_store.snapshot(),
            )

        if command in {"play", "resume"}:
            await page.evaluate(
                """async () => {
                    const v = document.querySelector('video');
                    if (v && v.paused) { try { await v.play(); } catch (e) {} }
                }"""
            )
            verify = await self.verify_video_playback(sample_interval_sec=0.6)
            return ExecutionResult(
                command_id="",
                action="video_control",
                target="browser",
                ok=verify.ok,
                verified=verify.verified,
                error_code=verify.error_code,
                verification=verify.verification,
                message="Resumed video playback." if verify.verified else f"Could not verify resumed playback: {verify.message}",
                data={"command": command, "playback": verify.verification},
                context=self.context_store.snapshot(),
            )

        if command == "pause":
            await page.evaluate("() => { const v = document.querySelector('video'); if (v) v.pause(); }")
            await asyncio.sleep(0.15)
            after = await self._read_video_element_state(page)
            paused_ok = bool(after.get("paused", False))
            return ExecutionResult(
                command_id="",
                action="video_control",
                target="browser",
                ok=paused_ok,
                verified=paused_ok,
                error_code=None if paused_ok else "PAUSE_FAILED",
                verification={"paused": paused_ok, "current_time": after.get("currentTime")},
                message="Paused the video." if paused_ok else "Failed to pause the video.",
                data={"command": command, "playback": after},
                context=self.context_store.snapshot(),
            )

        if command in {"seek_forward", "seek_backward"}:
            delta = abs(seconds) if command == "seek_forward" else -abs(seconds)
            await page.evaluate(
                """(d) => {
                    const v = document.querySelector('video');
                    if (!v) return;
                    const dur = Number.isFinite(v.duration) ? v.duration : (v.currentTime + Math.abs(d));
                    v.currentTime = Math.max(0, Math.min(dur, v.currentTime + d));
                }""",
                delta,
            )
            await asyncio.sleep(0.2)
            after = await self._read_video_element_state(page)
            moved = abs(float(after.get("currentTime", 0)) - float(before.get("currentTime", 0))) >= 0.5
            return ExecutionResult(
                command_id="",
                action="video_control",
                target="browser",
                ok=True,
                verified=moved,
                verification={"before": before.get("currentTime"), "after": after.get("currentTime")},
                message=f"Seeked {'forward' if delta > 0 else 'backward'} by {abs(seconds)} seconds.",
                data={"command": command, "playback": after},
                context=self.context_store.snapshot(),
            )

        if command == "set_volume":
            vol_float = max(0.0, min(1.0, volume / 100.0))
            await page.evaluate(
                """(vol) => {
                    const v = document.querySelector('video');
                    if (!v) return;
                    v.muted = vol === 0;
                    v.volume = vol;
                }""",
                vol_float,
            )
            after = await self._read_video_element_state(page)
            actual_pct = round(float(after.get("volume", 0.0)) * 100)
            verified = abs(actual_pct - volume) <= 2
            return ExecutionResult(
                command_id="",
                action="video_control",
                target="browser",
                ok=True,
                verified=verified,
                verification={"volume_percent": actual_pct, "muted": after.get("muted")},
                message=f"Set video volume to {actual_pct}%.",
                data={"command": command, "volume": actual_pct},
                context=self.context_store.snapshot(),
            )

        if command == "fullscreen":
            toggled = False
            for sel in ("button.ytp-fullscreen-button", 'button[aria-label*="Full screen" i]'):
                try:
                    loc = page.locator(sel).first
                    if await loc.is_visible(timeout=800):
                        await loc.click(timeout=3000)
                        toggled = True
                        break
                except Exception:
                    continue
            if not toggled:
                await page.keyboard.press("f")
                toggled = True
            return ExecutionResult(
                command_id="",
                action="video_control",
                target="browser",
                ok=toggled,
                verified=toggled,
                verification={"fullscreen_triggered": toggled},
                message="Toggled fullscreen mode for the video player.",
                data={"command": command},
                context=self.context_store.snapshot(),
            )

        return ExecutionResult(
            command_id="",
            action="video_control",
            target="browser",
            ok=False,
            verified=False,
            error_code="UNSUPPORTED_VIDEO_COMMAND",
            message=f"Unsupported video control '{command}'.",
            context=self.context_store.snapshot(),
        )
