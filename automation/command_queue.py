"""Single-flight execution queue with command-ID & semantic deduplication and instant interruption."""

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

    def to_dict(self) -> dict[str, Any]:
        return {
            "command_id": self.command_id,
            "action": self.action,
            "ok": self.ok,
            "verified": self.verified,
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
    """Guarantees one command executes at a time, never duplicates, and can be interrupted immediately."""

    def __init__(self, dedup_window_seconds: float = 3.5, max_cache_size: int = 200) -> None:
        self._lock = asyncio.Lock()
        self._dedup_window = dedup_window_seconds
        self._max_cache_size = max_cache_size

        # Exact command_id idempotency cache (never re-execute the same command_id)
        self._id_cache: dict[str, ExecutionResult] = {}
        # Semantic fingerprint cache: fingerprint -> (timestamp, ExecutionResult)
        self._fingerprint_cache: dict[str, tuple[float, ExecutionResult]] = {}
        # Active execution state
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

    async def execute(
        self,
        command_id: str | None,
        action: str,
        params: dict[str, Any],
        runner: Callable[[], Awaitable[ExecutionResult]],
        allow_semantic_repeat: bool = False,
    ) -> ExecutionResult:
        cmd_id = (command_id or "").strip() or f"cmd_{uuid.uuid4().hex[:12]}"
        fingerprint = self.build_fingerprint(action, params)
        now = time.monotonic()

        # 1. Exact command_id idempotency check (never retry an already-handled command)
        if cmd_id in self._id_cache:
            cached = self._id_cache[cmd_id]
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
            )

        # 2. If identical action is already currently running, suppress duplicate
        if self._active_fingerprint == fingerprint and not allow_semantic_repeat:
            return ExecutionResult(
                command_id=cmd_id,
                action=action,
                ok=True,
                verified=False,
                message="Identical action is already in progress; skipped duplicate request.",
                deduplicated=True,
            )

        # 3. Semantic deduplication for rapid repeated callbacks / interim transcripts
        if not allow_semantic_repeat and fingerprint in self._fingerprint_cache:
            prev_ts, prev_res = self._fingerprint_cache[fingerprint]
            if prev_res.ok and (now - prev_ts) <= self._dedup_window:
                return ExecutionResult(
                    command_id=cmd_id,
                    action=prev_res.action,
                    ok=prev_res.ok,
                    verified=prev_res.verified,
                    message=prev_res.message,
                    data=prev_res.data,
                    deduplicated=True,
                    requires_confirmation=prev_res.requires_confirmation,
                    context=prev_res.context,
                )

        # 4. Acquire single-flight execution lock so actions execute strictly sequentially
        async with self._lock:
            # Re-check caches after waiting for lock
            if cmd_id in self._id_cache:
                cached = self._id_cache[cmd_id]
                return ExecutionResult(
                    command_id=cmd_id,
                    action=cached.action,
                    ok=cached.ok,
                    verified=cached.verified,
                    message=cached.message,
                    data=cached.data,
                    deduplicated=True,
                    context=cached.context,
                )

            now_locked = time.monotonic()
            if not allow_semantic_repeat and fingerprint in self._fingerprint_cache:
                prev_ts, prev_res = self._fingerprint_cache[fingerprint]
                if prev_res.ok and (now_locked - prev_ts) <= self._dedup_window:
                    return ExecutionResult(
                        command_id=cmd_id,
                        action=prev_res.action,
                        ok=prev_res.ok,
                        verified=prev_res.verified,
                        message=prev_res.message,
                        data=prev_res.data,
                        deduplicated=True,
                        context=prev_res.context,
                    )

            self._interrupt_event.clear()
            self._active_command_id = cmd_id
            self._active_fingerprint = fingerprint

            task = asyncio.create_task(runner())
            self._active_task = task
            try:
                result = await task
                result.command_id = cmd_id
                self._id_cache[cmd_id] = result
                if result.ok and not result.interrupted:
                    self._fingerprint_cache[fingerprint] = (time.monotonic(), result)
                self._prune_caches()
                return result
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
