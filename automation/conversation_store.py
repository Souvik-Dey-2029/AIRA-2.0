from __future__ import annotations

import json
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any

DEFAULT_DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def _now() -> float:
    return time.time()


class ConversationStore:
    """Persistent SQLite-backed text conversation history under E:\\...\\data\\conversations.db."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        if db_path is None:
            DEFAULT_DATA_DIR.mkdir(parents=True, exist_ok=True)
            db_path = DEFAULT_DATA_DIR / "conversations.db"
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    archived INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS messages (
                    message_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    task_id TEXT,
                    tool_summary_json TEXT,
                    error TEXT,
                    FOREIGN KEY(session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id, created_at)")
            conn.commit()

    def create_session(self, title: str = "New Conversation") -> dict[str, Any]:
        now = _now()
        session_id = f"sess_{uuid.uuid4().hex[:12]}"
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO sessions (session_id, title, created_at, updated_at, archived) VALUES (?, ?, ?, ?, 0)",
                (session_id, title.strip() or "New Conversation", now, now),
            )
            conn.commit()
        return {
            "session_id": session_id,
            "title": title.strip() or "New Conversation",
            "created_at": now,
            "updated_at": now,
            "archived": False,
        }

    def rename_session(self, session_id: str, title: str) -> bool:
        now = _now()
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE sessions SET title = ?, updated_at = ? WHERE session_id = ?",
                (title.strip() or "Untitled", now, session_id),
            )
            conn.commit()
            return cur.rowcount > 0

    def archive_session(self, session_id: str, archived: bool = True) -> bool:
        now = _now()
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE sessions SET archived = ?, updated_at = ? WHERE session_id = ?",
                (int(archived), now, session_id),
            )
            conn.commit()
            return cur.rowcount > 0

    def delete_session(self, session_id: str) -> bool:
        with self._connect() as conn:
            conn.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
            cur = conn.execute("DELETE FROM sessions WHERE session_id = ?", (session_id,))
            conn.commit()
            return cur.rowcount > 0

    def list_sessions(self, include_archived: bool = False, limit: int = 100) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if include_archived:
                rows = conn.execute(
                    "SELECT * FROM sessions ORDER BY updated_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM sessions WHERE archived = 0 ORDER BY updated_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            return [
                {
                    "session_id": r["session_id"],
                    "title": r["title"],
                    "created_at": r["created_at"],
                    "updated_at": r["updated_at"],
                    "archived": bool(r["archived"]),
                }
                for r in rows
            ]

    def get_session(self, session_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            r = conn.execute("SELECT * FROM sessions WHERE session_id = ?", (session_id,)).fetchone()
            if not r:
                return None
            return {
                "session_id": r["session_id"],
                "title": r["title"],
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
                "archived": bool(r["archived"]),
                "messages": self.get_messages(session_id),
            }

    def add_message(
        self,
        session_id: str,
        role: str,
        content: str,
        task_id: str | None = None,
        tool_summary: dict[str, Any] | list[Any] | None = None,
        error: str | None = None,
    ) -> dict[str, Any]:
        now = _now()
        msg_id = f"msg_{uuid.uuid4().hex[:12]}"
        with self._connect() as conn:
            # Ensure session exists
            exists = conn.execute("SELECT 1 FROM sessions WHERE session_id = ?", (session_id,)).fetchone()
            if not exists:
                conn.execute(
                    "INSERT INTO sessions (session_id, title, created_at, updated_at, archived) VALUES (?, ?, ?, ?, 0)",
                    (session_id, "Conversation", now, now),
                )
            conn.execute(
                """
                INSERT INTO messages (message_id, session_id, role, content, created_at, task_id, tool_summary_json, error)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    msg_id,
                    session_id,
                    role,
                    content,
                    now,
                    task_id,
                    json.dumps(tool_summary) if tool_summary is not None else None,
                    error,
                ),
            )
            conn.execute("UPDATE sessions SET updated_at = ? WHERE session_id = ?", (now, session_id))
            conn.commit()
        return {
            "message_id": msg_id,
            "session_id": session_id,
            "role": role,
            "content": content,
            "created_at": now,
            "task_id": task_id,
            "tool_summary": tool_summary,
            "error": error,
        }

    def get_messages(self, session_id: str, limit: int = 500) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM messages WHERE session_id = ? ORDER BY created_at ASC LIMIT ?",
                (session_id, limit),
            ).fetchall()
            return [
                {
                    "message_id": r["message_id"],
                    "session_id": r["session_id"],
                    "role": r["role"],
                    "content": r["content"],
                    "created_at": r["created_at"],
                    "task_id": r["task_id"],
                    "tool_summary": json.loads(r["tool_summary_json"]) if r["tool_summary_json"] else None,
                    "error": r["error"],
                }
                for r in rows
            ]

    def search_messages(self, query: str, limit: int = 50) -> list[dict[str, Any]]:
        q = f"%{query.strip()}%"
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT m.*, s.title as session_title
                FROM messages m
                JOIN sessions s ON s.session_id = m.session_id
                WHERE m.content LIKE ? OR s.title LIKE ?
                ORDER BY m.created_at DESC
                LIMIT ?
                """,
                (q, q, limit),
            ).fetchall()
            return [
                {
                    "message_id": r["message_id"],
                    "session_id": r["session_id"],
                    "session_title": r["session_title"],
                    "role": r["role"],
                    "content": r["content"],
                    "created_at": r["created_at"],
                    "task_id": r["task_id"],
                    "error": r["error"],
                }
                for r in rows
            ]

    def export_session(self, session_id: str) -> dict[str, Any] | None:
        return self.get_session(session_id)
