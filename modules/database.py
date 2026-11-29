"""User-scoped SQLite persistence, including durable transcript chat history.

The original ``users`` and ``analyses`` tables are retained so existing local
accounts and transcripts remain usable. Connections are short lived and never
shared between Streamlit sessions or threads.
"""

from __future__ import annotations

import json
import math
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator


class DatabaseError(RuntimeError):
    """A safe, user-facing persistence or ownership error."""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Database:
    """Persistent store. All public content operations require an owner ID."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path).expanduser().resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.init()

    @contextmanager
    def connection(self, *, immediate: bool = False) -> Iterator[sqlite3.Connection]:
        """Internal transaction helper; roll back every failed transaction."""
        connection = sqlite3.connect(str(self.path), timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 30000")
        try:
            if immediate:
                connection.execute("BEGIN IMMEDIATE")
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def init(self) -> None:
        """Apply additive, idempotent schema changes without replacing records."""
        with self.connection() as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    username TEXT NOT NULL COLLATE NOCASE UNIQUE,
                    password_hash BLOB NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS analyses (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    source_type TEXT NOT NULL,
                    source_ref TEXT,
                    language TEXT,
                    duration_seconds REAL NOT NULL DEFAULT 0,
                    word_count INTEGER NOT NULL DEFAULT 0,
                    transcript TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    is_pinned INTEGER NOT NULL DEFAULT 0,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS auth_identities (
                    issuer TEXT NOT NULL,
                    subject TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    PRIMARY KEY (issuer, subject),
                    UNIQUE (issuer, user_id),
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_analyses_user_created
                    ON analyses(user_id, created_at DESC);
                CREATE UNIQUE INDEX IF NOT EXISTS idx_analyses_owner
                    ON analyses(id, user_id);
                CREATE TABLE IF NOT EXISTS chat_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
                    content TEXT NOT NULL,
                    sources_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (session_id, user_id)
                        REFERENCES analyses(id, user_id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_chat_owner_session
                    ON chat_messages(user_id, session_id, id);
                CREATE TABLE IF NOT EXISTS auth_attempts (
                    username TEXT PRIMARY KEY,
                    failures INTEGER NOT NULL DEFAULT 0,
                    window_started REAL NOT NULL,
                    locked_until REAL NOT NULL DEFAULT 0
                );
            """)
            # Serialize the additive migration for existing installations.
            connection.execute("BEGIN IMMEDIATE")
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(analyses)")}
            if "is_pinned" not in columns:
                connection.execute("ALTER TABLE analyses ADD COLUMN is_pinned INTEGER NOT NULL DEFAULT 0")

    @staticmethod
    def _record(row: sqlite3.Row) -> dict[str, Any]:
        result = dict(row)
        result["source"] = result["source_type"]
        result["duration"] = result["duration_seconds"]
        return result

    @staticmethod
    def _require_owner(connection: sqlite3.Connection, user_id: str, session_id: str) -> None:
        if not connection.execute(
            "SELECT 1 FROM analyses WHERE id = ? AND user_id = ?", (session_id, user_id)
        ).fetchone():
            raise DatabaseError("This session is unavailable. Select a session from your history.")

    def create_session(
        self, user_id: str, title: str, source: str, transcript: str,
        summary: str = "", language: str = "", duration: float = 0,
    ) -> dict[str, Any]:
        if not transcript.strip():
            raise DatabaseError("A session cannot be saved without a transcript.")
        seconds = float(duration or 0)
        if not math.isfinite(seconds) or seconds < 0:
            seconds = 0
        session_id = uuid.uuid4().hex
        with self.connection() as connection:
            connection.execute(
                """INSERT INTO analyses (id, user_id, title, source_type, source_ref,
                       language, duration_seconds, word_count, transcript, summary, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (session_id, user_id, title.strip()[:200] or "Untitled session", source,
                 "", language, seconds, len(transcript.split()), transcript, summary, utc_now()),
            )
        result = self.get_session(user_id, session_id)
        assert result is not None
        return result

    def list_sessions(self, user_id: str, limit: int = 100) -> list[dict[str, Any]]:
        """Read lightweight metadata; transcript contents are fetched on selection."""
        with self.connection() as connection:
            rows = connection.execute(
                """SELECT id, user_id, title, source_type, duration_seconds, language,
                          word_count, created_at, is_pinned
                   FROM analyses WHERE user_id = ?
                   ORDER BY is_pinned DESC, created_at DESC, id DESC LIMIT ?""",
                (user_id, max(1, min(int(limit), 1000))),
            ).fetchall()
        return [self._record(row) for row in rows]

    def get_session(self, user_id: str, session_id: str) -> dict[str, Any] | None:
        with self.connection() as connection:
            row = connection.execute(
                "SELECT * FROM analyses WHERE id = ? AND user_id = ?", (session_id, user_id)
            ).fetchone()
        return self._record(row) if row else None

    def update_summary(self, user_id: str, session_id: str, summary: str) -> None:
        with self.connection() as connection:
            result = connection.execute(
                "UPDATE analyses SET summary = ? WHERE id = ? AND user_id = ?",
                (summary, session_id, user_id),
            )
            if result.rowcount != 1:
                raise DatabaseError("This session is unavailable. Select a session from your history.")

    def delete_session(self, user_id: str, session_id: str) -> None:
        """Delete an owned transcript and its messages together, or fail closed."""
        with self.connection() as connection:
            result = connection.execute(
                "DELETE FROM analyses WHERE id = ? AND user_id = ?", (session_id, user_id)
            )
            if result.rowcount != 1:
                raise DatabaseError("This session is unavailable. Select a session from your history.")

    def rename_session(self, user_id: str, session_id: str, title: str) -> None:
        with self.connection(immediate=True) as connection:
            result = connection.execute(
                "UPDATE analyses SET title = ? WHERE id = ? AND user_id = ?",
                (title, session_id, user_id),
            )
            if result.rowcount != 1:
                raise DatabaseError("This session is unavailable. Select a session from your history.")

    def set_session_pinned(self, user_id: str, session_id: str, pinned: bool) -> None:
        """Persist the pin only when the session belongs to this account."""
        with self.connection() as connection:
            result = connection.execute(
                "UPDATE analyses SET is_pinned = ? WHERE id = ? AND user_id = ?",
                (int(bool(pinned)), session_id, user_id),
            )
            if result.rowcount != 1:
                raise DatabaseError("This session is unavailable. Select a session from your history.")

    def get_messages(self, user_id: str, session_id: str) -> list[dict[str, Any]]:
        with self.connection() as connection:
            self._require_owner(connection, user_id, session_id)
            rows = connection.execute(
                """SELECT id, role, content, sources_json, created_at FROM chat_messages
                   WHERE user_id = ? AND session_id = ? ORDER BY id""", (user_id, session_id)
            ).fetchall()
        result = []
        for row in rows:
            message = dict(row)
            try:
                message["sources"] = json.loads(message.pop("sources_json"))
            except (ValueError, TypeError):
                message["sources"] = []
            result.append(message)
        return result

    def add_exchange(
        self, user_id: str, session_id: str, question: str, answer: str, sources: list,
    ) -> None:
        """Commit both messages atomically only after generation succeeds."""
        if not question.strip() or not answer.strip():
            raise DatabaseError("Empty chat messages cannot be saved.")
        source_json = json.dumps(sources, ensure_ascii=False, allow_nan=False)
        created_at = utc_now()
        with self.connection(immediate=True) as connection:
            self._require_owner(connection, user_id, session_id)
            connection.executemany(
                """INSERT INTO chat_messages
                   (session_id, user_id, role, content, sources_json, created_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                [(session_id, user_id, "user", question, "[]", created_at),
                 (session_id, user_id, "assistant", answer, source_json, created_at)],
            )
