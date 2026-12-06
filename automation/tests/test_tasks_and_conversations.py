import asyncio
import tempfile
import unittest
from pathlib import Path

from automation.conversation_store import ConversationStore
from automation.task_manager import BackgroundTaskManager


class TestBackgroundTaskIndependence(unittest.IsolatedAsyncioTestCase):
    async def test_concurrent_tasks_cancel_and_restart_recovery(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            db_path = Path(tmpdir) / "tasks.db"
            mgr = BackgroundTaskManager(db_path=db_path, max_concurrent_online=4)

            async def email_runner(ctx):
                await ctx.log("Analyzing inbox")
                await ctx.set_progress(0.5, "Reading threads")
                await asyncio.sleep(0.08)
                await ctx.check_pause_or_cancel()
                return {"emails_analyzed": 3}

            async def research_runner(ctx):
                await ctx.log("Starting research")
                for i in range(10):
                    await ctx.check_pause_or_cancel()
                    await ctx.set_progress((i + 1) / 10, f"Step {i + 1}")
                    await asyncio.sleep(0.03)
                return {"notes": "done"}

            email_task = await mgr.create_task("Email Analysis", "Analyze my emails", runner=email_runner)
            research_task = await mgr.create_task("Research", "Research topic X", runner=research_runner)

            await asyncio.sleep(0.03)
            ok, status = await mgr.cancel_task(research_task.task_id)
            self.assertTrue(ok)
            self.assertEqual(status, "cancelled")

            await asyncio.sleep(0.12)
            email_after = mgr.get_task(email_task.task_id)
            research_after = mgr.get_task(research_task.task_id)

            self.assertIsNotNone(email_after)
            self.assertEqual(email_after.status, "completed")
            self.assertEqual(email_after.result, {"emails_analyzed": 3})

            self.assertIsNotNone(research_after)
            self.assertEqual(research_after.status, "cancelled")

            # Simulate restart with an interrupted task
            interrupted = await mgr.create_task("Interrupted", "Long job", runner=None)
            mgr2 = BackgroundTaskManager(db_path=db_path, max_concurrent_online=4)
            recovered = mgr2.get_task(interrupted.task_id)
            self.assertIsNotNone(recovered)
            self.assertEqual(recovered.status, "failed")
            self.assertIn("restart", (recovered.error or "").lower())


class TestConversationPersistence(unittest.TestCase):
    def test_session_messages_search_and_restart(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            db_path = Path(tmpdir) / "conversations.db"
            store = ConversationStore(db_path=db_path)

            sess = store.create_session("Morning Planning")
            sid = sess["session_id"]
            store.add_message(sid, "user", "Analyze my inbox", task_id="task_abc123")
            store.add_message(sid, "assistant", "Started email analysis.", task_id="task_abc123")

            # Simulate restart
            store2 = ConversationStore(db_path=db_path)
            loaded = store2.get_session(sid)
            self.assertIsNotNone(loaded)
            self.assertEqual(loaded["title"], "Morning Planning")
            self.assertEqual(len(loaded["messages"]), 2)
            self.assertEqual(loaded["messages"][0]["task_id"], "task_abc123")

            hits = store2.search_messages("inbox")
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0]["session_id"], sid)


if __name__ == "__main__":
    unittest.main()
