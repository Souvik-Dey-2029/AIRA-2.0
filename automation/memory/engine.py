"""Unified Memory Engine for AIRA (Short-term, Long-term, Episodic, Semantic).

Adapted from JARVIS memory/memory_manager.py (Copyright (c) 2026 FatihMakes, CC BY-NC 4.0).
Uses SQLite for durable, single-source-of-truth persistence with JSON export/backup.
"""

from __future__ import annotations

import json
import re
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from threading import Lock
from typing import Any, Dict, List, Optional

SECRET_KEY_PATTERNS = re.compile(
    r"(password|passwd|api[_-]?key|secret|token|bearer|private[_-]?key|cookie)",
    re.IGNORECASE,
)

VALID_CATEGORIES = frozenset({
    "identity", "preferences", "projects", "relationships", "wishes", "notes"
})


class MemoryEngine:
    """SQLite-backed memory engine with short-term, long-term, episodic, and semantic retrieval."""

    def __init__(self, db_path: Optional[Path] = None) -> None:
        self._db_path = Path(db_path) if db_path else (Path.home() / ".aira" / "memory.db")
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = Lock()
        self._short_term: List[Dict[str, Any]] = []
        self._active_context: Dict[str, Any] = {}
        self._init_db()

    @contextmanager
    def _connect(self):
        conn = sqlite3.connect(str(self._db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS long_term_memory (
                    category TEXT NOT NULL,
                    key TEXT NOT NULL,
                    value TEXT NOT NULL,
                    updated_at REAL NOT NULL,
                    PRIMARY KEY (category, key)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS episodic_memory (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_name TEXT NOT NULL,
                    action TEXT NOT NULL,
                    ok INTEGER NOT NULL,
                    summary TEXT NOT NULL,
                    error TEXT,
                    created_at REAL NOT NULL
                )
                """
            )
            conn.commit()

    # ── Short-Term Memory ────────────────────────────────────────────────────
    def push_turn(self, role: str, content: str, max_turns: int = 24) -> None:
        self._short_term.append({"role": role, "content": content, "ts": time.time()})
        if len(self._short_term) > max_turns:
            self._short_term = self._short_term[-max_turns:]

    def get_recent_turns(self, limit: int = 10) -> List[Dict[str, Any]]:
        return list(self._short_term[-limit:])

    def update_active_context(self, **kwargs: Any) -> None:
        self._active_context.update(kwargs)

    def get_active_context(self) -> Dict[str, Any]:
        return dict(self._active_context)

    # ── Long-Term Memory ─────────────────────────────────────────────────────
    def save_fact(self, category: str, key: str, value: str) -> tuple[bool, str]:
        cat = (category or "notes").strip().lower()
        if cat not in VALID_CATEGORIES:
            cat = "notes"
        if SECRET_KEY_PATTERNS.search(key) or SECRET_KEY_PATTERNS.search(value):
            return False, "Refused to store potential secret, password, or token in memory."
        clean_val = value.strip()[:380]
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO long_term_memory (category, key, value, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(category, key) DO UPDATE SET
                    value = excluded.value,
                    updated_at = excluded.updated_at
                """,
                (cat, key.strip(), clean_val, time.time()),
            )
            conn.commit()
        return True, f"Saved {cat}.{key}"

    def get_fact(self, category: str, key: str) -> Optional[str]:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT value FROM long_term_memory WHERE category = ? AND key = ?",
                (category.strip().lower(), key.strip()),
            ).fetchone()
            return row["value"] if row else None

    def delete_fact(self, category: str, key: str) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM long_term_memory WHERE category = ? AND key = ?",
                (category.strip().lower(), key.strip()),
            )
            conn.commit()
            return cur.rowcount > 0

    def list_facts(self, category: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            if category:
                rows = conn.execute(
                    "SELECT category, key, value, updated_at FROM long_term_memory WHERE category = ? ORDER BY updated_at DESC",
                    (category.strip().lower(),),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT category, key, value, updated_at FROM long_term_memory ORDER BY updated_at DESC"
                ).fetchall()
            return [dict(r) for r in rows]

    # ── Episodic Memory ──────────────────────────────────────────────────────
    def record_episode(
        self, task_name: str, action: str, ok: bool, summary: str, error: Optional[str] = None
    ) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO episodic_memory (task_name, action, ok, summary, error, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (task_name, action, 1 if ok else 0, summary[:500], error, time.time()),
            )
            conn.commit()

    def get_recent_episodes(self, limit: int = 10) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT task_name, action, ok, summary, error, created_at FROM episodic_memory ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    # ── Semantic / Relevance Retrieval ───────────────────────────────────────
    def search(self, query: str, limit: int = 6) -> List[Dict[str, Any]]:
        tokens = [t.lower() for t in re.findall(r"[a-zA-Z0-9_]+", query or "") if len(t) > 1]
        if not tokens:
            return []
        facts = self.list_facts()
        scored: List[tuple[int, Dict[str, Any]]] = []
        for f in facts:
            hay = f"{f['category']} {f['key']} {f['value']}".lower()
            score = sum(2 if t in f["key"].lower() else 1 for t in tokens if t in hay)
            if score > 0:
                scored.append((score, f))
        scored.sort(key=lambda x: (-x[0], -x[1]["updated_at"]))
        return [item for _, item in scored[:limit]]

    # ── Backup & Export ──────────────────────────────────────────────────────
    def export_json(self) -> str:
        payload = {
            "long_term": self.list_facts(),
            "episodic": self.get_recent_episodes(limit=100),
        }
        return json.dumps(payload, indent=2)
