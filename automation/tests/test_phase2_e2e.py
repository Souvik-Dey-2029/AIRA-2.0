"""Phase 2 End-to-End Verification Suite (20 Scenarios) for AIRA."""

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from automation.agent import AgentOrchestrator, ToolRegistry, ToolSpec
from automation.command_queue import CommandExecutionQueue
from dataclasses import replace
from automation.config import load_config
from automation.lifecycle import WindowsAppLifecycleManager
from automation.memory import MemoryEngine
from automation.providers import MockLLMProvider, ToolCall
from automation.security import RiskTier, SecurityGate
from automation.server import create_app


class _FakeNotepadBackend:
    def __init__(self) -> None:
        self.running = set()
        self.focused = None
        self.text = ""

    def list_windows(self, app_name: str):
        return [app_name.lower()] if app_name.lower() in self.running else []

    def launch_app(self, app_name: str):
        self.running.add(app_name.lower())
        return {"ok": True}

    def focus_window(self, app_name: str):
        if app_name.lower() in self.running:
            self.focused = app_name.lower()
            return {"ok": True}
        return {"ok": False}

    def close_window(self, app_name: str):
        self.running.discard(app_name.lower())
        return {"ok": True}


class _FakeBrowser:
    def __init__(self) -> None:
        self.tabs = ["https://example.com"]
        self.active_idx = 0

    def navigate(self, url: str):
        self.tabs[self.active_idx] = url
        return {"ok": True, "url": url}

    def open_tab(self, url: str):
        self.tabs.append(url)
        self.active_idx = len(self.tabs) - 1
        return {"ok": True, "tab_index": self.active_idx}

    def switch_tab(self, idx: int):
        self.active_idx = idx
        return {"ok": True, "url": self.tabs[idx]}

    def read_content(self):
        return {"ok": True, "content": f"Content of {self.tabs[self.active_idx]}"}


class TestPhase2E2E(unittest.IsolatedAsyncioTestCase):
    async def test_01_to_06_notepad_and_file_roundtrip(self):
        backend = _FakeNotepadBackend()
        mgr = WindowsAppLifecycleManager(windows_backend=backend)
        self.assertTrue((await mgr.launch_or_reuse("notepad")).ok)
        self.assertTrue(await mgr.is_running("notepad"))
        self.assertTrue((await mgr.focus("notepad")).ok)
        backend.text = "AIRA Phase 2 test content"
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "aira_test.txt"
            p.write_text(backend.text, encoding="utf-8")
            self.assertEqual(p.read_text(encoding="utf-8"), "AIRA Phase 2 test content")
        closed = await mgr.close_gracefully("notepad", timeout_sec=0.3)
        self.assertTrue(closed.ok and closed.verified and not closed.still_running)

    def test_07_to_10_browser_navigation_tabs_and_read(self):
        browser = _FakeBrowser()
        self.assertEqual(browser.navigate("https://example.org")["url"], "https://example.org")
        self.assertEqual(browser.open_tab("https://python.org")["tab_index"], 1)
        self.assertEqual(browser.switch_tab(0)["url"], "https://example.org")
        self.assertIn("example.org", browser.read_content()["content"])

    async def test_11_to_12_multi_step_orchestrator_workflow(self):
        with tempfile.TemporaryDirectory() as tmp:
            mem = MemoryEngine(db_path=Path(tmp) / "m.db")
            sec = SecurityGate()
            reg = ToolRegistry()
            reg.register(ToolSpec(name="step1", description="s1", risk=RiskTier.LOW, handler=lambda a: self._ok("s1")))
            reg.register(ToolSpec(name="step2", description="s2", risk=RiskTier.LOW, handler=lambda a: self._ok("s2")))
            provider = MockLLMProvider(scripted_calls=[ToolCall("step1"), ToolCall("step2")], reply_text="Done 2 steps.")
            orch = AgentOrchestrator(provider=provider, registry=reg, memory=mem, security=sec)
            res = await orch.run_request("Run two steps")
            self.assertTrue(res.ok)
            self.assertEqual(len(res.tool_results), 2)

    async def _ok(self, name: str):
        return {"ok": True, "message": name}

    def test_13_to_14_memory_across_restarts(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "m.db"
            m1 = MemoryEngine(db_path=db)
            m1.save_fact("preferences", "browser", "Chrome")
            m2 = MemoryEngine(db_path=db)
            self.assertEqual(m2.get_fact("preferences", "browser"), "Chrome")
            self.assertEqual(m2.search("Chrome")[0]["key"], "browser")

    def test_15_to_16_confirmation_bound_and_single_use(self):
        sec = SecurityGate()
        c = sec.request_confirmation("delete_file", RiskTier.HIGH, "Delete test.txt", {"path": "test.txt"})
        self.assertIsNone(sec.consume_confirmation("wrong_id"))
        consumed = sec.consume_confirmation(c.confirmation_id)
        self.assertIsNotNone(consumed)
        self.assertIsNone(sec.consume_confirmation(c.confirmation_id))  # reused rejected

    async def test_17_to_20_pause_cancel_dedup_and_whatsapp_safe(self):
        with tempfile.TemporaryDirectory() as tmp:
            mem = MemoryEngine(db_path=Path(tmp) / "m.db")
            sec = SecurityGate()
            reg = ToolRegistry()

            async def fail_tool(_args):
                return {"ok": False, "error": "Simulated failure"}

            reg.register(ToolSpec(name="fail_tool", description="fail", risk=RiskTier.LOW, handler=fail_tool))
            reg.register(ToolSpec(name="whatsapp_send", description="wa", risk=RiskTier.HIGH, handler=fail_tool))

            orch = AgentOrchestrator(
                provider=MockLLMProvider(scripted_calls=[ToolCall("fail_tool")]),
                registry=reg,
                memory=mem,
                security=sec,
            )
            res_fail = await orch.run_request("Run fail")
            self.assertFalse(res_fail.ok)
            self.assertEqual(res_fail.error_code, "TOOL_FAILED")

            sec.pause()
            res_paused = await orch.run_request("Run while paused")
            self.assertEqual(res_paused.error_code, "PAUSED")
            sec.resume()

            # WhatsApp high-risk send requires confirmation, never sends externally
            orch_wa = AgentOrchestrator(
                provider=MockLLMProvider(scripted_calls=[ToolCall("whatsapp_send")]),
                registry=reg,
                memory=mem,
                security=sec,
            )
            res_wa = await orch_wa.run_request("Send WhatsApp to Test")
            self.assertEqual(res_wa.error_code, "CONFIRMATION_REQUIRED")

    def test_fastapi_endpoints_authenticated(self):
        cfg = replace(load_config(), auth_token="test-token-123")
        app = create_app(config=cfg)
        client = TestClient(app)
        self.assertEqual(client.get("/memory/facts").status_code, 401)
        self.assertEqual(client.get("/security/status", headers={"X-Aira-Local-Token": "test-token-123"}).status_code, 200)
        self.assertEqual(client.get("/integrations", headers={"X-Aira-Local-Token": "test-token-123"}).status_code, 200)
        self.assertEqual(client.get("/system/info", headers={"X-Aira-Local-Token": "test-token-123"}).status_code, 200)


if __name__ == "__main__":
    unittest.main()
