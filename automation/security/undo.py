"""Reversible action undo stack for AIRA.

Adapted from JARVIS core/undo.py (Copyright (c) 2026 FatihMakes, CC BY-NC 4.0).
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable, List, Optional


@dataclass
class UndoEntry:
    description: str
    undo_fn: Callable[[], str]
    created_at: float = field(default_factory=time.time)


class UndoManager:
    """Bounded LIFO stack of reversible automation actions."""

    def __init__(self, max_entries: int = 25) -> None:
        self._max_entries = max_entries
        self._stack: List[UndoEntry] = []

    def push(self, description: str, undo_fn: Callable[[], str]) -> None:
        self._stack.append(UndoEntry(description=description, undo_fn=undo_fn))
        if len(self._stack) > self._max_entries:
            self._stack.pop(0)

    def undo_last(self) -> tuple[bool, str]:
        if not self._stack:
            return False, "Nothing to undo."
        entry = self._stack.pop()
        try:
            detail = entry.undo_fn()
            return True, f"Undid '{entry.description}': {detail}"
        except Exception as exc:
            return False, f"Failed to undo '{entry.description}': {exc}"

    def history(self) -> List[str]:
        return [e.description for e in reversed(self._stack)]
