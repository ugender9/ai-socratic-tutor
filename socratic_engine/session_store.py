"""
session_store.py
-----------------
Persistence for sessions, messages, and hint progress, backed by SQLite
(Python's stdlib sqlite3 module -- no ORM, no extra dependency).

A "session" is one student's working conversation on one topic. Each
session tracks its own hint_level (see hint_manager.py for the rules
around when that climbs) so two students -- or the same student on two
topics -- never bleed into each other's scaffolding state.
"""

from __future__ import annotations

import datetime
import sqlite3
import uuid
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id          TEXT PRIMARY KEY,
    subject     TEXT NOT NULL,
    topic       TEXT NOT NULL DEFAULT '',
    hint_level  INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id  TEXT NOT NULL,
    role        TEXT NOT NULL,
    content     TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES sessions(id)
);
"""


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


class SessionStore:
    """One SessionStore wraps one SQLite database file.

    SQLite connections aren't free to share across threads, so each public
    method opens a short-lived connection rather than holding one open for
    the lifetime of the server. For a single-file local app under hackathon
    load this is simpler and safer than building a connection pool.
    """

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    # ------------------------------------------------------------------ #
    # Sessions
    # ------------------------------------------------------------------ #
    def create_session(self, subject: str, topic: str = "") -> dict:
        session_id = uuid.uuid4().hex
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO sessions (id, subject, topic, hint_level, created_at) "
                "VALUES (?, ?, ?, 0, ?)",
                (session_id, subject, topic, _now()),
            )
        return {"id": session_id, "subject": subject, "topic": topic, "hint_level": 0}

    def get_session(self, session_id: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM sessions WHERE id = ?", (session_id,)
            ).fetchone()
        return dict(row) if row else None

    def set_hint_level(self, session_id: str, hint_level: int) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE sessions SET hint_level = ? WHERE id = ?",
                (hint_level, session_id),
            )

    def delete_session(self, session_id: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
            conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))

    # ------------------------------------------------------------------ #
    # Messages
    # ------------------------------------------------------------------ #
    def add_message(self, session_id: str, role: str, content: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO messages (session_id, role, content, created_at) "
                "VALUES (?, ?, ?, ?)",
                (session_id, role, content, _now()),
            )

    def get_messages(self, session_id: str) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT role, content, created_at FROM messages "
                "WHERE session_id = ? ORDER BY id ASC",
                (session_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_history_for_llm(self, session_id: str) -> list[dict]:
        """Same as get_messages but trimmed to the {role, content} shape the
        LLM APIs expect, with our internal roles mapped to "user"/"assistant".
        """
        return [
            {"role": "assistant" if m["role"] == "tutor" else "user", "content": m["content"]}
            for m in self.get_messages(session_id)
        ]
