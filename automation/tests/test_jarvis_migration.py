import tempfile
import unittest
from pathlib import Path

from automation.agent import AgentOrchestrator, ToolRegistry, ToolSpec
from automation.integrations import IntegrationRegistry
from automation.lifecycle import WindowsAppLifecycleManager
from automation.memory import MemoryEngine
from automation.providers import MockLLMProvider, ToolCall
from automation.security import RiskTier, SecurityGate, UndoManager
from automation.system import SystemController


class _FakeWindowsBackend:
    def __init__(self) -> None:
        self.running = set()
        self.focused = None
        self.resist_close = False

    def list_windows(self, app_name: str):
        key = app_name.lower()
        return [key] if key in self.running else []

    def launch_app(self, app_name: str):
        self.running.add(app_name.lower())
        return {"ok": True}

    def focus_window(self, app_name: str):
        if app_name.lower() in self.running:
            self.focused = app_name.lower()
            return {"ok": True}
        return {"ok": False}

    def close_window(self, app_name: str):
        if not self.resist_close:
            self.running.discard(app_name.lower())
        return {"ok": True}

    def force_close(self, app_name: str):
        self.running.discard(app_name.lower())
        return {"ok": True}


class TestJarvisMigration(unittest.IsolatedAsyncioTestCase):
    async def test_lifecycle_notepad_and_protected_process(self):
        backend = _FakeWindowsBackend()
        mgr = WindowsAppLifecycleManager(windows_backend=backend)

        res_launch = await mgr.launch_or_reuse("notepad")
        self.assertTrue(res_launch.ok and res_launch.verified)
        self.assertTrue(await mgr.is_running("notepad"))

        res_close = await mgr.close_gracefully("notepad", timeout_sec=0.5)
        self.assertTrue(res_close.ok and res_close.verified)
        self.assertFalse(res_close.still_running)

        # Unsaved-work / hung process requires force authorization
        backend.resist_close = True
        await mgr.launch_or_reuse("notepad")
        res_timeout = await mgr.close_gracefully("notepad", timeout_sec=0.2, force_authorized=False)
        self.assertFalse(res_timeout.ok)
        self.assertTrue(res_timeout.requires_force_confirm)

        res_force = await mgr.close_gracefully("notepad", timeout_sec=0.2, force_authorized=True)
        self.assertTrue(res_force.ok and res_force.verified)

        # Protected system process
        res_sys = await mgr.close_gracefully("explorer.exe")
        self.assertFalse(res_sys.ok)
        self.assertEqual(res_sys.error_code, "PROTECTED_PROCESS")

    def test_memory_persistence_search_and_secret_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "memory.db"
            mem = MemoryEngine(db_path=db_path)

            ok, _ = mem.save_fact("preferences", "editor", "VS Code")
            self.assertTrue(ok)
            ok_secret, _ = mem.save_fact("notes", "api_key", "sk-12345")
            self.assertFalse(ok_secret)

            # Simulate restart by opening a new MemoryEngine on the same DB
            mem2 = MemoryEngine(db_path=db_path)
            self.assertEqual(mem2.get_fact("preferences", "editor"), "VS Code")

            hits = mem2.search("editor")
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0]["value"], "VS Code")

            mem2.save_fact("preferences", "editor", "Cursor")
            self.assertEqual(mem2.get_fact("preferences", "editor"), "Cursor")
            self.assertTrue(mem2.delete_fact("preferences", "editor"))
            self.assertIsNone(mem2.get_fact("preferences", "editor"))

    async def test_agent_orchestrator_with_mock_provider(self):
        with tempfile.TemporaryDirectory() as tmp:
            mem = MemoryEngine(db_path=Path(tmp) / "memory.db")
            sec = SecurityGate()
            reg = ToolRegistry()

            async def open_app_handler(args):
                return {"ok": True, "message": f"Opened {args['app']}"}

            reg.register(ToolSpec(name="open_app", description="Open app", required_args=["app"], risk=RiskTier.LOW, handler=open_app_handler))
            reg.register(ToolSpec(name="send_msg", description="Send message", required_args=["to"], risk=RiskTier.HIGH, handler=open_app_handler))

            # Low-risk execution
            provider = MockLLMProvider(scripted_calls=[ToolCall(name="open_app", arguments={"app": "notepad"})], reply_text="Opened Notepad.")
            orch = AgentOrchestrator(provider=provider, registry=reg, memory=mem, security=sec)
            res = await orch.run_request("Open notepad")
            self.assertTrue(res.ok)
            self.assertEqual(len(res.tool_results), 1)

            # High-risk confirmation gate
            provider_high = MockLLMProvider(scripted_calls=[ToolCall(name="send_msg", arguments={"to": "Rahul"})])
            orch_high = AgentOrchestrator(provider=provider_high, registry=reg, memory=mem, security=sec)
            res_high = await orch_high.run_request("Send message to Rahul")
            self.assertFalse(res_high.ok)
            self.assertEqual(res_high.error_code, "CONFIRMATION_REQUIRED")
            self.assertIsNotNone(res_high.pending_confirmation_id)

            # Pause gate
            sec.pause()
            res_paused = await orch.run_request("Open notepad")
            self.assertFalse(res_paused.ok)
            self.assertEqual(res_paused.error_code, "PAUSED")

    def test_undo_and_integrations_and_system(self):
        undo = UndoManager()
        state = {"val": 1}
        undo.push("set val", lambda: (state.update({"val": 0}) or "restored"))
        ok, msg = undo.undo_last()
        self.assertTrue(ok)
        self.assertEqual(state["val"], 0)

        integ = IntegrationRegistry()
        self.assertTrue(len(integ.list_all()) >= 4)
        self.assertTrue(integ.set_enabled("whatsapp_business", True))

        sys_info = SystemController().get_system_info()
        self.assertIn("os", sys_info)


if __name__ == "__main__":
    unittest.main()
