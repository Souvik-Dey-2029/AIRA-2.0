"""Single-flight sequential execution queue with idempotency, timeout handling, and instant interruption."""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable


@dataclass
class ExecutionResult:
    command_id: str
    action: str
    ok: bool
    verified: bool
    message: str
    data: dict[str, Any] = field(default_factory=dict)
    deduplicated: bool = False
    interrupted: bool = False
    requires_confirmation: bool = False
    error_code: str | None = None
    context: dict[str, Any] = field(default_factory=dict)
    target: str = ""
    verification: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "action_id": self.command_id,
            "command_id": self.command_id,
            "target": self.target or self.context.get("active_app", "unknown"),
            "action": self.action,
            "ok": self.ok,
            "verified": self.verified,
            "verification": self.verification or {"verified": self.verified},
            "message": self.message,
            "data": self.data,
            "deduplicated": self.deduplicated,
            "interrupted": self.interrupted,
            "requires_confirmation": self.requires_confirmation,
            "error_code": self.error_code,
            "context": self.context,
        }


class InterruptedError(Exception):
    """Raised when the user interrupts an ongoing automation command."""


class CommandExecutionQueue:
    """Guarantees one command executes at a time, enforces timeouts, never duplicates, and supports instant cancellation."""

    def __init__(
        self,
        dedup_window_seconds: float = 3.5,
        max_cache_size: int = 200,
        default_timeout_seconds: float = 25.0,
    ) -> None:
        self._lock = asyncio.Lock()
        self._dedup_window = dedup_window_seconds
        self._max_cache_size = max_cache_size
        self._default_timeout = default_timeout_seconds

        self._id_cache: dict[str, ExecutionResult] = {}
        self._fingerprint_cache: dict[str, tuple[float, ExecutionResult]] = {}
        self._active_command_id: str | None = None
        self._active_fingerprint: str | None = None
        self._active_task: asyncio.Task[Any] | None = None
        self._interrupt_event = asyncio.Event()

    @staticmethod
    def build_fingerprint(action: str, params: dict[str, Any]) -> str:
        canonical = json.dumps(params, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        return f"{action.lower()}::{canonical}"

    @property
    def is_busy(self) -> bool:
        return self._active_command_id is not None

    @property
    def active_command_id(self) -> str | None:
        return self._active_command_id

    def check_interrupted(self) -> None:
        if self._interrupt_event.is_set():
            raise InterruptedError("Automation action was interrupted by the user.")

    def interrupt(self) -> dict[str, Any]:
        """Immediately signal and cancel any ongoing automation action."""
        was_running = self._active_command_id is not None
        interrupted_id = self._active_command_id
        self._interrupt_event.set()
        if self._active_task and not self._active_task.done():
            self._active_task.cancel()
        return {
            "ok": True,
            "interrupted": was_running,
            "action_id": interrupted_id,
            "command_id": interrupted_id,
            "message": (
                f"Interrupted running action ({interrupted_id})."
                if was_running
                else "No automation action was running."
            ),
        }

    def _prune_caches(self) -> None:
        now = time.monotonic()
        expired_fp = [
            fp for fp, (ts, _) in self._fingerprint_cache.items() if now - ts > self._dedup_window * 2
        ]
        for fp in expired_fp:
            self._fingerprint_cache.pop(fp, None)

        if len(self._id_cache) > self._max_cache_size:
            excess = len(self._id_cache) - self._max_cache_size
            for key in list(self._id_cache.keys())[:excess]:
                self._id_cache.pop(key, None)

    def _copy_dedup(self, cmd_id: str, cached: ExecutionResult) -> ExecutionResult:
        return ExecutionResult(
            command_id=cmd_id,
            action=cached.action,
            ok=cached.ok,
            verified=cached.verified,
            message=cached.message,
            data=cached.data,
            deduplicated=True,
            requires_confirmation=cached.requires_confirmation,
            error_code=cached.error_code,
            context=cached.context,
            target=cached.target,
            verification=cached.verification,
        )

    async def execute(
        self,
        command_id: str | None,
        action: str,
        params: dict[str, Any],
        runner: Callable[[], Awaitable[ExecutionResult]],
        allow_semantic_repeat: bool = False,
        timeout_seconds: float | None = None,
    ) -> ExecutionResult:
        cmd_id = (command_id or "").strip() or f"cmd_{uuid.uuid4().hex[:12]}"
        fingerprint = self.build_fingerprint(action, params)
        now = time.monotonic()

        if cmd_id in self._id_cache:
            return self._copy_dedup(cmd_id, self._id_cache[cmd_id])

        if self._active_fingerprint == fingerprint and not allow_semantic_repeat:
            return ExecutionResult(
                command_id=cmd_id,
                action=action,
                ok=True,
                verified=False,
                message="Identical action is already in progress; skipped duplicate request.",
                deduplicated=True,
            )

        if not allow_semantic_repeat and fingerprint in self._fingerprint_cache:
            prev_ts, prev_res = self._fingerprint_cache[fingerprint]
            if prev_res.ok and (now - prev_ts) <= self._dedup_window:
                return self._copy_dedup(cmd_id, prev_res)

        async with self._lock:
            if cmd_id in self._id_cache:
                return self._copy_dedup(cmd_id, self._id_cache[cmd_id])

            now_locked = time.monotonic()
            if not allow_semantic_repeat and fingerprint in self._fingerprint_cache:
                prev_ts, prev_res = self._fingerprint_cache[fingerprint]
                if prev_res.ok and (now_locked - prev_ts) <= self._dedup_window:
                    return self._copy_dedup(cmd_id, prev_res)

            self._interrupt_event.clear()
            self._active_command_id = cmd_id
            self._active_fingerprint = fingerprint

            task = asyncio.create_task(runner())
            self._active_task = task
            effective_timeout = timeout_seconds if timeout_seconds is not None else self._default_timeout
            try:
                result = await asyncio.wait_for(task, timeout=effective_timeout)
                result.command_id = cmd_id
                self._id_cache[cmd_id] = result
                if result.ok and not result.interrupted and not result.requires_confirmation:
                    self._fingerprint_cache[fingerprint] = (time.monotonic(), result)
                self._prune_caches()
                return result
            except asyncio.TimeoutError:
                task.cancel()
                return ExecutionResult(
                    command_id=cmd_id,
                    action=action,
                    ok=False,
                    verified=False,
                    error_code="TIMEOUT",
                    message=f"Action '{action}' timed out after {effective_timeout:.1f}s. You can retry or check if the target app is responsive.",
                )
            except (asyncio.CancelledError, InterruptedError):
                return ExecutionResult(
                    command_id=cmd_id,
                    action=action,
                    ok=False,
                    verified=False,
                    interrupted=True,
                    error_code="INTERRUPTED",
                    message="Action was interrupted by the user.",
                )
            finally:
                self._active_command_id = None
                self._active_fingerprint = None
                self._active_task = None
                self._interrupt_event.clear()
