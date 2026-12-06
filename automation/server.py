"""FastAPI local bridge for the AIRA Python Desktop Automation Engine.

Binds strictly to 127.0.0.1 and authenticates requests using X-Aira-Local-Token.
Run on Windows with:
    python -m automation.server
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from automation.agent.orchestrator import AgentOrchestrator, ToolRegistry, register_engine_tools
from automation.config import AutomationConfig, load_config, verify_local_token
from automation.engine import AutomationEngine
from automation.integrations import IntegrationRegistry
from automation.memory import MemoryEngine
from automation.providers import MockLLMProvider
from automation.security import SecurityGate
from automation.system import SystemController
from automation.task_manager import BackgroundTaskManager
from automation.conversation_store import ConversationStore


class ExecuteRequest(BaseModel):
    command_id: str | None = Field(default=None, max_length=100)
    action: str = Field(..., min_length=1, max_length=64)
    params: dict[str, Any] = Field(default_factory=dict)
    confirmed: bool = False


class ConfirmRequest(BaseModel):
    approve: bool
    confirmation_id: str | None = Field(default=None, max_length=100)


def create_app(
    config: AutomationConfig | None = None,
    engine: AutomationEngine | None = None,
) -> FastAPI:
    cfg = config or load_config()
    automation_engine = engine or AutomationEngine(config=cfg)
    memory_engine = MemoryEngine()
    security_gate = SecurityGate()
    tool_registry = ToolRegistry()
    register_engine_tools(tool_registry, automation_engine)
    orchestrator = AgentOrchestrator(
        provider=MockLLMProvider(),
        registry=tool_registry,
        memory=memory_engine,
        security=security_gate,
    )
    integration_registry = IntegrationRegistry()
    system_controller = SystemController()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        await automation_engine.shutdown()

    app = FastAPI(
        title="AIRA Local Desktop Automation Engine",
        version="1.0.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(cfg.allowed_origins),
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "X-Aira-Local-Token"],
    )

    def require_local_auth(
        x_aira_local_token: str | None = Header(default=None, alias="X-Aira-Local-Token"),
    ) -> None:
        if not verify_local_token(cfg.auth_token, x_aira_local_token):
            raise HTTPException(status_code=401, detail="Invalid or missing local automation token.")

    @app.get("/health")
    async def health() -> dict[str, Any]:
        return automation_engine.health()

    @app.get("/capabilities", dependencies=[Depends(require_local_auth)])
    async def get_capabilities() -> dict[str, Any]:
        return automation_engine.capabilities()

    @app.get("/diagnostics", dependencies=[Depends(require_local_auth)])
    async def get_diagnostics() -> dict[str, Any]:
        return automation_engine.diagnostics()

    @app.get("/session/diagnostics", dependencies=[Depends(require_local_auth)])
    async def get_session_diagnostics() -> dict[str, Any]:
        import ctypes
        import getpass
        import os

        fg_hwnd = 0
        fg_title = ""
        console_session_id = None
        proc_session_id = None
        if os.name == "nt":
            try:
                fg_hwnd = int(ctypes.windll.user32.GetForegroundWindow())
                buf = ctypes.create_unicode_buffer(256)
                ctypes.windll.user32.GetWindowTextW(fg_hwnd, buf, 256)
                fg_title = buf.value
                console_session_id = int(ctypes.windll.kernel32.WTSGetActiveConsoleSessionId())
                sid = ctypes.c_uint(0)
                if ctypes.windll.kernel32.ProcessIdToSessionId(os.getpid(), ctypes.byref(sid)):
                    proc_session_id = int(sid.value)
            except Exception:
                pass
        windows = automation_engine.windows.backend.list_windows()
        notepad_wins = [
            {"handle": w.handle, "pid": w.pid, "title": w.title}
            for w in windows
            if "notepad" in (w.title or "").lower() or "notepad" in (w.process_name or "").lower()
        ]
        return {
            "user_identity": getpass.getuser(),
            "pid": os.getpid(),
            "process_session_id": proc_session_id,
            "active_console_session_id": console_session_id,
            "foreground_hwnd": fg_hwnd,
            "foreground_title": fg_title,
            "interactive_desktop_available": fg_hwnd != 0,
            "visible_window_count": len(windows),
            "notepad_windows": notepad_wins,
        }

    @app.get("/context", dependencies=[Depends(require_local_auth)])
    async def get_context() -> dict[str, Any]:
        return automation_engine.get_context()

    @app.get("/memory/facts", dependencies=[Depends(require_local_auth)])
    async def list_memory_facts(category: str | None = None) -> dict[str, Any]:
        return {"ok": True, "facts": memory_engine.list_facts(category=category)}

    @app.get("/memory/search", dependencies=[Depends(require_local_auth)])
    async def search_memory(q: str, limit: int = 6) -> dict[str, Any]:
        return {"ok": True, "results": memory_engine.search(q, limit=limit)}

    @app.get("/memory/episodes", dependencies=[Depends(require_local_auth)])
    async def list_episodes(limit: int = 10) -> dict[str, Any]:
        return {"ok": True, "episodes": memory_engine.get_recent_episodes(limit=limit)}

    @app.get("/security/status", dependencies=[Depends(require_local_auth)])
    async def security_status() -> dict[str, Any]:
        return {
            "ok": True,
            "paused": security_gate.is_paused,
            "pending_confirmations": [c.__dict__ for c in security_gate.list_pending()],
        }

    @app.post("/security/pause", dependencies=[Depends(require_local_auth)])
    async def security_pause() -> dict[str, Any]:
        security_gate.pause()
        return {"ok": True, "paused": True}

    @app.post("/security/resume", dependencies=[Depends(require_local_auth)])
    async def security_resume() -> dict[str, Any]:
        security_gate.resume()
        return {"ok": True, "paused": False}

    @app.get("/integrations", dependencies=[Depends(require_local_auth)])
    async def list_integrations() -> dict[str, Any]:
        return {"ok": True, "integrations": [i.__dict__ for i in integration_registry.list_all()]}

    @app.post("/integrations/{integration_id}/toggle", dependencies=[Depends(require_local_auth)])
    async def toggle_integration(integration_id: str, enabled: bool) -> dict[str, Any]:
        ok = integration_registry.set_enabled(integration_id, enabled)
        return {"ok": ok, "integration_id": integration_id, "enabled": enabled}

    @app.get("/system/info", dependencies=[Depends(require_local_auth)])
    async def system_info() -> dict[str, Any]:
        return {"ok": True, "info": system_controller.get_system_info()}

    @app.post("/execute", dependencies=[Depends(require_local_auth)])
    async def execute_action(req: ExecuteRequest) -> dict[str, Any]:
        return await orchestrator.execute_tool(
            action=req.action,
            params=req.params,
            command_id=req.command_id,
            confirmed=req.confirmed,
        )

    @app.post("/interrupt", dependencies=[Depends(require_local_auth)])
    async def interrupt_action() -> dict[str, Any]:
        orchestrator.cancel()
        return automation_engine.interrupt()

    @app.post("/confirm", dependencies=[Depends(require_local_auth)])
    async def confirm_action(req: ConfirmRequest) -> Any:
        result = await automation_engine.confirm_pending(
            approve=req.approve,
            confirmation_id=req.confirmation_id,
        )
        res_dict = result.to_dict()
        memory_engine.record_episode(
            "agent_confirm",
            str(res_dict.get("action") or "confirm"),
            bool(res_dict.get("ok", False)),
            str(res_dict.get("message", "Confirmed")),
            error=None if res_dict.get("ok") else str(res_dict.get("error_code") or "CONFIRM_FAILED"),
        )
        if not res_dict.get("ok"):
            err_code = str(res_dict.get("error_code") or "")
            status_map = {
                "INVALID_CONFIRMATION_ID": 400,
                "NO_PENDING_CONFIRMATION": 404,
                "CONFIRMATION_EXPIRED": 410,
                "CONFIRMATION_ALREADY_USED": 409,
                "CONFIRMATION_MISMATCH": 403,
                "CONFIRMATION_ARGUMENT_MISMATCH": 403,
            }
            return JSONResponse(status_code=status_map.get(err_code, 400), content=res_dict)
        return res_dict

    # ── Background Task Manager & Conversation Store ─────────────────────────
    task_manager = BackgroundTaskManager()
    conversation_store = ConversationStore()

    @app.get("/tasks", dependencies=[Depends(require_local_auth)])
    async def list_tasks(status: str | None = None, limit: int = 100) -> dict[str, Any]:
        tasks = task_manager.list_tasks(status=status, limit=limit)
        return {"ok": True, "tasks": [t.to_dict() for t in tasks]}

    @app.post("/tasks", dependencies=[Depends(require_local_auth)])
    async def create_task(body: dict[str, Any]) -> dict[str, Any]:
        name = str(body.get("name") or "Background Task").strip()
        user_request = str(body.get("user_request") or name).strip()
        task_type = str(body.get("task_type") or "online")
        supports_pause = bool(body.get("supports_pause", False))
        supports_cancel = bool(body.get("supports_cancel", True))

        async def _default_runner(ctx: Any) -> dict[str, Any]:
            action = str(body.get("action") or "get_system_info")
            params = dict(body.get("params") or {})
            confirmed = bool(body.get("confirmed", False))
            await ctx.log(f"Dispatching '{action}' via AgentOrchestrator: {user_request}")
            await ctx.set_progress(0.25, f"Executing {action}")
            await ctx.check_pause_or_cancel()
            res = await orchestrator.execute_tool(
                name=action,
                params=params,
                confirmed=confirmed,
                command_id=body.get("command_id"),
            )
            res_dict = res.to_dict() if hasattr(res, "to_dict") else (res if isinstance(res, dict) else {"ok": False, "error": str(res)})
            await ctx.check_pause_or_cancel()
            if not res_dict.get("ok"):
                err_msg = str(res_dict.get("error") or res_dict.get("message") or f"Action '{action}' failed")
                raise RuntimeError(err_msg)
            await ctx.set_progress(0.95, "Verified")
            return res_dict

        rec = await task_manager.create_task(
            name=name,
            user_request=user_request,
            runner=_default_runner,
            task_type=task_type,
            supports_pause=supports_pause,
            supports_cancel=supports_cancel,
        )
        return {"ok": True, "task": rec.to_dict()}

    @app.get("/tasks/{task_id}", dependencies=[Depends(require_local_auth)])
    async def get_task(task_id: str) -> Any:
        rec = task_manager.get_task(task_id)
        if not rec:
            return JSONResponse(status_code=404, content={"ok": False, "error": "TASK_NOT_FOUND"})
        return {"ok": True, "task": rec.to_dict()}

    @app.post("/tasks/{task_id}/pause", dependencies=[Depends(require_local_auth)])
    async def pause_task(task_id: str) -> Any:
        ok, msg = await task_manager.pause_task(task_id)
        if not ok:
            return JSONResponse(status_code=400, content={"ok": False, "error": msg})
        return {"ok": True, "status": msg}

    @app.post("/tasks/{task_id}/resume", dependencies=[Depends(require_local_auth)])
    async def resume_task(task_id: str) -> Any:
        ok, msg = await task_manager.resume_task(task_id)
        if not ok:
            return JSONResponse(status_code=400, content={"ok": False, "error": msg})
        return {"ok": True, "status": msg}

    @app.post("/tasks/{task_id}/cancel", dependencies=[Depends(require_local_auth)])
    async def cancel_task(task_id: str) -> Any:
        ok, msg = await task_manager.cancel_task(task_id)
        if not ok:
            return JSONResponse(status_code=400, content={"ok": False, "error": msg})
        return {"ok": True, "status": msg}

    @app.post("/tasks/{task_id}/retry", dependencies=[Depends(require_local_auth)])
    async def retry_task(task_id: str) -> Any:
        ok, res = await task_manager.retry_task(task_id)
        if not ok:
            return JSONResponse(status_code=400, content={"ok": False, "error": res})
        return {"ok": True, "task": res.to_dict()}

    @app.get("/tasks/{task_id}/logs", dependencies=[Depends(require_local_auth)])
    async def get_task_logs(task_id: str) -> Any:
        logs = task_manager.get_task_logs(task_id)
        if logs is None:
            return JSONResponse(status_code=404, content={"ok": False, "error": "TASK_NOT_FOUND"})
        return {"ok": True, "logs": logs}

    @app.get("/tasks/{task_id}/output", dependencies=[Depends(require_local_auth)])
    async def get_task_output(task_id: str) -> Any:
        out = task_manager.get_task_output(task_id)
        if out is None:
            return JSONResponse(status_code=404, content={"ok": False, "error": "TASK_NOT_FOUND"})
        return {"ok": True, **out}

    @app.get("/conversations", dependencies=[Depends(require_local_auth)])
    async def list_conversations(include_archived: bool = False) -> dict[str, Any]:
        return {"ok": True, "sessions": conversation_store.list_sessions(include_archived=include_archived)}

    @app.post("/conversations", dependencies=[Depends(require_local_auth)])
    async def create_conversation(body: dict[str, Any] | None = None) -> dict[str, Any]:
        title = str((body or {}).get("title") or "New Conversation")
        return {"ok": True, "session": conversation_store.create_session(title=title)}

    @app.get("/conversations/search", dependencies=[Depends(require_local_auth)])
    async def search_conversations(q: str = "") -> dict[str, Any]:
        return {"ok": True, "results": conversation_store.search_messages(q)}

    @app.get("/conversations/{session_id}", dependencies=[Depends(require_local_auth)])
    async def get_conversation(session_id: str) -> Any:
        sess = conversation_store.get_session(session_id)
        if not sess:
            return JSONResponse(status_code=404, content={"ok": False, "error": "SESSION_NOT_FOUND"})
        return {"ok": True, "session": sess}

    @app.post("/conversations/{session_id}/messages", dependencies=[Depends(require_local_auth)])
    async def add_conversation_message(session_id: str, body: dict[str, Any]) -> dict[str, Any]:
        msg = conversation_store.add_message(
            session_id=session_id,
            role=str(body.get("role") or "user"),
            content=str(body.get("content") or ""),
            task_id=body.get("task_id"),
            tool_summary=body.get("tool_summary"),
            error=body.get("error"),
        )
        return {"ok": True, "message": msg}

    @app.patch("/conversations/{session_id}", dependencies=[Depends(require_local_auth)])
    async def update_conversation(session_id: str, body: dict[str, Any]) -> Any:
        updated = False
        if "title" in body and body["title"]:
            updated = conversation_store.rename_session(session_id, str(body["title"])) or updated
        if "archived" in body:
            updated = conversation_store.archive_session(session_id, bool(body["archived"])) or updated
        if not updated:
            return JSONResponse(status_code=404, content={"ok": False, "error": "SESSION_NOT_FOUND"})
        return {"ok": True, "session": conversation_store.get_session(session_id)}

    @app.delete("/conversations/{session_id}", dependencies=[Depends(require_local_auth)])
    async def delete_conversation(session_id: str) -> Any:
        ok = conversation_store.delete_session(session_id)
        if not ok:
            return JSONResponse(status_code=404, content={"ok": False, "error": "SESSION_NOT_FOUND"})
        return {"ok": True}

    @app.get("/conversations/{session_id}/export", dependencies=[Depends(require_local_auth)])
    async def export_conversation(session_id: str) -> Any:
        sess = conversation_store.export_session(session_id)
        if not sess:
            return JSONResponse(status_code=404, content={"ok": False, "error": "SESSION_NOT_FOUND"})
        return {"ok": True, "export": sess}

    return app


def main() -> None:
    import uvicorn

    cfg = load_config()
    app = create_app(config=cfg)
    uvicorn.run(app, host=cfg.host, port=cfg.port, log_level="info")


if __name__ == "__main__":
    main()
