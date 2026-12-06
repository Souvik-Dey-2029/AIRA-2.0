"""Strict action validation, risk-based permissions, URL sanitization, and narrow command allowlists.

AIRA never executes arbitrary LLM-generated Python, JavaScript, PowerShell, or shell code.
Every automation request must pass through this typed validator.
"""

from __future__ import annotations

import re
from enum import Enum
from typing import Any
from urllib.parse import urlparse


class PermissionTier(str, Enum):
    NORMAL = "normal"
    CONFIRMATION_REQUIRED = "confirmation_required"
    NEVER_PERMITTED = "never_permitted"


class ActionType(str, Enum):
    # Live Browser Control (Playwright)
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

    # Verified Browser Video Playback
    VIDEO_SEARCH_AND_RANK = "video_search_and_rank"
    VIDEO_SELECT_AND_PLAY = "video_select_and_play"
    VIDEO_CONTROL = "video_control"
    VIDEO_VERIFY_PLAYBACK = "video_verify_playback"

    # Windows Application Discovery & Window Management
    LIST_INSTALLED_APPS = "list_installed_apps"
    LAUNCH_APP = "launch_app"
    OPEN_APP = "open_app"  # backward-compatible alias for launch_app
    LIST_OPEN_WINDOWS = "list_open_windows"
    GET_ACTIVE_WINDOW = "get_active_window"
    FOCUS_WINDOW = "focus_window"
    MINIMIZE_WINDOW = "minimize_window"
    MAXIMIZE_WINDOW = "maximize_window"
    RESTORE_WINDOW = "restore_window"
    CLOSE_WINDOW = "close_window"
    GET_WINDOW_STATE = "get_window_state"
    DESKTOP_SHORTCUT = "desktop_shortcut"

    # WhatsApp Desktop & Web Workflows
    WHATSAPP_OPEN = "whatsapp_open"
    WHATSAPP_SEARCH_CONTACTS = "whatsapp_search_contacts"
    WHATSAPP_OPEN_CHAT = "whatsapp_open_chat"
    WHATSAPP_READ_MESSAGES = "whatsapp_read_messages"
    WHATSAPP_PREPARE_MESSAGE = "whatsapp_prepare_message"
    WHATSAPP_CONFIRM_SEND = "whatsapp_confirm_send"
    WHATSAPP_CANCEL_DRAFT = "whatsapp_cancel_draft"
    WHATSAPP_PREPARE_CALL = "whatsapp_prepare_call"
    WHATSAPP_CONFIRM_CALL = "whatsapp_confirm_call"
    WHATSAPP_CALL_CONTROL = "whatsapp_call_control"

    # Notepad & Document Writing
    NOTEPAD_OPEN = "notepad_open"
    NOTEPAD_NEW_DOCUMENT = "notepad_new_document"
    NOTEPAD_WRITE_TEXT = "notepad_write_text"
    NOTEPAD_SWITCH_TAB = "notepad_switch_tab"
    NOTEPAD_CLOSE_TAB = "notepad_close_tab"
    NOTEPAD_GET_STATE = "notepad_get_state"
    NOTEPAD_SAVE = "notepad_save"
    NOTEPAD_SAVE_AS = "notepad_save_as"
    NOTEPAD_OPEN_FILE = "notepad_open_file"

    # Cross-Application Clipboard, Antigravity & Scoped Terminal
    CLIPBOARD_TRANSFER = "clipboard_transfer"
    OPEN_ANTIGRAVITY_CLI = "open_antigravity_cli"
    OPEN_PROJECT_TERMINAL = "open_project_terminal"
    RUN_SCOPED_COMMAND = "run_scoped_command"

    # Scoped Desktop File Manager
    FILE_LIST = "file_list"
    FILE_READ = "file_read"
    FILE_SEARCH = "file_search"
    FILE_CREATE = "file_create"
    FILE_COPY = "file_copy"
    FILE_MOVE = "file_move"
    FILE_DELETE = "file_delete"
    FILE_DOWNLOAD = "file_download"

    # Experimental Call Assistant Mode (Disabled by Default)
    CALL_ASSISTANT_STATUS = "call_assistant_status"
    CALL_ASSISTANT_LIST_DEVICES = "call_assistant_list_devices"
    CALL_ASSISTANT_CONFIGURE = "call_assistant_configure"
    CALL_ASSISTANT_TEST_ROUTING = "call_assistant_test_routing"
    CALL_ASSISTANT_ENABLE = "call_assistant_enable"
    CALL_ASSISTANT_DISABLE = "call_assistant_disable"
    CALL_ASSISTANT_CONSENT = "call_assistant_consent"


PERMISSION_TIERS: dict[ActionType, PermissionTier] = {
    ActionType.WHATSAPP_CONFIRM_SEND: PermissionTier.CONFIRMATION_REQUIRED,
    ActionType.WHATSAPP_CONFIRM_CALL: PermissionTier.CONFIRMATION_REQUIRED,
    ActionType.FILE_DELETE: PermissionTier.CONFIRMATION_REQUIRED,
    ActionType.RUN_SCOPED_COMMAND: PermissionTier.CONFIRMATION_REQUIRED,
}


def get_permission_tier(action_type: ActionType) -> PermissionTier:
    return PERMISSION_TIERS.get(action_type, PermissionTier.NORMAL)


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
    "vimeo": "https://vimeo.com",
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
    "windows terminal": ["wt.exe"],
    "vscode": ["code"],
    "vs code": ["code"],
    "visual studio code": ["code"],
    "antigravity": ["antigravity"],
    "chrome": ["chrome"],
    "google chrome": ["chrome"],
    "edge": ["msedge"],
    "microsoft edge": ["msedge"],
    "whatsapp": ["whatsapp:"],
    "whatsapp desktop": ["whatsapp:"],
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
    "ctrl+n",
    "ctrl+s",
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

# Strictly allowlisted developer commands (never arbitrary shell strings!)
ALLOWED_SCOPED_COMMANDS: dict[str, dict[str, Any]] = {
    "git_status": {"argv": ["git", "status", "-sb"], "mutates_state": False},
    "git_branch": {"argv": ["git", "branch", "--show-current"], "mutates_state": False},
    "node_version": {"argv": ["node", "--version"], "mutates_state": False},
    "python_version": {"argv": ["python", "--version"], "mutates_state": False},
    "npm_test": {"argv": ["npm", "test"], "mutates_state": True},
    "npm_build": {"argv": ["npm", "run", "build"], "mutates_state": True},
    "npm_dev": {"argv": ["npm", "run", "dev"], "mutates_state": True},
}

VIDEO_CONTROL_COMMANDS: set[str] = {
    "play",
    "pause",
    "resume",
    "seek_forward",
    "seek_backward",
    "set_volume",
    "fullscreen",
    "return_to_results",
    "close_video_tab",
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

    lower_stripped = re.sub(r"^(open|go to|launch|visit)\s+", "", lower).strip()
    if lower_stripped in SITE_SHORTCUTS:
        return SITE_SHORTCUTS[lower_stripped]

    candidate = cleaned if "://" in cleaned else f"https://{cleaned}"
    parsed = urlparse(candidate)
    if parsed.scheme not in {"http", "https"}:
        raise ValidationError(f"Unsupported URL scheme '{parsed.scheme}'. Only http and https are allowed.")
    if not parsed.netloc or "." not in parsed.netloc:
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


def _safe_int(val: Any, default: int, min_val: int, max_val: int, label: str) -> int:
    if val is None:
        return default
    try:
        parsed = int(val)
    except (TypeError, ValueError) as exc:
        raise ValidationError(f"{label} must be an integer.") from exc
    if not (min_val <= parsed <= max_val):
        raise ValidationError(f"{label} must be between {min_val} and {max_val}.")
    return parsed


def validate_action_request(action: str, params: dict[str, Any] | None) -> tuple[ActionType, dict[str, Any]]:
    """Validate action name and normalize parameters against fixed allowlists."""
    try:
        action_type = ActionType(action.strip().lower())
    except ValueError as exc:
        raise ValidationError(f"Unknown or disallowed automation action: '{action}'.") from exc

    raw = dict(params or {})
    norm: dict[str, Any] = {}

    # ---- Browser Actions ----
    if action_type == ActionType.OPEN_WEBSITE:
        site = str(raw.get("url") or raw.get("site") or "").strip()
        norm["url"] = normalize_website_url(site)
        norm["domain"] = extract_canonical_domain(norm["url"])

    elif action_type == ActionType.FOCUS_SEARCH:
        hint = str(raw.get("hint") or raw.get("target") or "").strip()
        if hint:
            norm["hint"] = hint[:120]

    elif action_type == ActionType.CLICK_ELEMENT:
        target = str(raw.get("target") or raw.get("text") or "").strip()
        if not target:
            raise ValidationError("Target element description or label is required to click.")
        norm["target"] = target[:150]
        if raw.get("role"):
            norm["role"] = str(raw["role"]).strip().lower()[:40]

    elif action_type == ActionType.TYPE_TEXT:
        text = str(raw.get("text") or raw.get("query") or "").strip()
        if not text:
            raise ValidationError("Text to type is required.")
        norm["text"] = text[:1000]
        norm["submit"] = bool(raw.get("submit", False))
        norm["clear_first"] = bool(raw.get("clear_first", True))

    elif action_type == ActionType.SUBMIT_SEARCH:
        query = str(raw.get("query") or raw.get("text") or "").strip()
        if query:
            norm["query"] = query[:500]
        site = str(raw.get("site") or "").strip()
        if site:
            norm["url"] = normalize_website_url(site)
            norm["domain"] = extract_canonical_domain(norm["url"])

    elif action_type == ActionType.SCROLL_PAGE:
        direction = str(raw.get("direction") or "down").strip().lower()
        if direction not in {"down", "up", "top", "bottom"}:
            raise ValidationError("Scroll direction must be 'down', 'up', 'top', or 'bottom'.")
        amount = str(raw.get("amount") or "medium").strip().lower()
        norm["direction"] = direction
        norm["amount"] = amount if amount in {"small", "medium", "large"} else "medium"

    elif action_type == ActionType.OPEN_RESULT:
        norm["index"] = _safe_int(raw.get("index", 1), 1, 1, 25, "Result index")
        hint = str(raw.get("hint") or "").strip()
        if hint:
            norm["hint"] = hint[:120]

    elif action_type == ActionType.SWITCH_TAB:
        if raw.get("index") is not None:
            norm["index"] = _safe_int(raw.get("index"), 1, 1, 100, "Tab index")
        direction = str(raw.get("direction") or "").strip().lower()
        if direction in {"next", "previous", "prev", "last"}:
            norm["direction"] = "previous" if direction == "prev" else direction
        query = str(raw.get("query") or raw.get("site") or "").strip()
        if query:
            norm["query"] = query[:120]
        if not norm:
            norm["direction"] = "next"

    elif action_type == ActionType.CLOSE_TAB:
        if raw.get("index") is not None:
            norm["index"] = _safe_int(raw.get("index"), 1, 1, 100, "Tab index")

    elif action_type == ActionType.NAVIGATE_HISTORY:
        direction = str(raw.get("direction") or "back").strip().lower()
        if direction not in {"back", "forward"}:
            raise ValidationError("Navigation direction must be 'back' or 'forward'.")
        norm["direction"] = direction

    elif action_type == ActionType.READ_PAGE_CONTENT:
        norm["max_chars"] = _safe_int(raw.get("max_chars", 1200), 1200, 200, 4000, "max_chars")

    elif action_type == ActionType.LIST_TABS:
        pass

    # ---- Verified Video Playback Actions ----
    elif action_type == ActionType.VIDEO_SEARCH_AND_RANK:
        query = str(raw.get("query") or raw.get("text") or raw.get("title") or "").strip()
        if not query:
            raise ValidationError("Video title or search query is required.")
        norm["query"] = query[:300]
        site = str(raw.get("site") or "youtube").strip()
        norm["url"] = normalize_website_url(site)
        norm["domain"] = extract_canonical_domain(norm["url"])
        norm["auto_play"] = bool(raw.get("auto_play", False))

    elif action_type == ActionType.VIDEO_SELECT_AND_PLAY:
        norm["index"] = _safe_int(raw.get("index", 1), 1, 1, 25, "Video index")
        title_hint = str(raw.get("title") or raw.get("hint") or "").strip()
        if title_hint:
            norm["title_hint"] = title_hint[:200]

    elif action_type == ActionType.VIDEO_CONTROL:
        command = str(raw.get("command") or raw.get("control") or "").strip().lower()
        if command not in VIDEO_CONTROL_COMMANDS:
            raise ValidationError(f"Unsupported video control '{command}'.")
        norm["command"] = command
        if raw.get("seconds") is not None:
            norm["seconds"] = _safe_int(raw.get("seconds"), 10, 1, 600, "seconds")
        if raw.get("volume") is not None:
            norm["volume"] = _safe_int(raw.get("volume"), 50, 0, 100, "volume")

    elif action_type == ActionType.VIDEO_VERIFY_PLAYBACK:
        pass

    # ---- Windows App & Window Management ----
    elif action_type == ActionType.LIST_INSTALLED_APPS:
        q = str(raw.get("query") or "").strip()
        if q:
            norm["query"] = q[:100]

    elif action_type in {ActionType.LAUNCH_APP, ActionType.OPEN_APP}:
        app_name = str(raw.get("app_name") or raw.get("app") or raw.get("name") or "").strip()
        if not app_name:
            raise ValidationError("Application name is required.")
        # Reject shell metacharacters so app names can never smuggle commands
        if re.search(r"[;&|`$<>]", app_name) or " -c " in app_name.lower() or " /c " in app_name.lower():
            raise ValidationError(f"Invalid characters in application name '{app_name}'.")
        norm["app_name"] = app_name[:120]

    elif action_type in {ActionType.LIST_OPEN_WINDOWS, ActionType.GET_ACTIVE_WINDOW}:
        pass

    elif action_type in {
        ActionType.FOCUS_WINDOW,
        ActionType.MINIMIZE_WINDOW,
        ActionType.MAXIMIZE_WINDOW,
        ActionType.RESTORE_WINDOW,
        ActionType.CLOSE_WINDOW,
        ActionType.GET_WINDOW_STATE,
    }:
        title = str(raw.get("title") or raw.get("app_name") or raw.get("target") or "").strip()
        if title:
            norm["title"] = title[:150]
        if raw.get("handle") is not None:
            norm["handle"] = _safe_int(raw.get("handle"), 0, 1, 2**31 - 1, "Window handle")
        if action_type == ActionType.FOCUS_WINDOW and not norm:
            raise ValidationError("Window title or application name is required to focus a window.")

    elif action_type == ActionType.DESKTOP_SHORTCUT:
        shortcut = str(raw.get("shortcut") or "").strip().lower()
        if shortcut not in ALLOWED_SHORTCUTS:
            raise ValidationError(f"Shortcut '{shortcut}' is not in the safe allowlist.")
        norm["shortcut"] = shortcut

    # ---- WhatsApp Desktop & Web Workflows ----
    elif action_type == ActionType.WHATSAPP_OPEN:
        # "auto" prefers Desktop if installed; "desktop" strictly requires Desktop; "web" opens Browser Web
        mode = str(raw.get("mode") or "auto").strip().lower()
        norm["mode"] = mode if mode in {"auto", "desktop", "web"} else "auto"

    elif action_type == ActionType.WHATSAPP_SEARCH_CONTACTS:
        query = str(raw.get("contact") or raw.get("query") or raw.get("recipient") or "").strip()
        if not query:
            raise ValidationError("Contact name is required to search WhatsApp.")
        norm["contact"] = query[:120]
        mode = str(raw.get("mode") or "auto").strip().lower()
        norm["mode"] = mode if mode in {"auto", "desktop", "web"} else "auto"

    elif action_type == ActionType.WHATSAPP_OPEN_CHAT:
        contact = str(raw.get("contact") or raw.get("recipient") or "").strip()
        if not contact:
            raise ValidationError("Contact name is required to open a WhatsApp conversation.")
        norm["contact"] = contact[:120]
        if raw.get("selection_index") is not None:
            norm["selection_index"] = _safe_int(raw.get("selection_index"), 1, 1, 20, "selection_index")
        mode = str(raw.get("mode") or "auto").strip().lower()
        norm["mode"] = mode if mode in {"auto", "desktop", "web"} else "auto"

    elif action_type == ActionType.WHATSAPP_READ_MESSAGES:
        norm["limit"] = _safe_int(raw.get("limit", 5), 5, 1, 15, "limit")
        mode = str(raw.get("mode") or "auto").strip().lower()
        norm["mode"] = mode if mode in {"auto", "desktop", "web"} else "auto"

    elif action_type == ActionType.WHATSAPP_PREPARE_MESSAGE:
        contact = str(raw.get("contact") or raw.get("recipient") or "").strip()
        message = str(raw.get("message") or raw.get("text") or "").strip()
        if not contact:
            raise ValidationError("Recipient contact name is required.")
        if not message:
            raise ValidationError("Message text is required.")
        norm["contact"] = contact[:120]
        norm["message"] = message[:1500]
        mode = str(raw.get("mode") or "auto").strip().lower()
        norm["mode"] = mode if mode in {"auto", "desktop", "web"} else "auto"

    elif action_type == ActionType.WHATSAPP_CONFIRM_SEND:
        conf_id = str(raw.get("confirmation_id") or "").strip()
        if conf_id:
            norm["confirmation_id"] = conf_id[:80]

    elif action_type == ActionType.WHATSAPP_CANCEL_DRAFT:
        norm["clear_composer"] = bool(raw.get("clear_composer", False))

    elif action_type == ActionType.WHATSAPP_PREPARE_CALL:
        contact = str(raw.get("contact") or raw.get("recipient") or "").strip()
        if not contact:
            raise ValidationError("Contact name is required to prepare a WhatsApp call.")
        call_type = str(raw.get("call_type") or "voice").strip().lower()
        norm["contact"] = contact[:120]
        norm["call_type"] = "video" if call_type == "video" else "voice"

    elif action_type == ActionType.WHATSAPP_CONFIRM_CALL:
        conf_id = str(raw.get("confirmation_id") or "").strip()
        if conf_id:
            norm["confirmation_id"] = conf_id[:80]

    elif action_type == ActionType.WHATSAPP_CALL_CONTROL:
        cmd = str(raw.get("command") or raw.get("control") or "status").strip().lower()
        if cmd not in {"mute", "unmute", "speaker", "end", "status"}:
            raise ValidationError(f"Unsupported WhatsApp call control '{cmd}'.")
        norm["command"] = cmd

    # ---- Notepad & Document Writing ----
    elif action_type in {ActionType.NOTEPAD_OPEN, ActionType.NOTEPAD_NEW_DOCUMENT, ActionType.NOTEPAD_GET_STATE}:
        pass

    elif action_type == ActionType.NOTEPAD_WRITE_TEXT:
        mode = str(raw.get("mode") or "insert").strip().lower()
        if mode not in {"insert", "replace", "append", "clear"}:
            raise ValidationError("Notepad write mode must be 'insert', 'replace', 'append', or 'clear'.")
        text = str(raw.get("text") or raw.get("content") or "")
        if mode != "clear" and not text.strip():
            raise ValidationError("Text content is required for Notepad.")
        norm["mode"] = mode
        norm["text"] = text[:50000]
        norm["new_document"] = bool(raw.get("new_document", False))

    elif action_type == ActionType.NOTEPAD_SWITCH_TAB:
        if raw.get("index") is not None:
            norm["index"] = _safe_int(raw.get("index"), 1, 1, 50, "Tab index")
        title = str(raw.get("title") or "").strip()
        if title:
            norm["title"] = title[:120]

    elif action_type == ActionType.NOTEPAD_CLOSE_TAB:
        if raw.get("index") is not None:
            norm["index"] = _safe_int(raw.get("index"), 1, 1, 50, "Tab index")
        norm["discard_unsaved"] = bool(raw.get("discard_unsaved", False))

    elif action_type in {ActionType.NOTEPAD_SAVE, ActionType.NOTEPAD_SAVE_AS}:
        filename = str(raw.get("filename") or raw.get("name") or "").strip()
        folder = str(raw.get("folder") or raw.get("location") or "Desktop").strip()
        if not filename:
            raise ValidationError("Filename is required to save the Notepad document.")
        norm["filename"] = filename[:160]
        norm["folder"] = folder[:260]

    elif action_type == ActionType.NOTEPAD_OPEN_FILE:
        path = str(raw.get("path") or raw.get("filename") or "").strip()
        if not path:
            raise ValidationError("File path is required to open in Notepad.")
        norm["path"] = path[:400]
        folder = str(raw.get("folder") or "").strip()
        if folder:
            norm["folder"] = folder[:260]

    # ---- Cross-Application Clipboard & Scoped CLI/Terminal ----
    elif action_type == ActionType.CLIPBOARD_TRANSFER:
        target_app = str(raw.get("target_app") or raw.get("destination") or "").strip()
        if not target_app:
            raise ValidationError("Destination application is required for clipboard transfer.")
        norm["target_app"] = target_app[:120]
        if raw.get("text") is not None:
            norm["text"] = str(raw.get("text"))[:20000]
        if raw.get("source_app"):
            norm["source_app"] = str(raw.get("source_app")).strip()[:120]
        norm["preview_only"] = bool(raw.get("preview_only", False))

    elif action_type == ActionType.OPEN_ANTIGRAVITY_CLI:
        wd = str(raw.get("working_dir") or "").strip()
        if wd:
            norm["working_dir"] = wd[:300]

    elif action_type == ActionType.OPEN_PROJECT_TERMINAL:
        wd = str(raw.get("working_dir") or raw.get("folder") or "").strip()
        if not wd:
            raise ValidationError("An explicit working directory is required to open a project terminal.")
        norm["working_dir"] = wd[:300]

    elif action_type == ActionType.RUN_SCOPED_COMMAND:
        cmd_id = str(raw.get("command_key") or raw.get("command") or "").strip().lower()
        if cmd_id not in ALLOWED_SCOPED_COMMANDS:
            allowed = ", ".join(sorted(ALLOWED_SCOPED_COMMANDS.keys()))
            raise ValidationError(f"Command '{cmd_id}' is not in the narrow safe allowlist ({allowed}).")
        wd = str(raw.get("working_dir") or "").strip()
        if not wd:
            raise ValidationError("An explicit working directory is required.")
        norm["command_key"] = cmd_id
        norm["working_dir"] = wd[:300]

    # ---- Scoped Desktop File Manager ----
    elif action_type == ActionType.FILE_LIST:
        norm["folder"] = str(raw.get("folder") or raw.get("path") or "Desktop").strip()[:300]

    elif action_type == ActionType.FILE_READ:
        path = str(raw.get("path") or raw.get("filename") or "").strip()
        if not path:
            raise ValidationError("File path is required.")
        norm["path"] = path[:400]
        if raw.get("folder"):
            norm["folder"] = str(raw.get("folder")).strip()[:300]
        norm["max_chars"] = _safe_int(raw.get("max_chars", 4000), 4000, 100, 20000, "max_chars")

    elif action_type == ActionType.FILE_SEARCH:
        query = str(raw.get("query") or "").strip()
        if not query:
            raise ValidationError("Search query is required.")
        norm["query"] = query[:120]
        norm["folder"] = str(raw.get("folder") or "Documents").strip()[:300]

    elif action_type == ActionType.FILE_CREATE:
        filename = str(raw.get("filename") or raw.get("path") or "").strip()
        if not filename:
            raise ValidationError("Filename is required.")
        norm["filename"] = filename[:200]
        norm["folder"] = str(raw.get("folder") or "Documents").strip()[:300]
        norm["content"] = str(raw.get("content") or raw.get("text") or "")[:50000]

    elif action_type in {ActionType.FILE_COPY, ActionType.FILE_MOVE}:
        source = str(raw.get("source") or "").strip()
        destination = str(raw.get("destination") or "").strip()
        if not source or not destination:
            raise ValidationError("Both source and destination paths are required.")
        norm["source"] = source[:400]
        norm["destination"] = destination[:400]

    elif action_type == ActionType.FILE_DELETE:
        path = str(raw.get("path") or "").strip()
        if not path:
            raise ValidationError("File path is required to delete.")
        norm["path"] = path[:400]
        if raw.get("folder"):
            norm["folder"] = str(raw.get("folder")).strip()[:300]

    elif action_type == ActionType.FILE_DOWNLOAD:
        url = normalize_website_url(str(raw.get("url") or "").strip())
        norm["url"] = url
        if raw.get("filename"):
            norm["filename"] = str(raw.get("filename")).strip()[:180]
        if raw.get("folder"):
            norm["folder"] = str(raw.get("folder")).strip()[:260]

    # ---- Experimental Call Assistant Mode ----
    elif action_type in {
        ActionType.CALL_ASSISTANT_STATUS,
        ActionType.CALL_ASSISTANT_LIST_DEVICES,
        ActionType.CALL_ASSISTANT_TEST_ROUTING,
        ActionType.CALL_ASSISTANT_ENABLE,
        ActionType.CALL_ASSISTANT_DISABLE,
    }:
        pass

    elif action_type == ActionType.CALL_ASSISTANT_CONFIGURE:
        if raw.get("input_device"):
            norm["input_device"] = str(raw.get("input_device")).strip()[:160]
        if raw.get("output_device"):
            norm["output_device"] = str(raw.get("output_device")).strip()[:160]
        if raw.get("virtual_mic_device"):
            norm["virtual_mic_device"] = str(raw.get("virtual_mic_device")).strip()[:160]
        if raw.get("echo_cancellation") is not None:
            norm["echo_cancellation"] = bool(raw.get("echo_cancellation"))
        if raw.get("vad_enabled") is not None:
            norm["vad_enabled"] = bool(raw.get("vad_enabled"))

    elif action_type == ActionType.CALL_ASSISTANT_CONSENT:
        norm["consented"] = bool(raw.get("consented", False))
        if raw.get("participant_response"):
            norm["participant_response"] = str(raw.get("participant_response")).strip()[:200]

    return action_type, norm
