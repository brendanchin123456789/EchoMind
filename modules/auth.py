"""Local bcrypt authentication with persistent account-level login throttling."""

from __future__ import annotations

import math
import re
import sqlite3
import time
import uuid
from functools import lru_cache

import bcrypt

from modules.database import Database, utc_now

BCRYPT_ROUNDS = 12
MAX_FAILURES = 5
ATTEMPT_WINDOW_SECONDS = 15 * 60
LOCKOUT_SECONDS = 60
USERNAME_PATTERN = re.compile(r"[A-Za-z0-9_.@-]{3,32}")


class AuthError(RuntimeError):
    """A user-facing authentication validation or throttle message."""


def validate_username(username: str) -> str:
    username = (username or "").strip()
    if not USERNAME_PATTERN.fullmatch(username):
        raise AuthError("Use 3–32 letters, numbers, or these symbols: . _ @ -")
    return username


def validate_password(password: str) -> None:
    if not isinstance(password, str) or len(password) < 8:
        raise AuthError("Use a password of at least 8 characters.")
    if len(password.encode("utf-8")) > 72:
        raise AuthError("Your password exceeds bcrypt's 72-byte limit. Use a shorter password.")


@lru_cache(maxsize=1)
def _dummy_hash() -> bytes:
    # Missing usernames still perform the same expensive bcrypt verification.
    return bcrypt.hashpw(uuid.uuid4().hex.encode(), bcrypt.gensalt(rounds=BCRYPT_ROUNDS))


def register_user(db: Database, username: str, password: str) -> dict[str, str]:
    display_name = validate_username(username)
    validate_password(password)
    password_hash = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=BCRYPT_ROUNDS))
    user = {"id": uuid.uuid4().hex, "username": display_name}
    try:
        with db.connection() as connection:
            connection.execute(
                "INSERT INTO users (id, username, password_hash, created_at) VALUES (?, ?, ?, ?)",
                (user["id"], display_name, password_hash, utc_now()),
            )
    except sqlite3.IntegrityError as exc:
        raise AuthError("That username is already taken.") from exc
    except sqlite3.Error as exc:
        raise AuthError("The account could not be saved. Please try again.") from exc
    return user


def authenticate_user(db: Database, username: str, password: str) -> dict[str, str] | None:
    """Verify credentials; raise AuthError during a persisted cooldown.

    A BEGIN IMMEDIATE transaction serializes checks for the same local database,
    preventing concurrent browser requests from bypassing the failure counter.
    The 60-second cooldown resets after expiry; it also applies to absent users.
    """
    candidate = (username or "").strip()
    normalized = candidate.lower()
    password_bytes = (password or "").encode("utf-8")
    valid_input = bool(USERNAME_PATTERN.fullmatch(candidate)) and 0 < len(password_bytes) <= 72
    dummy_hash = _dummy_hash()
    now = time.time()
    try:
        with db.connection(immediate=True) as connection:
            # Keep stale nonexistent-account attempts from accumulating forever.
            connection.execute(
                "DELETE FROM auth_attempts WHERE window_started < ? AND locked_until < ?",
                (now - 86400, now),
            )
            state = connection.execute(
                "SELECT * FROM auth_attempts WHERE username = ?", (normalized,)
            ).fetchone()
            if state and state["locked_until"] > now:
                delay = max(1, math.ceil(state["locked_until"] - now))
                raise AuthError(f"Too many sign-in attempts. Try again in {delay} seconds.")
            row = connection.execute(
                "SELECT id, username, password_hash FROM users WHERE username = ? COLLATE NOCASE",
                (candidate,),
            ).fetchone() if valid_input else None
            stored_hash = row["password_hash"] if row else dummy_hash
            if isinstance(stored_hash, str):
                stored_hash = stored_hash.encode("utf-8")
            try:
                matches = bcrypt.checkpw(password_bytes if valid_input else b"invalid", stored_hash)
            except (ValueError, TypeError):
                # Treat malformed historical hashes as invalid credentials.
                bcrypt.checkpw(b"invalid", dummy_hash)
                matches = False
            if row is not None and valid_input and matches:
                connection.execute("DELETE FROM auth_attempts WHERE username = ?", (normalized,))
                return {"id": str(row["id"]), "username": str(row["username"])}

            reset = (not state or now - state["window_started"] >= ATTEMPT_WINDOW_SECONDS
                     or (state["locked_until"] > 0 and state["locked_until"] <= now))
            failures = 1 if reset else state["failures"] + 1
            window_started = now if reset else state["window_started"]
            locked_until = now + LOCKOUT_SECONDS if failures >= MAX_FAILURES else 0
            # Bound malformed input before storage; valid account names are <=32.
            connection.execute(
                """INSERT INTO auth_attempts (username, failures, window_started, locked_until)
                   VALUES (?, ?, ?, ?) ON CONFLICT(username) DO UPDATE SET
                   failures = excluded.failures, window_started = excluded.window_started,
                   locked_until = excluded.locked_until""",
                (normalized[:128], failures, window_started, locked_until),
            )
    except sqlite3.Error as exc:
        raise AuthError("Sign-in is temporarily unavailable. Please try again.") from exc
    return None
