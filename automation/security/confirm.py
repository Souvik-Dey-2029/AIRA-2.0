"""Tiered risk classification, confirmation gates, and global pause/stop.

Adapted from JARVIS core/confirm.py (Copyright (c) 2026 FatihMakes, CC BY-NC 4.0).
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, Optional


class RiskTier(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


@dataclass
class PendingConfirmation:
    confirmation_id: str
    action: str
    risk: RiskTier
    summary: str
    params: Dict[str, Any] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)
    expires_at: float = field(default_factory=lambda: time.time() + 120.0)


class SecurityGate:
    """Enforces risk-based confirmation and global automation pause/stop."""

    def __init__(self) -> None:
        self._paused: bool = False
        self._pending: Dict[str, PendingConfirmation] = {}

    @property
    def is_paused(self) -> bool:
        return self._paused

    def pause(self) -> None:
        self._paused = True

    def resume(self) -> None:
        self._paused = False

    def request_confirmation(
        self, action: str, risk: RiskTier, summary: str, params: Optional[Dict[str, Any]] = None
    ) -> PendingConfirmation:
        cid = f"conf_{uuid.uuid4().hex[:10]}"
        item = PendingConfirmation(
            confirmation_id=cid,
            action=action,
            risk=risk,
            summary=summary,
            params=dict(params or {}),
        )
        self._pending[cid] = item
        return item

    def consume_confirmation(self, confirmation_id: str) -> Optional[PendingConfirmation]:
        item = self._pending.pop(confirmation_id, None)
        if item is None:
            return None
        if time.time() > item.expires_at:
            return None
        return item

    def list_pending(self) -> list[PendingConfirmation]:
        now = time.time()
        expired = [k for k, v in self._pending.items() if now > v.expires_at]
        for k in expired:
            del self._pending[k]
        return list(self._pending.values())
