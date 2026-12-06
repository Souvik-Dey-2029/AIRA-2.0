from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable

VALID_STATUSES = (
    "queued",
    "running",
    "waiting_for_confirmation",
    "paused",
    "completed",
    "failed",
    "cancelled",
)

DEFAULT_DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def _now() -> float:
    return time.time()


@dataclass
class TaskRecord:
    task_id: str
    name: str
    user_request: str
    created_at: float
    started_at: float | None = None
    updated_at: float = field(default_factory=_now)
    status: str = "queued"
    progress: float | None = None
    current_step: str = "Queued"
    logs: list[dict[str, Any]] = field(default_factory=list)
    required_permissions: list[str] = field(default_factory=list)
    pending_confirmations: list[dict[str, Any]] = field(default_factory=list)
    result: Any = None
    error: str | None = None
    cancelled: bool = False
    task_type: str = "online"  # "online" | "desktop"
    supports_pause: bool = False
    supports_cancel: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "name": self.name,
            "user_request": self.user_request,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "updated_at": self.updated_at,
            "status": self.status,
            "progress": self.progress,
            "current_step": self.current_step,
            "logs": self.logs,
            "required_permissions": self.required_permissions,
            "pending_confirmations": self.pending_confirmations,
            "result": self.result,
            "error": self.error,
            "cancelled": self.cancelled,
            "task_type": self.task_type,
            "supports_pause": self.supports_pause,
            "supports_cancel": self.supports_cancel,
        }


TaskRunner = Callable[["TaskContext"], Awaitable[Any]]


class TaskContext:
    """Execution context passed to a background task runner."""

    def __init__(self, manager: "BackgroundTaskManager", task_id: str) -> None:
        self._manager = manager
        self.task_id = task_id

    async def log(self, message: str, level: str = "INFO") -> None:
        await self._manager.append_log(self.task_id, message, level=level)

    async def set_progress(self, progress: float | None, step: str | None = None) -> None:
        await self._manager.update_progress(self.task_id, progress=progress, current_step=step)

    async def check_pause_or_cancel(self) -> None:
        """Cooperative checkpoint: blocks while paused, raises CancelledError if cancelled."""
        await self._manager.wait_if_paused(self.task_id)
        if self._manager.is_cancelled(self.task_id):
            raise asyncio.CancelledError("Task cancelled by user")


class BackgroundTaskManager:
    """Persistent SQLite-backed background task manager with bounded concurrency."""

    def __init__(
        self,
        db_path: str | Path | None = None,
        max_concurrent_online: int = 4,
    ) -> None:
        if db_path is None:
            DEFAULT_DATA_DIR.mkdir(parents=True, exist_ok=True)
            db_path = DEFAULT_DATA_DIR / "tasks.db"
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

        self._max_concurrent_online = max(1, int(max_concurrent_online))
        self._online_sem: asyncio.Semaphore | None = None
        self._desktop_lock: asyncio.Lock | None = None
        self._db_lock = asyncio.Lock()
        self._pause_events: dict[str, asyncio.Event] = {}
        self._running_handles: dict[str, asyncio.Task[Any]] = {}
        self._runners: dict[str, TaskRunner] = {}

        self._init_db()
        self.recover_interrupted_tasks()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS tasks (
                    task_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    user_request TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    started_at REAL,
                    updated_at REAL NOT NULL,
                    status TEXT NOT NULL,
                    progress REAL,
                    current_step TEXT,
                    logs_json TEXT NOT NULL,
                    required_permissions_json TEXT NOT NULL,
                    pending_confirmations_json TEXT NOT NULL,
                    result_json TEXT,
                    error TEXT,
                    cancelled INTEGER NOT NULL DEFAULT 0,
                    task_type TEXT NOT NULL DEFAULT 'online',
                    supports_pause INTEGER NOT NULL DEFAULT 0,
                    supports_cancel INTEGER NOT NULL DEFAULT 1
                )
                """
            )
            conn.commit()

    def recover_interrupted_tasks(self) -> int:
        """Mark any tasks left in queued/running/paused/waiting_for_confirmation after restart as failed."""
        now = _now()
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT task_id, logs_json FROM tasks WHERE status IN ('queued', 'running', 'paused', 'waiting_for_confirmation')"
            ).fetchall()
            for row in rows:
                logs = json.loads(row["logs_json"] or "[]")
                logs.append({"ts": now, "level": "ERROR", "message": "Task interrupted by service restart."})
                conn.execute(
                    """
                    UPDATE tasks
                    SET status = 'failed',
                        error = 'Interrupted by service restart',
                        current_step = 'Interrupted',
                        updated_at = ?,
                        logs_json = ?
                    WHERE task_id = ?
                    """,
                    (now, json.dumps(logs), row["task_id"]),
                )
            conn.commit()
            return len(rows)

    def _row_to_record(self, row: sqlite3.Row) -> TaskRecord:
        return TaskRecord(
            task_id=row["task_id"],
            name=row["name"],
            user_request=row["user_request"],
            created_at=row["created_at"],
            started_at=row["started_at"],
            updated_at=row["updated_at"],
            status=row["status"],
            progress=row["progress"],
            current_step=row["current_step"] or "",
            logs=json.loads(row["logs_json"] or "[]"),
            required_permissions=json.loads(row["required_permissions_json"] or "[]"),
            pending_confirmations=json.loads(row["pending_confirmations_json"] or "[]"),
            result=json.loads(row["result_json"]) if row["result_json"] is not None else None,
            error=row["error"],
            cancelled=bool(row["cancelled"]),
            task_type=row["task_type"],
            supports_pause=bool(row["supports_pause"]),
            supports_cancel=bool(row["supports_cancel"]),
        )

    def _save_record_sync(self, rec: TaskRecord) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO tasks (
                    task_id, name, user_request, created_at, started_at, updated_at,
                    status, progress, current_step, logs_json, required_permissions_json,
                    pending_confirmations_json, result_json, error, cancelled,
                    task_type, supports_pause, supports_cancel
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(task_id) DO UPDATE SET
                    name=excluded.name,
                    started_at=excluded.started_at,
                    updated_at=excluded.updated_at,
                    status=excluded.status,
                    progress=excluded.progress,
                    current_step=excluded.current_step,
                    logs_json=excluded.logs_json,
                    required_permissions_json=excluded.required_permissions_json,
                    pending_confirmations_json=excluded.pending_confirmations_json,
                    result_json=excluded.result_json,
                    error=excluded.error,
                    cancelled=excluded.cancelled,
                    task_type=excluded.task_type,
                    supports_pause=excluded.supports_pause,
                    supports_cancel=excluded.supports_cancel
                """,
                (
                    rec.task_id,
                    rec.name,
                    rec.user_request,
                    rec.created_at,
                    rec.started_at,
                    rec.updated_at,
                    rec.status,
                    rec.progress,
                    rec.current_step,
                    json.dumps(rec.logs),
                    json.dumps(rec.required_permissions),
                    json.dumps(rec.pending_confirmations),
                    json.dumps(rec.result) if rec.result is not None else None,
                    rec.error,
                    int(rec.cancelled),
                    rec.task_type,
                    int(rec.supports_pause),
                    int(rec.supports_cancel),
                ),
            )
            conn.commit()

    def get_task(self, task_id: str) -> TaskRecord | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
            return self._row_to_record(row) if row else None

    def list_tasks(self, status: str | None = None, limit: int = 100) -> list[TaskRecord]:
        with self._connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM tasks WHERE status = ? ORDER BY created_at DESC LIMIT ?",
                    (status, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM tasks ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            return [self._row_to_record(r) for r in rows]

    def get_task_logs(self, task_id: str) -> list[dict[str, Any]] | None:
        rec = self.get_task(task_id)
        return rec.logs if rec else None

    def get_task_output(self, task_id: str) -> dict[str, Any] | None:
        rec = self.get_task(task_id)
        if not rec:
            return None
        return {
            "task_id": rec.task_id,
            "status": rec.status,
            "result": rec.result,
            "error": rec.error,
        }

    def is_cancelled(self, task_id: str) -> bool:
        rec = self.get_task(task_id)
        return bool(rec and rec.cancelled)

    async def wait_if_paused(self, task_id: str) -> None:
        ev = self._pause_events.get(task_id)
        if ev is not None:
            await ev.wait()

    async def append_log(self, task_id: str, message: str, level: str = "INFO") -> None:
        async with self._db_lock:
            rec = self.get_task(task_id)
            if not rec:
                return
            now = _now()
            rec.logs.append({"ts": now, "level": level, "message": message})
            rec.updated_at = now
            self._save_record_sync(rec)

    async def update_progress(
        self,
        task_id: str,
        progress: float | None = None,
        current_step: str | None = None,
    ) -> None:
        async with self._db_lock:
            rec = self.get_task(task_id)
            if not rec:
                return
            if progress is not None:
                rec.progress = max(0.0, min(1.0, float(progress)))
            if current_step is not None:
                rec.current_step = current_step
            rec.updated_at = _now()
            self._save_record_sync(rec)

    async def create_task(
        self,
        name: str,
        user_request: str,
        runner: TaskRunner | None = None,
        task_type: str = "online",
        required_permissions: list[str] | None = None,
        supports_pause: bool = False,
        supports_cancel: bool = True,
    ) -> TaskRecord:
        if self._online_sem is None:
            self._online_sem = asyncio.Semaphore(self._max_concurrent_online)
        if self._desktop_lock is None:
            self._desktop_lock = asyncio.Lock()

        now = _now()
        task_id = f"task_{uuid.uuid4().hex[:12]}"
        rec = TaskRecord(
            task_id=task_id,
            name=name,
            user_request=user_request,
            created_at=now,
            updated_at=now,
            status="queued",
            current_step="Queued",
            logs=[{"ts": now, "level": "INFO", "message": f"Task '{name}' created."}],
            required_permissions=required_permissions or [],
            task_type=task_type if task_type in ("online", "desktop") else "online",
            supports_pause=supports_pause,
            supports_cancel=supports_cancel,
        )
        async with self._db_lock:
            self._save_record_sync(rec)

        ev = asyncio.Event()
        ev.set()
        self._pause_events[task_id] = ev

        if runner is not None:
            self._runners[task_id] = runner
            handle = asyncio.create_task(self._execute_task(task_id, runner))
            self._running_handles[task_id] = handle

        return rec

    async def _execute_task(self, task_id: str, runner: TaskRunner) -> None:
        rec = self.get_task(task_id)
        if not rec:
            return
        lock_ctx = self._desktop_lock if rec.task_type == "desktop" else self._online_sem
        assert lock_ctx is not None

        async with lock_ctx:
            async with self._db_lock:
                rec = self.get_task(task_id)
                if not rec or rec.cancelled:
                    return
                now = _now()
                rec.status = "running"
                rec.started_at = now
                rec.updated_at = now
                rec.current_step = "Running"
                rec.logs.append({"ts": now, "level": "INFO", "message": "Task started."})
                self._save_record_sync(rec)

            ctx = TaskContext(self, task_id)
            try:
                result = await runner(ctx)
                async with self._db_lock:
                    rec = self.get_task(task_id)
                    if rec and not rec.cancelled:
                        now = _now()
                        rec.status = "completed"
                        rec.progress = 1.0
                        rec.current_step = "Completed"
                        rec.result = result
                        rec.updated_at = now
                        rec.logs.append({"ts": now, "level": "INFO", "message": "Task completed."})
                        self._save_record_sync(rec)
            except asyncio.CancelledError:
                async with self._db_lock:
                    rec = self.get_task(task_id)
                    if rec:
                        now = _now()
                        rec.status = "cancelled"
                        rec.cancelled = True
                        rec.current_step = "Cancelled"
                        rec.updated_at = now
                        rec.logs.append({"ts": now, "level": "WARN", "message": "Task cancelled."})
                        self._save_record_sync(rec)
            except Exception as exc:
                async with self._db_lock:
                    rec = self.get_task(task_id)
                    if rec:
                        now = _now()
                        rec.status = "failed"
                        rec.error = str(exc)
                        rec.current_step = "Failed"
                        rec.updated_at = now
                        rec.logs.append({"ts": now, "level": "ERROR", "message": f"Task failed: {exc}"})
                        self._save_record_sync(rec)
            finally:
                self._running_handles.pop(task_id, None)

    async def pause_task(self, task_id: str) -> tuple[bool, str]:
        async with self._db_lock:
            rec = self.get_task(task_id)
            if not rec:
                return False, "TASK_NOT_FOUND"
            if not rec.supports_pause:
                return False, "PAUSE_NOT_SUPPORTED"
            if rec.status != "running":
                return False, f"INVALID_STATE:{rec.status}"
            ev = self._pause_events.get(task_id)
            if ev:
                ev.clear()
            now = _now()
            rec.status = "paused"
            rec.current_step = "Paused"
            rec.updated_at = now
            rec.logs.append({"ts": now, "level": "INFO", "message": "Task paused."})
            self._save_record_sync(rec)
            return True, "paused"

    async def resume_task(self, task_id: str) -> tuple[bool, str]:
        async with self._db_lock:
            rec = self.get_task(task_id)
            if not rec:
                return False, "TASK_NOT_FOUND"
            if rec.status != "paused":
                return False, f"INVALID_STATE:{rec.status}"
            ev = self._pause_events.get(task_id)
            if ev:
                ev.set()
            now = _now()
            rec.status = "running"
            rec.current_step = "Running"
            rec.updated_at = now
            rec.logs.append({"ts": now, "level": "INFO", "message": "Task resumed."})
            self._save_record_sync(rec)
            return True, "running"

    async def cancel_task(self, task_id: str) -> tuple[bool, str]:
        async with self._db_lock:
            rec = self.get_task(task_id)
            if not rec:
                return False, "TASK_NOT_FOUND"
            if not rec.supports_cancel:
                return False, "CANCEL_NOT_SUPPORTED"
            if rec.status in ("completed", "failed", "cancelled"):
                return False, f"ALREADY_TERMINAL:{rec.status}"
            now = _now()
            rec.cancelled = True
            rec.status = "cancelled"
            rec.current_step = "Cancelled"
            rec.updated_at = now
            rec.logs.append({"ts": now, "level": "WARN", "message": "Cancellation requested."})
            self._save_record_sync(rec)

        ev = self._pause_events.get(task_id)
        if ev:
            ev.set()
        handle = self._running_handles.get(task_id)
        if handle and not handle.done():
            handle.cancel()
        return True, "cancelled"

    async def retry_task(self, task_id: str) -> tuple[bool, TaskRecord | str]:
        rec = self.get_task(task_id)
        if not rec:
            return False, "TASK_NOT_FOUND"
        if rec.status != "failed":
            return False, f"NOT_RETRYABLE:{rec.status}"
        runner = self._runners.get(task_id)
        if runner is None:
            return False, "NO_RUNNER_AVAILABLE"
        new_rec = await self.create_task(
            name=rec.name,
            user_request=rec.user_request,
            runner=runner,
            task_type=rec.task_type,
            required_permissions=rec.required_permissions,
            supports_pause=rec.supports_pause,
            supports_cancel=rec.supports_cancel,
        )
        return True, new_rec
