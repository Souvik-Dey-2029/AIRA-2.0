"""Agent Orchestration & Verified Tool Execution for AIRA.

Adapted from JARVIS core/tasks/engine.py & tools.py (Copyright (c) 2026 FatihMakes, CC BY-NC 4.0).
Connects: Input -> Memory Retrieval -> Local LLM Plan -> Tool Validation ->
SecurityGate -> Execution -> Verification -> Episodic Memory.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional

from automation.memory.engine import MemoryEngine
from automation.providers.base import BaseLLMProvider
from automation.security.confirm import RiskTier, SecurityGate


@dataclass
class ToolSpec:
    name: str
    description: str
    required_args: List[str] = field(default_factory=list)
    risk: RiskTier = RiskTier.LOW
    handler: Optional[Callable[[Dict[str, Any]], Awaitable[Dict[str, Any]]]] = None


@dataclass
class AgentResult:
    ok: bool
    message: str
    tool_results: List[Dict[str, Any]] = field(default_factory=list)
    pending_confirmation_id: Optional[str] = None
    cancelled: bool = False
    error_code: Optional[str] = None


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: Dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        self._tools[spec.name] = spec

    def get(self, name: str) -> Optional[ToolSpec]:
        return self._tools.get(name)

    def schemas(self) -> List[Dict[str, Any]]:
        return [
            {
                "name": t.name,
                "description": t.description,
                "required_args": t.required_args,
                "risk": t.risk.value,
            }
            for t in self._tools.values()
        ]


class AgentOrchestrator:
    def __init__(
        self,
        provider: BaseLLMProvider,
        registry: ToolRegistry,
        memory: MemoryEngine,
        security: SecurityGate,
    ) -> None:
        self._provider = provider
        self._registry = registry
        self._memory = memory
        self._security = security
        self._cancel_requested = False

    def cancel(self) -> None:
        self._cancel_requested = True

    def reset_cancel(self) -> None:
        self._cancel_requested = False

    async def run_request(self, user_input: str) -> AgentResult:
        self.reset_cancel()
        if self._security.is_paused:
            return AgentResult(ok=False, message="Automation is currently paused.", error_code="PAUSED")

        self._memory.push_turn("user", user_input)
        relevant_memories = self._memory.search(user_input, limit=4)

        plan = await self._provider.plan(
            prompt=user_input,
            tools=self._registry.schemas(),
            context={"memories": relevant_memories, "active": self._memory.get_active_context()},
        )
        if not plan.ok:
            self._memory.record_episode("agent_plan", "plan", False, "Planning failed", error=plan.error)
            return AgentResult(ok=False, message=f"Planning failed: {plan.error}", error_code="PLAN_FAILED")

        results: List[Dict[str, Any]] = []
        for call in plan.tool_calls:
            if self._cancel_requested:
                return AgentResult(ok=False, message="Task cancelled by user.", cancelled=True, error_code="CANCELLED")

            spec = self._registry.get(call.name)
            if spec is None or spec.handler is None:
                return AgentResult(
                    ok=False,
                    message=f"Unknown or unregistered tool '{call.name}'.",
                    error_code="UNKNOWN_TOOL",
                )

            missing = [arg for arg in spec.required_args if arg not in call.arguments]
            if missing:
                return AgentResult(
                    ok=False,
                    message=f"Missing required arguments for '{call.name}': {', '.join(missing)}.",
                    error_code="INVALID_ARGS",
                )

            if spec.risk == RiskTier.HIGH:
                conf = self._security.request_confirmation(
                    action=call.name,
                    risk=spec.risk,
                    summary=f"Confirm high-risk action '{call.name}'",
                    params=call.arguments,
                )
                return AgentResult(
                    ok=False,
                    message=f"Confirmation required before executing '{call.name}'.",
                    pending_confirmation_id=conf.confirmation_id,
                    error_code="CONFIRMATION_REQUIRED",
                )

            try:
                res = await spec.handler(call.arguments)
                results.append({"tool": call.name, "result": res})
                ok = bool(res.get("ok", True))
                self._memory.record_episode(
                    "agent_tool",
                    call.name,
                    ok,
                    str(res.get("message", "Executed")),
                    error=None if ok else str(res.get("error", "Tool failed")),
                )
                if not ok:
                    return AgentResult(
                        ok=False,
                        message=f"Tool '{call.name}' failed: {res.get('error', 'unknown error')}",
                        tool_results=results,
                        error_code="TOOL_FAILED",
                    )
            except asyncio.CancelledError:
                return AgentResult(ok=False, message="Task cancelled.", cancelled=True, error_code="CANCELLED")
            except Exception as exc:
                self._memory.record_episode("agent_tool", call.name, False, "Exception", error=str(exc))
                return AgentResult(
                    ok=False,
                    message=f"Tool '{call.name}' raised an error: {exc}",
                    tool_results=results,
                    error_code="TOOL_EXCEPTION",
                )

        final_msg = plan.text or "Completed."
        self._memory.push_turn("assistant", final_msg)
        return AgentResult(ok=True, message=final_msg, tool_results=results)
