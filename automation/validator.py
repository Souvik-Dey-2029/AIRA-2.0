"""Strict action validation, URL sanitization, and Windows app allowlisting.

AIRA never executes arbitrary LLM-generated Python or shell code. Every
automation request must match a fixed validated action and schema here.
"""

from __future__ import annotations

import re
from enum import Enum
from typing import Any
from urllib.parse import urlparse


class ActionType(str, Enum):
    # Live Browser Control
    OPEN_WEBSITE = "open_website"
    FOCUS_SEARCH = "focus_search"
    CLICK_ELEMENT = "click_element"
    TYPE_TEXT = "type_text"
    SUBMIT_SEARCH = "submit_search"
    SCROLL_PAGE = "scroll_page"
    OPEN_RESULT = "open_result"
    SWITCH_TAB = "switch_tab"
    CLOSE_TAB = "close_tab"
    NAVIGATE_HISTORY = "navigate_history"
    READ_PAGE_CONTENT = "read_page_content"
    LIST_TABS = "list_tabs"

    # WhatsApp Automation
    WHATSAPP_OPEN = "whatsapp_open"
    WHATSAPP_OPEN_CHAT = "whatsapp_open_chat"
    WHATSAPP_READ_MESSAGES = "whatsapp_read_messages"
    WHATSAPP_PREPARE_MESSAGE = "whatsapp_prepare_message"
    WHATSAPP_CONFIRM_SEND = "whatsapp_confirm_send"

    # Windows Desktop Control
    OPEN_APP = "open_app"
    FOCUS_WINDOW = "focus_window"
    DESKTOP_SHORTCUT = "desktop_shortcut"


# Canonical site shortcuts for natural voice commands (English, Hindi, Bengali)
SITE_SHORTCUTS: dict[str, str] = {
    "youtube": "https://www.youtube.com",
    "yt": "https://www.youtube.com",
    "यूट्यूब": "https://www.youtube.com",
    "ইউটিউব": "https://www.youtube.com",
    "google": "https://www.google.com",
    "गूगल": "https://www.google.com",
    "গুগল": "https://www.google.com",
    "whatsapp": "https://web.whatsapp.com",
    "whatsapp web": "https://web.whatsapp.com",
    "व्हाट्सएप": "https://web.whatsapp.com",
    "হোয়াটসঅ্যাপ": "https://web.whatsapp.com",
    "gmail": "https://mail.google.com",
    "github": "https://github.com",
    "wikipedia": "https://www.wikipedia.org",
    "maps": "https://maps.google.com",
    "google maps": "https://maps.google.com",
    "chatgpt": "https://chatgpt.com",
    "linkedin": "https://www.linkedin.com",
    "instagram": "https://www.instagram.com",
    "x": "https://x.com",
    "twitter": "https://x.com",
    "reddit": "https://www.reddit.com",
    "netflix": "https://www.netflix.com",
    "spotify": "https://open.spotify.com",
    "amazon": "https://www.amazon.in",
    "flipkart": "https://www.flipkart.com",
}

ALLOWED_DESKTOP_APPS: dict[str, list[str]] = {
    "notepad": ["notepad.exe"],
    "calculator": ["calc.exe"],
    "calc": ["calc.exe"],
    "explorer": ["explorer.exe"],
    "file explorer": ["explorer.exe"],
    "paint": ["mspaint.exe"],
    "cmd": ["cmd.exe"],
    "terminal": ["wt.exe"],
    "vscode": ["code"],
    "vs code": ["code"],
    "chrome": ["chrome"],
    "edge": ["msedge"],
    "whatsapp": ["whatsapp:"],
    "spotify": ["spotify:"],
    "settings": ["ms-settings:"],
}

ALLOWED_SHORTCUTS: set[str] = {
    "alt+tab",
    "ctrl+c",
    "ctrl+v",
    "ctrl+z",
    "ctrl+f",
    "ctrl+l",
    "ctrl+t",
    "ctrl+w",
    "escape",
    "enter",
    "space",
    "volume_up",
    "volume_down",
    "volume_mute",
    "media_play_pause",
    "media_next",
    "media_prev",
}

CONSEQUENTIAL_ACTIONS: set[ActionType] = {
    ActionType.WHATSAPP_CONFIRM_SEND,
}


class ValidationError(ValueError):
    """Raised when an automation request fails validation."""


def normalize_website_url(raw: str) -> str:
    """Resolve natural site names or URLs to a validated https/http URL."""
    cleaned = (raw or "").strip()
    if not cleaned:
        raise ValidationError("Website name or URL is required.")

    lower = cleaned.lower().strip(" .!?/")
    if lower in SITE_SHORTCUTS:
        return SITE_SHORTCUTS[lower]

    # Strip common conversational prefixes if any slipped through
    lower_stripped = re.sub(r"^(open|go to|launch|visit)\s+", "", lower).strip()
    if lower_stripped in SITE_SHORTCUTS:
        return SITE_SHORTCUTS[lower_stripped]

    candidate = cleaned if "://" in cleaned else f"https://{cleaned}"
    parsed = urlparse(candidate)
    if parsed.scheme not in {"http", "https"}:
        raise ValidationError(f"Unsupported URL scheme '{parsed.scheme}'. Only http and https are allowed.")
    if not parsed.netloc or "." not in parsed.netloc:
        # Allow localhost only for explicit local testing
        if not parsed.netloc.startswith(("localhost", "127.0.0.1")):
            raise ValidationError(f"Could not resolve '{cleaned}' to a valid website URL.")

    return parsed.geturl()


def extract_canonical_domain(url: str) -> str:
    """Return normalized host without leading www./m. for tab reuse matching."""
    parsed = urlparse(url or "")
    host = (parsed.hostname or "").lower()
    for prefix in ("www.", "m.", "mobile."):
        if host.startswith(prefix):
            host = host[len(prefix) :]
    return host


def validate_action_request(action: str, params: dict[str, Any] | None) -> tuple[ActionType, dict[str, Any]]:
    """Validate action name and normalize parameters against fixed allowlists."""
    try:
        action_type = ActionType(action.strip().lower())
    except ValueError as exc:
        raise ValidationError(f"Unknown or disallowed automation action: '{action}'.") from exc

    raw_params = dict(params or {})
    normalized: dict[str, Any] = {}

    if action_type == ActionType.OPEN_WEBSITE:
        site = str(raw_params.get("url") or raw_params.get("site") or "").strip()
        normalized["url"] = normalize_website_url(site)
        normalized["domain"] = extract_canonical_domain(normalized["url"])

    elif action_type == ActionType.FOCUS_SEARCH:
        hint = str(raw_params.get("hint") or raw_params.get("target") or "").strip()
        if hint:
            normalized["hint"] = hint[:120]

    elif action_type == ActionType.CLICK_ELEMENT:
        target = str(raw_params.get("target") or raw_params.get("text") or "").strip()
        if not target:
            raise ValidationError("Target element description or label is required to click.")
        normalized["target"] = target[:150]
        if raw_params.get("role"):
            normalized["role"] = str(raw_params["role"]).strip().lower()[:40]

    elif action_type == ActionType.TYPE_TEXT:
        text = str(raw_params.get("text") or raw_params.get("query") or "").strip()
        if not text:
            raise ValidationError("Text to type is required.")
        normalized["text"] = text[:500]
        normalized["submit"] = bool(raw_params.get("submit", False))
        normalized["clear_first"] = bool(raw_params.get("clear_first", True))

    elif action_type == ActionType.SUBMIT_SEARCH:
        query = str(raw_params.get("query") or raw_params.get("text") or "").strip()
        if query:
            normalized["query"] = query[:500]
        site = str(raw_params.get("site") or "").strip()
        if site:
            normalized["url"] = normalize_website_url(site)
            normalized["domain"] = extract_canonical_domain(normalized["url"])

    elif action_type == ActionType.SCROLL_PAGE:
        direction = str(raw_params.get("direction") or "down").strip().lower()
        if direction not in {"down", "up", "top", "bottom"}:
            raise ValidationError("Scroll direction must be 'down', 'up', 'top', or 'bottom'.")
        amount = str(raw_params.get("amount") or "medium").strip().lower()
        if amount not in {"small", "medium", "large"}:
            amount = "medium"
        normalized["direction"] = direction
        normalized["amount"] = amount

    elif action_type == ActionType.OPEN_RESULT:
        raw_index = raw_params.get("index", 1)
        try:
            index = int(raw_index)
        except (TypeError, ValueError) as exc:
            raise ValidationError("Result index must be a positive integer (e.g. 1, 2, 3).") from exc
        if not (1 <= index <= 25):
            raise ValidationError("Result index must be between 1 and 25.")
        normalized["index"] = index
        hint = str(raw_params.get("hint") or "").strip()
        if hint:
            normalized["hint"] = hint[:120]

    elif action_type == ActionType.SWITCH_TAB:
        if raw_params.get("index") is not None:
            try:
                idx = int(raw_params["index"])
                if idx < 1:
                    raise ValidationError("Tab index must be >= 1.")
                normalized["index"] = idx
            except (TypeError, ValueError) as exc:
                raise ValidationError("Tab index must be a valid integer.") from exc
        direction = str(raw_params.get("direction") or "").strip().lower()
        if direction in {"next", "previous", "prev", "last"}:
            normalized["direction"] = "previous" if direction == "prev" else direction
        query = str(raw_params.get("query") or raw_params.get("site") or "").strip()
        if query:
            normalized["query"] = query[:120]
        if not normalized:
            normalized["direction"] = "next"

    elif action_type == ActionType.CLOSE_TAB:
        if raw_params.get("index") is not None:
            try:
                idx = int(raw_params["index"])
                if idx >= 1:
                    normalized["index"] = idx
            except (TypeError, ValueError):
                pass

    elif action_type == ActionType.NAVIGATE_HISTORY:
        direction = str(raw_params.get("direction") or "back").strip().lower()
        if direction not in {"back", "forward"}:
            raise ValidationError("Navigation direction must be 'back' or 'forward'.")
        normalized["direction"] = direction

    elif action_type == ActionType.READ_PAGE_CONTENT:
        raw_max = raw_params.get("max_chars", 1200)
        try:
            max_chars = max(200, min(int(raw_max), 4000))
        except (TypeError, ValueError):
            max_chars = 1200
        normalized["max_chars"] = max_chars

    elif action_type == ActionType.LIST_TABS:
        pass

    elif action_type == ActionType.WHATSAPP_OPEN:
        mode = str(raw_params.get("mode") or "web").strip().lower()
        normalized["mode"] = "desktop" if mode == "desktop" else "web"

    elif action_type == ActionType.WHATSAPP_OPEN_CHAT:
        contact = str(raw_params.get("contact") or raw_params.get("recipient") or "").strip()
        if not contact:
            raise ValidationError("Contact name is required to open a WhatsApp conversation.")
        normalized["contact"] = contact[:120]

    elif action_type == ActionType.WHATSAPP_READ_MESSAGES:
        try:
            limit = max(1, min(int(raw_params.get("limit", 5)), 15))
        except (TypeError, ValueError):
            limit = 5
        normalized["limit"] = limit

    elif action_type == ActionType.WHATSAPP_PREPARE_MESSAGE:
        contact = str(raw_params.get("contact") or raw_params.get("recipient") or "").strip()
        message = str(raw_params.get("message") or raw_params.get("text") or "").strip()
        if not contact:
            raise ValidationError("Recipient contact name is required.")
        if not message:
            raise ValidationError("Message text is required.")
        normalized["contact"] = contact[:120]
        normalized["message"] = message[:1000]

    elif action_type == ActionType.WHATSAPP_CONFIRM_SEND:
        conf_id = str(raw_params.get("confirmation_id") or "").strip()
        if conf_id:
            normalized["confirmation_id"] = conf_id[:80]

    elif action_type == ActionType.OPEN_APP:
        app_name = str(raw_params.get("app_name") or raw_params.get("app") or "").strip().lower()
        if app_name not in ALLOWED_DESKTOP_APPS:
            allowed = ", ".join(sorted(ALLOWED_DESKTOP_APPS.keys()))
            raise ValidationError(f"Application '{app_name}' is not in the allowed app list ({allowed}).")
        normalized["app_name"] = app_name

    elif action_type == ActionType.FOCUS_WINDOW:
        title = str(raw_params.get("title") or raw_params.get("app_name") or "").strip()
        if not title:
            raise ValidationError("Window title query is required.")
        normalized["title"] = title[:120]

    elif action_type == ActionType.DESKTOP_SHORTCUT:
        shortcut = str(raw_params.get("shortcut") or "").strip().lower()
        if shortcut not in ALLOWED_SHORTCUTS:
            raise ValidationError(f"Shortcut '{shortcut}' is not in the safe allowlist.")
        normalized["shortcut"] = shortcut

    return action_type, normalized
