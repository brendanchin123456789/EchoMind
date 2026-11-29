"""Regression tests for owner boundaries, durable history, and local auth."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import bcrypt

from modules.auth import AuthError, authenticate_user, register_user, validate_password
from modules.database import Database, DatabaseError


class DatabaseAuthTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory(prefix="db-test-", dir=Path.cwd())
        self.path = Path(self.directory.name) / "test.db"
        self.db = Database(self.path)
        # Seed owners directly for persistence tests to avoid unnecessary hashing.
        with self.db.connection() as connection:
            connection.executemany(
                "INSERT INTO users VALUES (?, ?, ?, ?)",
                [("alice", "Alice", b"unused", "2026-01-01"),
                 ("bob", "Bob", b"unused", "2026-01-01")],
            )

    def tearDown(self) -> None:
        self.directory.cleanup()

    def create_session(self) -> dict:
        return self.db.create_session("alice", "Lecture", "upload", "One useful fact.", duration=14)

    def test_transcript_isolation_and_denied_mutation(self) -> None:
        session = self.create_session()
        self.assertEqual(session["duration"], 14)
        self.assertEqual(session["source"], "upload")
        self.assertEqual(self.db.list_sessions("bob"), [])
        self.assertIsNone(self.db.get_session("bob", session["id"]))
        for operation in (
            lambda: self.db.update_summary("bob", session["id"], "Overwritten"),
            lambda: self.db.delete_session("bob", session["id"]),
            lambda: self.db.set_session_pinned("bob", session["id"], True),
            lambda: self.db.get_messages("bob", session["id"]),
            lambda: self.db.add_exchange("bob", session["id"], "Q", "A", []),
        ):
            with self.assertRaises(DatabaseError):
                operation()
        self.assertEqual(self.db.get_session("alice", session["id"])["transcript"], "One useful fact.")

    def test_history_and_sources_survive_reopening(self) -> None:
        session = self.create_session()
        sources = [{"id": "chunk-0", "text": "One useful fact.", "score": 0.88}]
        self.db.add_exchange("alice", session["id"], "What fact?", "One useful fact. [1]", sources)
        self.db.update_summary("alice", session["id"], "- One useful fact.")
        reopened = Database(self.path)
        messages = reopened.get_messages("alice", session["id"])
        self.assertEqual([message["role"] for message in messages], ["user", "assistant"])
        self.assertEqual(messages[1]["sources"], sources)
        self.assertEqual(reopened.get_session("alice", session["id"])["summary"], "- One useful fact.")

    def test_delete_cascades_owned_chat(self) -> None:
        session = self.create_session()
        self.db.add_exchange("alice", session["id"], "Q", "A", [])
        self.db.delete_session("alice", session["id"])
        with self.db.connection() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM chat_messages").fetchone()[0], 0)

    def test_pin_persists_and_sorts_before_recent_sessions(self) -> None:
        older = self.create_session()
        newer = self.create_session()
        self.assertEqual(self.db.list_sessions('alice')[0]['id'], newer['id'])
        self.db.set_session_pinned('alice', older['id'], True)
        reopened = Database(self.path)
        self.assertEqual(reopened.list_sessions('alice')[0]['id'], older['id'])
        self.assertEqual(reopened.get_session('alice', older['id'])['is_pinned'], 1)
        reopened.set_session_pinned('alice', older['id'], False)
        self.assertEqual(reopened.list_sessions('alice')[0]['id'], newer['id'])

    def test_failed_exchange_writes_neither_message(self) -> None:
        session = self.create_session()
        with self.assertRaises(TypeError):
            self.db.add_exchange("alice", session["id"], "Q", "A", [{"invalid": object()}])
        self.assertEqual(self.db.get_messages("alice", session["id"]), [])
        with self.assertRaises(DatabaseError):
            self.db.add_exchange("alice", session["id"], "Q", "", [])
        self.assertEqual(self.db.get_messages("alice", session["id"]), [])

    def test_composite_foreign_key_enforces_chat_ownership(self) -> None:
        session = self.create_session()
        with self.assertRaises(sqlite3.IntegrityError):
            with self.db.connection() as connection:
                connection.execute(
                    "INSERT INTO chat_messages (session_id,user_id,role,content,created_at) VALUES (?,?,?,?,?)",
                    (session["id"], "bob", "user", "Attempted bypass", "2026-01-01"),
                )

    def test_registration_hash_and_case_insensitive_login(self) -> None:
        user = register_user(self.db, "NewUser", "strong password")
        self.assertEqual(authenticate_user(self.db, "newuser", "strong password"), user)
        self.assertIsNone(authenticate_user(self.db, "newuser", "wrong password"))
        with self.db.connection() as connection:
            stored = connection.execute("SELECT password_hash FROM users WHERE id=?", (user["id"],)).fetchone()[0]
        self.assertNotEqual(stored, b"strong password")
        self.assertTrue(bcrypt.checkpw(b"strong password", stored))
        with self.assertRaises(AuthError):
            register_user(self.db, "NEWUSER", "another password")

    def test_password_byte_limit_is_not_silently_truncated(self) -> None:
        validate_password("a" * 72)
        with self.assertRaises(AuthError):
            validate_password("a" * 73)
        with self.assertRaises(AuthError):
            validate_password("é" * 37)
        self.assertIsNone(authenticate_user(self.db, "Alice", "a" * 73))

    def test_throttle_persists_across_connections_and_then_expires(self) -> None:
        user = register_user(self.db, "Throttle", "correct password")
        with patch("modules.auth.time.time", return_value=1000):
            for _ in range(5):
                self.assertIsNone(authenticate_user(self.db, "THROTTLE", "wrong"))
            with self.assertRaisesRegex(AuthError, "Too many"):
                authenticate_user(Database(self.path), "throttle", "correct password")
        with patch("modules.auth.time.time", return_value=1061):
            self.assertEqual(authenticate_user(Database(self.path), "throttle", "correct password"), user)

    def test_sql_text_in_id_does_not_bypass_owner_filter(self) -> None:
        session = self.create_session()
        self.assertIsNone(self.db.get_session("' OR 1=1 --", session["id"]))
        self.assertIsNone(self.db.get_session("bob", "' OR 1=1 --"))

    def test_migration_preserves_legacy_users_and_analyses(self) -> None:
        path = Path(self.directory.name) / "legacy.db"
        password_hash = bcrypt.hashpw(b"legacy password", bcrypt.gensalt(rounds=4))
        with closing(sqlite3.connect(path)) as connection, connection:
            connection.executescript("""
                CREATE TABLE users (id TEXT PRIMARY KEY, username TEXT NOT NULL COLLATE NOCASE UNIQUE,
                    password_hash BLOB NOT NULL, created_at TEXT NOT NULL);
                CREATE TABLE analyses (id TEXT PRIMARY KEY, user_id TEXT NOT NULL, title TEXT NOT NULL,
                    source_type TEXT NOT NULL, source_ref TEXT, language TEXT,
                    duration_seconds REAL NOT NULL DEFAULT 0, word_count INTEGER NOT NULL DEFAULT 0,
                    transcript TEXT NOT NULL, summary TEXT NOT NULL, created_at TEXT NOT NULL,
                    FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE);
            """)
            connection.execute("INSERT INTO users VALUES (?,?,?,?)", ("old", "Legacy", password_hash, "2025"))
            connection.execute("INSERT INTO analyses VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                               ("old-session", "old", "Old title", "youtube", "", "en", 12, 2,
                                "Old transcript", "Old summary", "2025"))
        migrated = Database(path)
        self.assertEqual(authenticate_user(migrated, "Legacy", "legacy password")["id"], "old")
        self.assertEqual(migrated.get_session("old", "old-session")["summary"], "Old summary")
        self.assertEqual(migrated.get_session("old", "old-session")["is_pinned"], 0)
        migrated.set_session_pinned('old', 'old-session', True)
        self.assertEqual(Database(path).list_sessions('old')[0]['is_pinned'], 1)
        migrated.add_exchange("old", "old-session", "Q", "A", [])
        self.assertEqual(len(migrated.get_messages("old", "old-session")), 2)


if __name__ == "__main__":
    unittest.main()
