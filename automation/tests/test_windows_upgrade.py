"""Comprehensive automated test suite for AIRA Windows Desktop Automation Upgrade.

Covers all 14 required test areas cleanly using deterministic in-process OS/UIA/Audio/Video
doubles alongside real filesystem, secret-file, queue, and validator tests.
"""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any

from automation.browser_controller import (
    detect_video_blocker_text,
    evaluate_playback_samples,
    rank_video_candidates,
    score_video_candidate,
)
from automation.call_assistant import DISCLOSURE_MESSAGE, AudioDeviceInfo, CallAssistantMode
from automation.command_queue import ExecutionResult
from automation.config import AutomationConfig, load_or_create_local_bridge_secret, verify_local_token
from automation.context_store import ExecutionContextStore
from automation.engine import AutomationEngine
from automation.file_manager import DesktopFileManager
from automation.logging_utils import redact_sensitive
from automation.notepad_controller import NotepadController
from automation.whatsapp_desktop import (
    ContactCandidate,
    WhatsAppDesktopAdapter,
    mask_phone_number,
)
from automation.windows_apps import InstalledApp, WindowInfo, WindowsAppManager


class _FakeWindowsBackend:
    """Deterministic Windows OS/UIA/Win32 backend double for cross-platform automated verification."""

    def __init__(self, installed_apps: list[InstalledApp] | None = None) -> None:
        self.is_windows = True
        self._installed: list[InstalledApp] = list(
            installed_apps
            if installed_apps is not None
            else [
                InstalledApp("Notepad", "notepad", "known_path", r"C:\Windows\System32\notepad.exe", "executable"),
                InstalledApp("WhatsApp", "whatsapp", "packaged_app", r"shell:AppsFolder\5319275A.WhatsAppDesktop", "aumid"),
                InstalledApp("Antigravity", "antigravity", "known_path", r"C:\Users\Souvik\AppData\Local\Programs\Antigravity\Antigravity.exe", "executable"),
                InstalledApp("Google Chrome", "google chrome", "registry", r"C:\Program Files\Google\Chrome\Application\chrome.exe", "executable"),
            ]
        )
        self._windows: list[WindowInfo] = []
        self._next_handle = 1001
        self._clipboard: str = ""
        self.paste_history: list[tuple[str, str]] = []

    def discover_installed_apps(self) -> list[InstalledApp]:
        return list(self._installed)

    def launch_installed_app(self, app: InstalledApp) -> tuple[bool, str]:
        for w in self._windows:
            w.is_active = False
        existing = next((w for w in self._windows if app.name.lower() in w.title.lower()), None)
        if existing:
            existing.is_active = True
            existing.state = "normal"
            return True, f"Focused {app.name}"
        win = WindowInfo(
            handle=self._next_handle,
            title=f"{app.name} - Untitled" if app.name.lower() == "notepad" else app.name,
            app_name=app.name,
            process_id=4000 + self._next_handle,
            state="normal",
            is_active=True,
            backend="uia",
        )
        self._next_handle += 1
        self._windows.append(win)
        return True, f"Launched {app.name}"

    def list_open_windows(self) -> list[WindowInfo]:
        return list(self._windows)

    def _find_window(self, title: str | None = None, handle: int | None = None) -> tuple[Any | None, WindowInfo | None]:
        for w in self._windows:
            if handle is not None and w.handle == handle:
                return w, w
            if title and (title.lower() in w.title.lower() or title.lower() in w.app_name.lower()):
                return w, w
        return None, None

    def focus_window(self, title: str | None = None, handle: int | None = None) -> tuple[bool, WindowInfo | None, str]:
        _, match = self._find_window(title=title, handle=handle)
        if not match:
            return False, None, f"Window '{title or handle}' not found."
        for w in self._windows:
            w.is_active = False
        match.is_active = True
        if match.state == "minimized":
            match.state = "normal"
        return True, match, f"Focused {match.title}."

    def set_window_state(
        self, verb: str, title: str | None = None, handle: int | None = None
    ) -> tuple[bool, WindowInfo | None, str]:
        _, match = self._find_window(title=title, handle=handle)
        if not match:
            return False, None, f"Window '{title or handle}' not found."
        if verb == "minimize":
            match.state = "minimized"
            match.is_active = False
            return True, match, f"Minimized {match.title}."
        if verb == "maximize":
            match.state = "maximized"
            match.is_active = True
            return True, match, f"Maximized {match.title}."
        if verb == "restore":
            match.state = "normal"
            match.is_active = True
            return True, match, f"Restored {match.title}."
        if verb == "close":
            self._windows = [w for w in self._windows if w.handle != match.handle]
            return True, match, f"Closed {match.title}."
        return False, match, f"Unsupported verb {verb}"

    def inspect_uia_snapshot(self, title: str | None = None) -> dict[str, Any]:
        return {"window": title or "", "backend": "uia", "controls": ["Edit", "Button"]}

    def read_clipboard(self) -> str:
        return self._clipboard

    def write_clipboard(self, text: str) -> bool:
        self._clipboard = text
        return True

    def paste_into_active_window(self) -> bool:
        active = next((w for w in self._windows if w.is_active), None)
        if not active:
            return False
        self.paste_history.append((active.title, self._clipboard))
        return True


class _FakeWhatsAppDesktopDriver:
    """Deterministic WhatsApp Desktop UIA driver double covering search, disambiguation, drafting, sending, and calls."""

    def __init__(self, windows: WindowsAppManager, installed: bool = True, logged_in: bool = True) -> None:
        self.windows = windows
        self._installed = installed
        self._logged_in = logged_in
        self.contacts: list[ContactCandidate] = [
            ContactCandidate("Rahul Sharma", mask_phone_number("+919876543210"), "personal", "Personal chat"),
            ContactCandidate("Rahul Verma", mask_phone_number("+919811112233"), "personal", "Personal chat"),
            ContactCandidate("Rahul Family Group", "", "group", "Group chat"),
            ContactCandidate("Priya Sen", mask_phone_number("+919900001122"), "personal", "Personal chat"),
        ]
        self.active_header = ""
        self.active_chat_type = "personal"
        self.composer_text = ""
        self.sent_messages: list[tuple[str, str]] = []
        self.calls_started: list[tuple[str, str]] = []
        self.call_state = "idle"
        self.recent_messages: list[dict[str, str]] = [{"text": "Hey, reached home safely!"}]

    def is_installed(self) -> bool:
        return self._installed

    def detect_session_state(self) -> dict[str, Any]:
        if not self._logged_in:
            return {"ready": False, "state": "login_required", "window_title": "WhatsApp"}
        return {"ready": True, "state": "ready", "window_title": "WhatsApp"}

    def search_contacts(self, query: str) -> list[ContactCandidate]:
        q = query.lower().strip()
        return [c for c in self.contacts if q in c.name.lower()]

    def open_chat(self, contact: ContactCandidate) -> tuple[bool, str, str]:
        self.active_header = contact.name
        self.active_chat_type = contact.chat_type
        return True, contact.name, contact.chat_type

    def read_active_header(self) -> tuple[str, str]:
        return self.active_header, self.active_chat_type

    def write_composer(self, message: str) -> tuple[bool, str]:
        self.composer_text = message
        return True, self.composer_text

    def clear_composer(self) -> bool:
        self.composer_text = ""
        return True

    def send_current_message(self, expected_message: str) -> bool:
        if not self.active_header:
            return False
        self.sent_messages.append((self.active_header, expected_message))
        self.recent_messages.append({"text": expected_message})
        self.composer_text = ""
        return True

    def read_recent_messages(self, limit: int = 5) -> list[dict[str, str]]:
        return self.recent_messages[-limit:]

    def start_call(self, call_type: str = "voice") -> tuple[bool, str]:
        if not self.active_header:
            return False, "failed"
        self.calls_started.append((self.active_header, call_type))
        self.call_state = "ringing"
        return True, "ringing"

    def control_call(self, command: str) -> tuple[bool, str]:
        if command == "status":
            return True, self.call_state
        if command == "end":
            self.call_state = "ended"
            return True, "ended"
        if command in {"mute", "unmute", "speaker"}:
            self.call_state = f"connected:{command}"
            return True, command
        return False, "unavailable"


class _FakeAudioBackend:
    def __init__(self, available: bool = True) -> None:
        self._available = available
        self._devices = [
            AudioDeviceInfo(0, "Realtek Microphone Array", 2, 0),
            AudioDeviceInfo(1, "Realtek Speakers", 0, 2),
            AudioDeviceInfo(2, "CABLE Input (VB-Audio Virtual Cable)", 0, 2, is_virtual=True),
            AudioDeviceInfo(3, "CABLE Output (VB-Audio Virtual Cable)", 2, 0, is_virtual=True),
        ]

    @property
    def is_available(self) -> bool:
        return self._available

    def list_devices(self) -> list[AudioDeviceInfo]:
        return list(self._devices) if self._available else []

    def probe_routing(
        self, input_device: str, output_device: str, virtual_mic_device: str | None
    ) -> tuple[bool, str, dict[str, Any]]:
        if not self._available:
            return False, "Audio backend unavailable.", {}
        in_ok = any(input_device.lower() in d.name.lower() and d.max_input_channels > 0 for d in self._devices)
        out_ok = any(output_device.lower() in d.name.lower() and d.max_output_channels > 0 for d in self._devices)
        vm_ok = True if not virtual_mic_device else any(virtual_mic_device.lower() in d.name.lower() for d in self._devices)
        if in_ok and out_ok and vm_ok:
            return True, "Routing check passed.", {"input_found": True, "output_found": True, "virtual_mic_found": vm_ok}
        return False, "Configured audio device not found.", {"input_found": in_ok, "output_found": out_ok, "virtual_mic_found": vm_ok}


class _FakeVideoBrowser:
    """Browser double testing video search, ranking, ambiguity, verified playback, blockers, and controls."""

    def __init__(self, context_store: ExecutionContextStore) -> None:
        self.context_store = context_store
        self.is_available = True
        self.is_running = True
        self.web_opened_urls: list[str] = []
        self.video_state = {
            "hasVideo": True,
            "readyState": 4,
            "paused": False,
            "currentTime": 1.2,
            "duration": 240.0,
            "muted": False,
            "volume": 0.6,
            "error": None,
        }
        self.playback_advances = True
        self.blocker_text = ""

    async def shutdown(self) -> None:
        pass

    async def get_active_page(self) -> Any:
        class _FakeLoc:
            first = None
            async def is_visible(self, timeout: int = 1000) -> bool:
                return True
        class _FakePage:
            url = "https://web.whatsapp.com"
            def locator(self, _sel: str) -> Any:
                loc = _FakeLoc()
                loc.first = loc
                return loc
        return _FakePage()

    async def open_website(self, url: str, domain: str) -> ExecutionResult:
        self.web_opened_urls.append(url)
        return ExecutionResult(command_id="", action="open_website", target=domain, ok=True, verified=True, message=f"Opened {domain}.", data={"url": url})

    async def video_search_and_rank(self, query: str, url: str, domain: str, auto_play: bool = False) -> ExecutionResult:
        raw = [
            {"title": "Tum Hi Ho - Aashiqui 2 Full Song Arijit Singh", "channel": "T-Series", "duration": "4:22", "url": "https://www.youtube.com/watch?v=tumhiho"},
            {"title": "Arijit Singh Top 20 Romantic Songs Jukebox", "channel": "T-Series", "duration": "54:10", "url": "https://www.youtube.com/watch?v=jukebox"},
            {"title": "Tum Hi Ho Acoustic Cover", "channel": "Indie Cover", "duration": "3:45", "url": "https://www.youtube.com/watch?v=cover"},
        ]
        if query.lower() == "lofi beats":
            raw = [
                {"title": "Lofi Beats to Relax and Study", "channel": "Chilled", "duration": "1:00:00", "url": "https://www.youtube.com/watch?v=lofi1"},
                {"title": "Lofi Beats to Study and Chill", "channel": "Beats", "duration": "1:02:00", "url": "https://www.youtube.com/watch?v=lofi2"},
            ]
        ranked, ambiguous = rank_video_candidates(query, raw)
        self.context_store.last_video_candidates = ranked
        if auto_play and not ambiguous:
            return await self.video_select_and_play(index=1)
        return ExecutionResult(
            command_id="",
            action="video_search_and_rank",
            target="browser",
            ok=True,
            verified=True,
            message="Ranked candidates.",
            verification={"ambiguous": ambiguous, "result_count": len(ranked)},
            data={"ambiguous": ambiguous, "candidates": ranked},
        )

    async def verify_video_playback(self) -> ExecutionResult:
        b_code, b_match = detect_video_blocker_text(self.blocker_text)
        if b_code:
            return ExecutionResult(
                command_id="",
                action="video_verify_playback",
                target="browser",
                ok=False,
                verified=False,
                message=f"Blocked: {b_match}",
                error_code=b_code,
                verification={"blocker": b_code},
            )
        before = dict(self.video_state)
        after = dict(self.video_state)
        if self.playback_advances and not after["paused"]:
            after["currentTime"] = float(after["currentTime"]) + 0.85
            self.video_state["currentTime"] = after["currentTime"]
        playing, msg, ver = evaluate_playback_samples(before, after)
        return ExecutionResult(
            command_id="",
            action="video_verify_playback",
            target="browser",
            ok=playing,
            verified=playing,
            message=msg,
            error_code=None if playing else "PLAYBACK_NOT_STARTED",
            verification=ver,
        )

    async def video_select_and_play(self, index: int = 1, title_hint: str | None = None) -> ExecutionResult:
        cands = self.context_store.last_video_candidates
        if not cands or not (1 <= index <= len(cands)):
            return ExecutionResult(command_id="", action="video_select_and_play", target="browser", ok=False, verified=False, message="No video candidate.", error_code="NO_RESULTS")
        selected = cands[index - 1]
        v = await self.verify_video_playback()
        return ExecutionResult(
            command_id="",
            action="video_select_and_play",
            target="browser",
            ok=v.ok,
            verified=v.verified,
            message=f"Playing {selected['title']}" if v.verified else f"Playback failed: {v.message}",
            error_code=v.error_code,
            verification=v.verification,
            data={"title": selected["title"], "url": selected["url"]},
        )

    async def video_control(self, command: str, seconds: int = 10, volume: int = 50) -> ExecutionResult:
        if command == "pause":
            self.video_state["paused"] = True
            return ExecutionResult(command_id="", action="video_control", target="browser", ok=True, verified=True, message="Paused.", verification={"paused": True})
        if command in {"play", "resume"}:
            self.video_state["paused"] = False
            return await self.verify_video_playback()
        if command == "seek_forward":
            before = float(self.video_state["currentTime"])
            self.video_state["currentTime"] = before + seconds
            return ExecutionResult(command_id="", action="video_control", target="browser", ok=True, verified=True, message=f"Seeked +{seconds}s.", verification={"before": before, "after": self.video_state["currentTime"]})
        if command == "set_volume":
            self.video_state["volume"] = volume / 100.0
            return ExecutionResult(command_id="", action="video_control", target="browser", ok=True, verified=True, message=f"Volume {volume}%.", verification={"volume_percent": volume})
        return ExecutionResult(command_id="", action="video_control", target="browser", ok=True, verified=True, message=f"Executed {command}.")


class TestAiraWindowsDesktopUpgrade(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.desktop_dir = self.root / "Desktop"
        self.docs_dir = self.root / "Documents"
        self.downloads_dir = self.root / "Downloads"
        for d in (self.desktop_dir, self.docs_dir, self.downloads_dir):
            d.mkdir(parents=True, exist_ok=True)
        self.secret_file = self.root / ".aira-local" / "bridge-secret.json"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _build_engine(
        self,
        whatsapp_installed: bool = True,
        whatsapp_logged_in: bool = True,
        audio_available: bool = True,
        task_timeout_seconds: float = 5.0,
    ) -> tuple[AutomationEngine, _FakeWindowsBackend, _FakeWhatsAppDesktopDriver, _FakeVideoBrowser]:
        cfg = AutomationConfig(
            host="127.0.0.1",
            port=8765,
            auth_token="test-token-value-123456789012345",
            browser_profile_dir=self.root / "profile",
            headless=True,
            dedup_window_seconds=2.5,
            action_timeout_ms=5000,
            allowed_origins=("http://localhost:3000",),
            secret_file_path=self.secret_file,
            task_timeout_seconds=task_timeout_seconds,
            default_file_roots=(self.desktop_dir, self.docs_dir, self.downloads_dir),
        )
        ctx = ExecutionContextStore()
        win_backend = _FakeWindowsBackend()
        windows = WindowsAppManager(ctx, backend=win_backend)
        files = DesktopFileManager(cfg, ctx)
        notepad = NotepadController(windows, files, ctx)
        wa_driver = _FakeWhatsAppDesktopDriver(windows, installed=whatsapp_installed, logged_in=whatsapp_logged_in)
        video_browser = _FakeVideoBrowser(ctx)
        call_assistant = CallAssistantMode(ctx, backend=_FakeAudioBackend(available=audio_available))

        engine = AutomationEngine(
            config=cfg,
            browser_controller=video_browser,
            windows_manager=windows,
            file_manager=files,
            notepad_controller=notepad,
            call_assistant=call_assistant,
        )
        # Share the exact same context_store across engine and controllers
        engine.context_store = ctx
        engine.whatsapp.context_store = ctx
        engine.whatsapp.browser = video_browser
        engine.whatsapp_desktop = WhatsAppDesktopAdapter(windows, ctx, engine.queue, driver=wa_driver)
        return engine, win_backend, wa_driver, video_browser

    # 1. Windows app discovery, launch, and WhatsApp Desktop vs Web distinction
    async def test_01_windows_app_discovery_launch_and_whatsapp_routing(self) -> None:
        engine, _, _, browser = self._build_engine(whatsapp_installed=True)

        listed = await engine.execute("list_installed_apps", {"query": "Anti"}, command_id="app_1")
        self.assertTrue(listed.ok and listed.verified)
        self.assertEqual(listed.data["apps"][0]["name"], "Antigravity")

        launched = await engine.execute("launch_app", {"app_name": "Antigravity"}, command_id="app_2")
        self.assertTrue(launched.ok and launched.verified)
        self.assertEqual(launched.to_dict()["action_id"], "app_2")
        self.assertEqual(launched.to_dict()["target"], "Antigravity")

        # Missing app reports honestly without faking success
        missing = await engine.execute("launch_app", {"app_name": "NonExistentApp99"}, command_id="app_3")
        self.assertFalse(missing.ok)
        self.assertEqual(missing.error_code, "APP_NOT_FOUND")

        # "Open WhatsApp" (auto) prefers Desktop when installed and never opens website
        wa_auto = await engine.execute("whatsapp_open", {"mode": "auto"}, command_id="wa_open_auto")
        self.assertTrue(wa_auto.ok and wa_auto.verified)
        self.assertEqual(wa_auto.data["mode"], "desktop")
        self.assertEqual(browser.web_opened_urls, [])

        # When WhatsApp Desktop is NOT installed, NEVER silently open WhatsApp Web!
        engine_no_wa, _, _, browser2 = self._build_engine(whatsapp_installed=False)
        wa_desktop_missing = await engine_no_wa.execute("whatsapp_open", {"mode": "desktop"}, command_id="wa_miss_1")
        self.assertFalse(wa_desktop_missing.ok)
        self.assertEqual(wa_desktop_missing.error_code, "WHATSAPP_DESKTOP_NOT_INSTALLED")
        self.assertEqual(browser2.web_opened_urls, [])

        wa_auto_missing = await engine_no_wa.execute("whatsapp_open", {"mode": "auto"}, command_id="wa_miss_2")
        self.assertFalse(wa_auto_missing.ok)
        self.assertEqual(wa_auto_missing.error_code, "APP_NOT_INSTALLED")
        self.assertEqual(browser2.web_opened_urls, [])

        # Explicitly asking for WhatsApp Web opens browser Web
        wa_web = await engine_no_wa.execute("whatsapp_open", {"mode": "web"}, command_id="wa_web_1")
        self.assertTrue(wa_web.ok)
        self.assertIn("https://web.whatsapp.com", browser2.web_opened_urls)

    # 2. Window focus, minimize, maximize, restore, graceful close & state inspection
    async def test_02_window_management_lifecycle(self) -> None:
        engine, _, _, _ = self._build_engine()
        await engine.execute("launch_app", {"app_name": "Notepad"}, command_id="wm_launch")

        win_list = await engine.execute("list_open_windows", {}, command_id="wm_list")
        self.assertTrue(win_list.ok and len(win_list.data["windows"]) == 1)

        min_res = await engine.execute("minimize_window", {"title": "Notepad"}, command_id="wm_min")
        self.assertTrue(min_res.ok and min_res.data["window"]["state"] == "minimized")

        max_res = await engine.execute("maximize_window", {"title": "Notepad"}, command_id="wm_max")
        self.assertTrue(max_res.ok and max_res.data["window"]["state"] == "maximized")

        rest_res = await engine.execute("restore_window", {"title": "Notepad"}, command_id="wm_rest")
        self.assertTrue(rest_res.ok and rest_res.data["window"]["state"] == "normal")

        state_res = await engine.execute("get_window_state", {"title": "Notepad"}, command_id="wm_state")
        self.assertTrue(state_res.ok and state_res.data["window"]["state"] == "normal")

        close_res = await engine.execute("close_window", {"title": "Notepad"}, command_id="wm_close")
        self.assertTrue(close_res.ok and close_res.verified)
        after_list = await engine.execute("list_open_windows", {}, command_id="wm_list_2")
        self.assertEqual(len(after_list.data["windows"]), 0)

    # 3, 4, 5, 6, 7. WhatsApp Desktop search, duplicate disambiguation, drafting, send approval, idempotency & calls
    async def test_03_to_07_whatsapp_desktop_full_safety_workflow(self) -> None:
        engine, _, driver, _ = self._build_engine(whatsapp_installed=True)
        await engine.execute("whatsapp_open", {"mode": "desktop"}, command_id="w_open")

        # 3 & 4: Search duplicate contact "Rahul" -> must disambiguate with masked phone & personal/group type
        search_res = await engine.execute("whatsapp_search_contacts", {"contact": "Rahul"}, command_id="w_search")
        self.assertTrue(search_res.ok)
        self.assertEqual(len(search_res.data["candidates"]), 3)
        self.assertEqual(search_res.data["candidates"][0]["masked_phone"], "***3210")
        self.assertEqual(search_res.data["candidates"][2]["chat_type"], "group")

        ambig_open = await engine.execute("whatsapp_open_chat", {"contact": "Rahul"}, command_id="w_ambig")
        self.assertFalse(ambig_open.ok)
        self.assertEqual(ambig_open.error_code, "AMBIGUOUS_CONTACT")

        # Select candidate #2 ("Rahul Verma") explicitly
        chosen = await engine.execute("whatsapp_open_chat", {"contact": "Rahul", "selection_index": 2}, command_id="w_pick")
        self.assertTrue(chosen.ok and chosen.verified)
        self.assertEqual(chosen.data["contact"], "Rahul Verma")
        self.assertEqual(driver.active_header, "Rahul Verma")

        # 5: Draft message -> appears in composer, NEVER auto-sent!
        draft = await engine.execute(
            "whatsapp_prepare_message",
            {"contact": "Rahul Verma", "message": "I am running 10 minutes late."},
            command_id="w_draft",
        )
        self.assertTrue(draft.ok and draft.verified and draft.requires_confirmation)
        self.assertEqual(driver.composer_text, "I am running 10 minutes late.")
        self.assertEqual(len(driver.sent_messages), 0)
        conf_id = draft.data["confirmation_id"]

        # Recipient mismatch safety check: if active chat changed behind the scenes, abort send!
        driver.active_header = "Priya Sen"
        mismatch = await engine.confirm_pending(approve=True, confirmation_id=conf_id)
        self.assertFalse(mismatch.ok)
        self.assertEqual(mismatch.error_code, "RECIPIENT_MISMATCH")
        self.assertEqual(len(driver.sent_messages), 0)

        # Restore verified recipient header -> confirm sends ONCE
        driver.active_header = "Rahul Verma"
        sent = await engine.confirm_pending(approve=True, confirmation_id=conf_id)
        self.assertTrue(sent.ok and sent.verified)
        self.assertEqual(len(driver.sent_messages), 1)
        self.assertEqual(driver.sent_messages[0], ("Rahul Verma", "I am running 10 minutes late."))

        # 6: Idempotency — re-confirming the same confirmation_id MUST NOT send a duplicate!
        dup_send = await engine.execute(
            "whatsapp_confirm_send",
            {"confirmation_id": conf_id},
            command_id="w_dup_send",
            confirmed=True,
        )
        self.assertTrue(dup_send.deduplicated or not dup_send.ok)
        self.assertEqual(len(driver.sent_messages), 1)

        # 7: Call confirmation + duplicate-call prevention + call controls
        prep_call = await engine.execute(
            "whatsapp_prepare_call",
            {"contact": "Priya Sen", "call_type": "voice"},
            command_id="w_call_prep",
        )
        self.assertTrue(prep_call.ok and prep_call.requires_confirmation)
        self.assertEqual(len(driver.calls_started), 0)

        call_conf_id = prep_call.data["confirmation_id"]
        placed = await engine.confirm_pending(approve=True, confirmation_id=call_conf_id)
        self.assertTrue(placed.ok and placed.verified)
        self.assertEqual(len(driver.calls_started), 1)
        self.assertEqual(driver.call_state, "ringing")

        # Duplicate call while active must be rejected
        dup_call = await engine.execute("whatsapp_prepare_call", {"contact": "Priya Sen", "call_type": "voice"}, command_id="w_call_dup")
        self.assertFalse(dup_call.ok)
        self.assertEqual(dup_call.error_code, "CALL_ALREADY_ACTIVE")

        mute = await engine.execute("whatsapp_call_control", {"command": "mute"}, command_id="w_call_mute")
        self.assertTrue(mute.ok)
        end = await engine.execute("whatsapp_call_control", {"command": "end"}, command_id="w_call_end")
        self.assertTrue(end.ok and end.data["call_state"] == "ended")

    # 8. Notepad document creation, clipboard writing (no auto-save), unsaved close, saving & verification
    async def test_08_notepad_workflow_and_disk_verification(self) -> None:
        engine, win_backend, _, _ = self._build_engine()

        opened = await engine.execute("notepad_open", {}, command_id="np_1")
        self.assertTrue(opened.ok and opened.verified)

        written = await engine.execute(
            "notepad_write_text",
            {"text": "Meeting notes:\n- Launch AIRA 3.1", "mode": "insert"},
            command_id="np_2",
        )
        self.assertTrue(written.ok and written.verified)
        self.assertFalse(written.verification["auto_saved"])
        self.assertTrue(engine.context_store.notepad_state["has_unsaved_changes"])
        self.assertEqual(len(list(self.desktop_dir.iterdir())), 0)  # Never auto-saved!
        self.assertEqual(win_backend.paste_history[-1][1], "Meeting notes:\n- Launch AIRA 3.1")

        # Closing unsaved tab requires confirmation
        close_blocked = await engine.execute("notepad_close_tab", {}, command_id="np_close_1")
        self.assertFalse(close_blocked.ok)
        self.assertTrue(close_blocked.requires_confirmation)
        self.assertEqual(close_blocked.error_code, "UNSAVED_CHANGES")

        # Save explicitly to Desktop and verify file on disk
        saved = await engine.execute(
            "notepad_save",
            {"filename": "meeting_notes.txt", "folder": "Desktop"},
            command_id="np_save_1",
        )
        self.assertTrue(saved.ok and saved.verified)
        disk_path = self.desktop_dir / "meeting_notes.txt"
        self.assertTrue(disk_path.is_file())
        self.assertEqual(disk_path.read_text(encoding="utf-8"), "Meeting notes:\n- Launch AIRA 3.1")

        # Saving again over existing file requires overwrite confirmation
        overwrite_req = await engine.execute(
            "notepad_save_as",
            {"filename": "meeting_notes.txt", "folder": "Desktop"},
            command_id="np_save_2",
        )
        self.assertFalse(overwrite_req.ok)
        self.assertTrue(overwrite_req.requires_confirmation)
        self.assertEqual(overwrite_req.error_code, "OVERWRITE_CONFIRMATION_REQUIRED")

        confirmed_save = await engine.confirm_pending(approve=True)
        self.assertTrue(confirmed_save.ok and confirmed_save.verified)

        # Reopen saved file
        reopened = await engine.execute("notepad_open_file", {"path": "meeting_notes.txt", "folder": "Desktop"}, command_id="np_reopen")
        self.assertTrue(reopened.ok and reopened.verified)

    # 9. Scoped desktop file manager confinement, sensitive blocking, overwrite & delete confirmation
    async def test_09_file_manager_security_and_operations(self) -> None:
        engine, _, _, _ = self._build_engine()

        # Create file in approved Documents folder
        created = await engine.execute(
            "file_create",
            {"filename": "todo.txt", "folder": "Documents", "content": "Buy coffee"},
            command_id="fm_1",
        )
        self.assertTrue(created.ok and created.verified)

        # Read back file
        read_res = await engine.execute("file_read", {"path": "todo.txt", "folder": "Documents"}, command_id="fm_2")
        self.assertTrue(read_res.ok and "Buy coffee" in read_res.data["content"])

        # Block sensitive file names even inside approved folders
        for sensitive in (".env", "id_rsa", "Cookies", "bridge-secret.json", "cert.pem"):
            denied = await engine.execute("file_read", {"path": sensitive, "folder": "Documents"}, command_id=f"fm_sens_{sensitive}")
            self.assertFalse(denied.ok)
            self.assertEqual(denied.error_code, "PATH_DENIED")

        # Block traversal outside approved folders
        escape = await engine.execute("file_read", {"path": "../secret.txt", "folder": "Documents"}, command_id="fm_esc")
        self.assertFalse(escape.ok)
        self.assertEqual(escape.error_code, "PATH_DENIED")

        # Delete requires explicit confirmation first
        del_req = await engine.execute("file_delete", {"path": "todo.txt", "folder": "Documents"}, command_id="fm_del_1")
        self.assertFalse(del_req.ok)
        self.assertTrue(del_req.requires_confirmation)
        self.assertTrue((self.docs_dir / "todo.txt").exists())

        del_confirmed = await engine.confirm_pending(approve=True)
        self.assertTrue(del_confirmed.ok and del_confirmed.verified)
        self.assertFalse((self.docs_dir / "todo.txt").exists())

    # 10. Cross-application clipboard transfer (preview & verified paste into Antigravity)
    async def test_10_cross_app_clipboard_transfer(self) -> None:
        engine, win_backend, _, _ = self._build_engine()
        sample_prompt = "Refactor the authentication middleware to validate JWT expiration."

        preview = await engine.execute(
            "clipboard_transfer",
            {"target_app": "Antigravity", "text": sample_prompt, "preview_only": True},
            command_id="clip_1",
        )
        self.assertTrue(preview.ok and preview.requires_confirmation)
        self.assertEqual(len(win_backend.paste_history), 0)

        pasted = await engine.execute(
            "clipboard_transfer",
            {"target_app": "Antigravity", "text": sample_prompt, "preview_only": False},
            command_id="clip_2",
        )
        self.assertTrue(pasted.ok and pasted.verified)
        self.assertEqual(win_backend.paste_history[-1], ("Antigravity", sample_prompt))

    # 11. Browser video result ranking, ambiguity detection, playback verification & controls
    async def test_11_verified_video_ranking_playback_and_controls(self) -> None:
        engine, _, _, browser = self._build_engine()

        # Title similarity ranking puts exact match first
        self.assertGreater(
            score_video_candidate("Tum Hi Ho Arijit Singh", "Tum Hi Ho - Aashiqui 2 Full Song Arijit Singh"),
            score_video_candidate("Tum Hi Ho Arijit Singh", "Arijit Singh Top 20 Romantic Songs Jukebox"),
        )

        # Ambiguous broad query asks user instead of auto-playing
        ambig = await engine.execute(
            "video_search_and_rank",
            {"query": "lofi beats", "site": "youtube", "auto_play": True},
            command_id="vid_ambig",
        )
        self.assertTrue(ambig.ok and ambig.data["ambiguous"])

        # Specific query selects and verifies advancing currentTime
        play = await engine.execute(
            "video_search_and_rank",
            {"query": "Tum Hi Ho Arijit Singh", "site": "youtube", "auto_play": True},
            command_id="vid_play",
        )
        self.assertTrue(play.ok and play.verified)
        self.assertGreater(play.verification["time_delta_sec"], 0.12)

        # Video controls (pause, seek, volume)
        p = await engine.execute("video_control", {"command": "pause"}, command_id="vid_pause")
        self.assertTrue(p.ok and p.verification["paused"])
        s = await engine.execute("video_control", {"command": "seek_forward", "seconds": 15}, command_id="vid_seek")
        self.assertTrue(s.ok and s.verified)
        v = await engine.execute("video_control", {"command": "set_volume", "volume": 35}, command_id="vid_vol")
        self.assertTrue(v.ok and v.verification["volume_percent"] == 35)

        # Honest failure when video remains paused or currentTime does not advance
        browser.video_state["paused"] = True
        not_playing = await engine.execute("video_verify_playback", {}, command_id="vid_paused_fail")
        self.assertFalse(not_playing.ok)
        self.assertFalse(not_playing.verified)
        self.assertEqual(not_playing.error_code, "PLAYBACK_NOT_STARTED")

        # Honest failure on paywall / login / age restriction without bypassing
        browser.blocker_text = "Sign in to confirm your age. This video may be inappropriate for some users."
        blocked = await engine.execute("video_verify_playback", {}, command_id="vid_age_fail")
        self.assertFalse(blocked.ok)
        self.assertEqual(blocked.error_code, "AGE_RESTRICTED")

    # 12. Timeout recovery, interruption & queue idempotency
    async def test_12_timeout_recovery_and_queue_idempotency(self) -> None:
        engine, _, _, _ = self._build_engine(task_timeout_seconds=0.15)

        async def _slow_runner() -> ExecutionResult:
            await asyncio.sleep(0.5)
            return ExecutionResult(command_id="slow", action="test", target="test", ok=True, verified=True, message="Done")

        timed_out = await engine.queue.execute(
            command_id="to_1",
            action="slow_test",
            params={},
            runner=_slow_runner,
        )
        self.assertFalse(timed_out.ok)
        self.assertEqual(timed_out.error_code, "TIMEOUT")
        self.assertFalse(engine.queue.is_busy)

        # Queue remains healthy after timeout recovery
        after = await engine.execute("list_installed_apps", {}, command_id="to_after")
        self.assertTrue(after.ok and after.verified)

    # 13. Local bridge auto-secret, constant-time auth, redaction & scoped command boundaries
    async def test_13_local_auth_redaction_and_permission_boundaries(self) -> None:
        prev_env = os.environ.pop("AIRA_AUTOMATION_TOKEN", None)
        try:
            token1, path1 = load_or_create_local_bridge_secret(secret_file=self.secret_file)
            self.assertTrue(path1.exists())
            self.assertGreaterEqual(len(token1), 24)
            stored = json.loads(path1.read_text(encoding="utf-8"))
            self.assertEqual(stored["token"], token1)

            # Subsequent load returns identical token without regenerating
            token2, _ = load_or_create_local_bridge_secret(secret_file=self.secret_file)
            self.assertEqual(token1, token2)
            self.assertTrue(verify_local_token(token1, token2))
            self.assertFalse(verify_local_token(token1, "wrong-token"))
            self.assertFalse(verify_local_token("", ""))
        finally:
            if prev_env is not None:
                os.environ["AIRA_AUTOMATION_TOKEN"] = prev_env

        # Log redaction scrubs secrets and message content
        scrubbed = redact_sensitive(
            {"auth_token": "abc123", "gemini_api_key": "AIzaSy...", "message": "private text", "action": "file_list"}
        )
        self.assertTrue(scrubbed["auth_token"].startswith("[REDACTED"))
        self.assertTrue(scrubbed["gemini_api_key"].startswith("[REDACTED"))
        self.assertTrue(scrubbed["message"].startswith("[REDACTED"))
        self.assertEqual(scrubbed["action"], "file_list")

        # Permission boundaries: reject arbitrary shell commands, allow read-only allowlisted command
        engine, _, _, _ = self._build_engine()
        bad_cmd = await engine.execute(
            "run_scoped_command",
            {"command_key": "rm -rf /", "working_dir": str(self.docs_dir)},
            command_id="perm_bad",
        )
        self.assertFalse(bad_cmd.ok)
        self.assertEqual(bad_cmd.error_code, "VALIDATION_ERROR")

        # Mutating allowlisted command requires confirmation first
        mut_cmd = await engine.execute(
            "run_scoped_command",
            {"command_key": "npm_build", "working_dir": str(self.docs_dir)},
            command_id="perm_mut",
        )
        self.assertFalse(mut_cmd.ok)
        self.assertTrue(mut_cmd.requires_confirmation)

    # 14. Experimental CallAssistantMode defaults, routing check, disclosure & consent decline
    async def test_14_experimental_call_assistant_mode(self) -> None:
        # 14a: Unconfigured / unavailable audio backend reports honestly
        engine_no_audio, _, _, _ = self._build_engine(audio_available=False)
        st = await engine_no_audio.execute("call_assistant_status", {}, command_id="ca_0")
        self.assertTrue(st.ok)
        self.assertFalse(st.data["state"]["enabled"])
        self.assertTrue(st.data["state"]["experimental"])
        self.assertFalse(st.data["state"]["store_audio"])
        self.assertFalse(st.data["state"]["store_transcripts"])

        no_dev = await engine_no_audio.execute("call_assistant_enable", {}, command_id="ca_unconf")
        self.assertFalse(no_dev.ok)
        self.assertEqual(no_dev.error_code, "AUDIO_NOT_CONFIGURED")

        # 14b: Configured audio devices + routing test + mandatory disclosure + consent flow
        engine, _, _, _ = self._build_engine(audio_available=True)
        devs = await engine.execute("call_assistant_list_devices", {}, command_id="ca_devs")
        self.assertTrue(devs.ok and len(devs.data["virtual_devices"]) == 2)

        # Cannot enable before configuring devices
        fail_before_cfg = await engine.execute("call_assistant_enable", {}, command_id="ca_pre_cfg")
        self.assertFalse(fail_before_cfg.ok)
        self.assertEqual(fail_before_cfg.error_code, "ROUTING_NOT_CONFIGURED")

        await engine.execute(
            "call_assistant_configure",
            {
                "input_device": "Realtek Microphone",
                "output_device": "Realtek Speakers",
                "virtual_mic_device": "CABLE Input",
                "echo_cancellation": True,
                "vad_enabled": True,
            },
            command_id="ca_cfg",
        )
        route_ok = await engine.execute("call_assistant_test_routing", {}, command_id="ca_test")
        self.assertTrue(route_ok.ok and route_ok.verified)

        enabled = await engine.execute("call_assistant_enable", {}, command_id="ca_en")
        self.assertTrue(enabled.ok and enabled.verified)
        self.assertEqual(enabled.data["disclosure_message"], DISCLOSURE_MESSAGE)
        self.assertFalse(enabled.data["ai_participation_allowed"])  # Must wait for consent!

        # If participant declines -> stop immediately and notify Souvik
        declined = await engine.execute(
            "call_assistant_consent",
            {"consented": False, "participant_response": "No, I want to talk to Souvik directly"},
            command_id="ca_decline",
        )
        self.assertTrue(declined.ok)
        self.assertTrue(declined.data["notify_owner"])
        self.assertFalse(declined.data["ai_participation_allowed"])
        self.assertFalse(engine.call_assistant.state.enabled)

        # Re-enable and grant consent -> AI participation allowed with zero audio/transcript retention
        await engine.execute("call_assistant_enable", {}, command_id="ca_en_2")
        granted = await engine.execute(
            "call_assistant_consent",
            {"consented": True, "participant_response": "Sure, go ahead"},
            command_id="ca_grant",
        )
        self.assertTrue(granted.ok and granted.data["ai_participation_allowed"])
        self.assertFalse(granted.data["state"]["store_audio"])
        self.assertFalse(granted.data["state"]["store_transcripts"])

        # Interrupt immediately stops CallAssistantMode
        engine.interrupt()
        self.assertFalse(engine.call_assistant.state.enabled)


if __name__ == "__main__":
    unittest.main()
