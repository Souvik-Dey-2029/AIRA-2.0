"""Local LLM Provider Abstraction for AIRA (Ollama, OpenAI-compatible, Mock).

Adapted from JARVIS providers/base.py, llm_ollama.py, llm_openai.py, registry.py
(Copyright (c) 2026 FatihMakes, CC BY-NC 4.0).
No local model is installed or downloaded in this phase.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class LLMConfig:
    provider_name: str = "mock"
    model: str = "unconfigured"
    base_url: str = "http://127.0.0.1:11434"
    timeout_sec: float = 30.0


@dataclass
class ToolCall:
    name: str
    arguments: Dict[str, Any] = field(default_factory=dict)


@dataclass
class LLMResponse:
    text: str = ""
    tool_calls: List[ToolCall] = field(default_factory=list)
    ok: bool = True
    error: Optional[str] = None


class BaseLLMProvider(ABC):
    def __init__(self, config: LLMConfig) -> None:
        self.config = config

    @abstractmethod
    async def plan(
        self,
        prompt: str,
        tools: List[Dict[str, Any]],
        context: Optional[Dict[str, Any]] = None,
    ) -> LLMResponse:
        ...


class MockLLMProvider(BaseLLMProvider):
    """Deterministic mock provider for testing orchestration without a local model."""

    def __init__(self, scripted_calls: Optional[List[ToolCall]] = None, reply_text: str = "Mock plan ready.") -> None:
        super().__init__(LLMConfig(provider_name="mock", model="mock-local-v1"))
        self._scripted_calls = list(scripted_calls or [])
        self._reply_text = reply_text

    async def plan(
        self,
        prompt: str,
        tools: List[Dict[str, Any]],
        context: Optional[Dict[str, Any]] = None,
    ) -> LLMResponse:
        if self._scripted_calls:
            return LLMResponse(text=self._reply_text, tool_calls=list(self._scripted_calls), ok=True)
        return LLMResponse(text=f"Mock response for: {prompt}", tool_calls=[], ok=True)


class OllamaProvider(BaseLLMProvider):
    """Ollama HTTP API adapter (configured when local model is installed)."""

    async def plan(
        self,
        prompt: str,
        tools: List[Dict[str, Any]],
        context: Optional[Dict[str, Any]] = None,
    ) -> LLMResponse:
        import httpx

        url = f"{self.config.base_url.rstrip('/')}/api/chat"
        payload = {
            "model": self.config.model,
            "messages": [{"role": "user", "content": prompt}],
            "stream": False,
        }
        try:
            async with httpx.AsyncClient(timeout=self.config.timeout_sec) as client:
                resp = await client.post(url, json=payload)
                resp.raise_for_status()
                data = resp.json()
                return LLMResponse(text=data.get("message", {}).get("content", ""), ok=True)
        except Exception as exc:
            return LLMResponse(ok=False, error=str(exc))


class OpenAICompatibleProvider(BaseLLMProvider):
    """OpenAI-compatible local endpoint adapter (LM Studio, vLLM, llama.cpp)."""

    async def plan(
        self,
        prompt: str,
        tools: List[Dict[str, Any]],
        context: Optional[Dict[str, Any]] = None,
    ) -> LLMResponse:
        import httpx

        url = f"{self.config.base_url.rstrip('/')}/v1/chat/completions"
        payload = {
            "model": self.config.model,
            "messages": [{"role": "user", "content": prompt}],
        }
        try:
            async with httpx.AsyncClient(timeout=self.config.timeout_sec) as client:
                resp = await client.post(url, json=payload)
                resp.raise_for_status()
                data = resp.json()
                text = data["choices"][0]["message"]["content"]
                return LLMResponse(text=text, ok=True)
        except Exception as exc:
            return LLMResponse(ok=False, error=str(exc))


class ProviderRegistry:
    def __init__(self) -> None:
        self._providers: Dict[str, BaseLLMProvider] = {}
        self._active: str = "mock"

    def register(self, name: str, provider: BaseLLMProvider) -> None:
        self._providers[name] = provider

    def set_active(self, name: str) -> None:
        if name not in self._providers:
            raise KeyError(f"Unknown provider: {name}")
        self._active = name

    def get_active(self) -> BaseLLMProvider:
        return self._providers[self._active]
